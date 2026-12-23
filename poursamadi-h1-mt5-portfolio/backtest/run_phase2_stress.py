import json
import os
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd

from run_backtests import (
    STRATEGIES, HORIZONS, load_data, generate_signals, StrategyConfig
)

OUT_DIR = "artifacts/file_generation/ttl=63d/intermediate"

# Adopted modes from Phase 1 (ranked by 1Y Final Balance, Top 7 profitable)
TOP_PERFORMERS = [
    ("Strat10", "Hybrid"),    # #1 XAUUSD M5 NY Close BTB
    ("Strat03", "Original"),  # #2 EURUSD M5 Pro BTB
    ("Strat07", "Hybrid"),    # #3 BTCUSD H1 Pro BTB Macro
    ("Strat05", "Original"),  # #4 XAUUSD M15 E-Gap Reversal
    ("Strat02", "Reverse"),   # #5 BTCUSD M15 MicroMap E2
    ("Strat06", "Reverse"),   # #6 GBPUSD M5 MicroMap IB
    ("Strat09", "Reverse"),   # #7 SOLUSD M15 MicroMap E3
]

# Total round-turn execution cost (spread + commission + slippage)
# Forex: absolute price units (EURUSD/GBPUSD: 1 pip = 0.0001; USDJPY: 1 pip = 0.01)
# XAUUSD: absolute USD per oz
# Crypto: relative fraction of entry price (e.g., 0.0010 = 10 bps = 0.10% RT)
FRICTION_TIERS = {
    "T0_Zero": {
        "label": "Zero Friction (Phase 1)",
        "EURUSD": ("abs", 0.0),
        "GBPUSD": ("abs", 0.0),
        "USDJPY": ("abs", 0.0),
        "XAUUSD": ("abs", 0.0),
        "BTCUSD": ("rel", 0.0),
        "ETHUSD": ("rel", 0.0),
        "SOLUSD": ("rel", 0.0),
    },
    "T1_RawECN": {
        "label": "Raw ECN (FX 1.5p | XAU $0.32 | Crypto 10bps)",
        "EURUSD": ("abs", 0.00015),  # 0.8p spread + 0.7p ($7/lot) comm
        "GBPUSD": ("abs", 0.00015),
        "USDJPY": ("abs", 0.015),
        "XAUUSD": ("abs", 0.32),     # $0.25 spread + $0.07 comm
        "BTCUSD": ("rel", 0.0010),   # 0.10% RT (spread + taker/maker comm)
        "ETHUSD": ("rel", 0.0010),
        "SOLUSD": ("rel", 0.0010),
    },
    "T2_StdRetail": {
        "label": "Standard Retail (FX 2.4p | XAU $0.60 | Crypto 20bps)",
        "EURUSD": ("abs", 0.00024),  # 1.5p spread + 0.7p comm + 0.2p slip
        "GBPUSD": ("abs", 0.00024),
        "USDJPY": ("abs", 0.024),
        "XAUUSD": ("abs", 0.60),     # $0.40 spread + $0.07 comm + $0.13 slip
        "BTCUSD": ("rel", 0.0020),   # 0.20% RT
        "ETHUSD": ("rel", 0.0020),
        "SOLUSD": ("rel", 0.0020),
    },
    "T3_Harsh": {
        "label": "Harsh Stress (FX 3.5p | XAU $1.00 | Crypto 35bps)",
        "EURUSD": ("abs", 0.00035),
        "GBPUSD": ("abs", 0.00035),
        "USDJPY": ("abs", 0.035),
        "XAUUSD": ("abs", 1.00),
        "BTCUSD": ("rel", 0.0035),   # 0.35% RT
        "ETHUSD": ("rel", 0.0035),
        "SOLUSD": ("rel", 0.0035),
    },
}


def get_cost_px(symbol: str, entry_px: float, tier_cfg: Dict) -> float:
    kind, val = tier_cfg[symbol]
    if kind == "abs":
        return val
    return entry_px * val


def run_backtest_with_friction(
    data: Dict[str, np.ndarray],
    sig_dir: np.ndarray,
    sig_entry: np.ndarray,
    sig_sl: np.ndarray,
    sig_is_stop: np.ndarray,
    cfg: StrategyConfig,
    start_idx: int,
    mode: str,
    tier_cfg: Dict,
) -> Dict:
    o, h, l, c = data["o"], data["h"], data["l"], data["c"]
    day_id = data["day_id"]
    min_of_day = data["min_of_day"]
    n = len(c)

    balance = 1000.0
    peak_equity = 1000.0
    max_dd = 0.0

    cur_day = -1
    day_start_bal = 1000.0
    daily_locked = False
    daily_halts = 0

    pos_dir = 0
    pos_entry = 0.0
    pos_sl = 0.0
    pos_tp = 0.0
    pos_hc_tp = 0.0
    pos_hc_done = False
    pos_hc_realized = 0.0
    pos_risk_usd = 0.0
    pos_rem_frac = 1.0
    pos_is_reverse = False
    pos_cost_r = 0.0  # total round-turn friction expressed in R for this position

    pend_dir = 0
    pend_is_stop = False
    pend_entry = 0.0
    pend_sl = 0.0
    pend_expiry = -1

    trades = 0
    wins = 0
    gross_profit = 0.0
    gross_loss = 0.0
    r_list = []
    sl_dists = []
    sl_pcts = []
    cost_r_list = []
    total_cost_usd = 0.0

    def update_dd(eq: float):
        nonlocal peak_equity, max_dd
        if eq > peak_equity:
            peak_equity = eq
        if peak_equity > 0:
            dd = (peak_equity - eq) / peak_equity
            if dd > max_dd:
                max_dd = dd

    def open_position(direction: int, entry_px: float, sl_px: float, is_rev: bool):
        nonlocal pos_dir, pos_entry, pos_sl, pos_tp, pos_hc_tp, pos_hc_done
        nonlocal pos_hc_realized, pos_risk_usd, pos_rem_frac, pos_is_reverse, pos_cost_r
        sl_dist = abs(entry_px - sl_px)
        if sl_dist <= 1e-9 or balance <= 1.0:
            return False

        daily_floor = day_start_bal * 0.97
        rem_budget = balance - daily_floor
        if rem_budget <= 0.5:
            return False

        if is_rev:
            risk_usd = min(balance * 0.02, rem_budget * 0.90)
        else:
            risk_usd = min(balance * 0.02, rem_budget * 0.95)

        if risk_usd <= 0.5:
            return False

        cost_px = get_cost_px(cfg.symbol, entry_px, tier_cfg)
        cost_r = cost_px / sl_dist

        pos_dir = direction
        pos_entry = entry_px
        pos_sl = sl_px
        pos_tp = entry_px + direction * sl_dist * cfg.rr_target
        pos_hc_tp = (entry_px + direction * sl_dist * cfg.half_close_rr) if (cfg.half_close_rr is not None and not is_rev) else 0.0
        pos_hc_done = False
        pos_hc_realized = 0.0
        pos_risk_usd = risk_usd
        pos_rem_frac = 1.0
        pos_is_reverse = is_rev
        pos_cost_r = cost_r

        sl_dists.append(sl_dist)
        sl_pcts.append(sl_dist / entry_px * 100.0)
        cost_r_list.append(cost_r)
        return True

    def close_position(exit_px: float, hit_sl: bool, bar_idx: int):
        nonlocal balance, daily_locked, daily_halts, pos_dir, trades, wins
        nonlocal gross_profit, gross_loss, total_cost_usd
        sl_dist = abs(pos_entry - pos_sl)
        raw_r = pos_dir * (exit_px - pos_entry) / sl_dist if sl_dist > 1e-9 else 0.0
        # Apply proportional round-turn friction to remaining fraction
        net_r_rem = raw_r - pos_cost_r
        rem_pnl = net_r_rem * pos_risk_usd * pos_rem_frac
        total_cost_usd += pos_cost_r * pos_risk_usd * pos_rem_frac

        # Emergency 2% per-trade protection cap (including gap/friction breach)
        max_loss_cap = -balance * 0.02
        if rem_pnl < max_loss_cap:
            rem_pnl = max_loss_cap

        # Daily 3% floor protection cap
        daily_floor = day_start_bal * 0.97
        if balance + rem_pnl <= daily_floor:
            rem_pnl = daily_floor - balance
            if not daily_locked:
                daily_locked = True
                daily_halts += 1

        balance += rem_pnl
        net_trade_pnl = pos_hc_realized + rem_pnl
        trades += 1
        r_list.append(net_trade_pnl / pos_risk_usd if pos_risk_usd > 0 else 0.0)
        if net_trade_pnl > 0:
            wins += 1
            gross_profit += net_trade_pnl
        else:
            gross_loss += abs(net_trade_pnl)

        update_dd(balance)

        old_dir = pos_dir
        old_sl_dist = sl_dist
        was_rev = pos_is_reverse
        pos_dir = 0

        if balance <= daily_floor + 1e-6 and not daily_locked:
            daily_locked = True
            daily_halts += 1

        if mode == "Hybrid" and hit_sl and (not was_rev) and (not daily_locked):
            if cfg.eod_flat_min is None or min_of_day[bar_idx] < cfg.eod_flat_min - 15:
                rev_dir = -old_dir
                rev_entry = exit_px
                rev_sl = rev_entry - rev_dir * old_sl_dist
                open_position(rev_dir, rev_entry, rev_sl, is_rev=True)

    for i in range(max(start_idx, 66), n):
        d = day_id[i]
        if d != cur_day:
            cur_day = d
            day_start_bal = balance
            daily_locked = False

        if pos_dir == 0 and pend_dir != 0:
            if daily_locked or i > pend_expiry or (cfg.eod_flat_min is not None and min_of_day[i] >= cfg.eod_flat_min):
                pend_dir = 0
            elif not pend_is_stop:
                entry_px = o[i]
                if (pend_dir == 1 and entry_px > pend_sl) or (pend_dir == -1 and entry_px < pend_sl):
                    if mode == "Reverse":
                        sl_dist = abs(entry_px - pend_sl)
                        inv_dir = -pend_dir
                        inv_sl = entry_px - inv_dir * sl_dist
                        open_position(inv_dir, entry_px, inv_sl, is_rev=False)
                    else:
                        open_position(pend_dir, entry_px, pend_sl, is_rev=False)
                pend_dir = 0
            else:
                triggered = False
                fill_px = pend_entry
                if pend_dir == 1 and h[i] >= pend_entry:
                    triggered = True
                    fill_px = max(o[i], pend_entry)
                elif pend_dir == -1 and l[i] <= pend_entry:
                    triggered = True
                    fill_px = min(o[i], pend_entry)
                if triggered:
                    if mode == "Reverse":
                        sl_dist = abs(fill_px - pend_sl)
                        inv_dir = -pend_dir
                        inv_sl = fill_px - inv_dir * sl_dist
                        open_position(inv_dir, fill_px, inv_sl, is_rev=False)
                    else:
                        open_position(pend_dir, fill_px, pend_sl, is_rev=False)
                    pend_dir = 0

        if pos_dir != 0:
            sl_dist = abs(pos_entry - pos_sl)
            worst_px = l[i] if pos_dir == 1 else h[i]
            worst_r = (pos_dir * (worst_px - pos_entry) / sl_dist - pos_cost_r) if sl_dist > 1e-9 else 0.0
            worst_pnl = max(worst_r * pos_risk_usd * pos_rem_frac, -balance * 0.02)
            update_dd(max(balance + worst_pnl, day_start_bal * 0.97))

            # Effective SL check: spread widens the adverse touch by 0.5 * cost_px
            half_cost = 0.5 * get_cost_px(cfg.symbol, pos_entry, tier_cfg)
            eff_sl_hit = (pos_dir == 1 and (l[i] - half_cost) <= pos_sl) or (pos_dir == -1 and (h[i] + half_cost) >= pos_sl)
            if eff_sl_hit:
                exit_px = min(o[i], pos_sl) if pos_dir == 1 else max(o[i], pos_sl)
                close_position(exit_px, hit_sl=True, bar_idx=i)
            else:
                if pos_hc_tp > 0 and not pos_hc_done:
                    hc_hit = (pos_dir == 1 and (h[i] - half_cost) >= pos_hc_tp) or (pos_dir == -1 and (l[i] + half_cost) <= pos_hc_tp)
                    if hc_hit:
                        hc_pnl = (cfg.half_close_rr - pos_cost_r) * pos_risk_usd * 0.5
                        total_cost_usd += pos_cost_r * pos_risk_usd * 0.5
                        balance += hc_pnl
                        pos_hc_realized = hc_pnl
                        pos_hc_done = True
                        pos_rem_frac = 0.5
                        update_dd(balance)

                tp_hit = (pos_dir == 1 and (h[i] - half_cost) >= pos_tp) or (pos_dir == -1 and (l[i] + half_cost) <= pos_tp)
                if tp_hit:
                    close_position(pos_tp, hit_sl=False, bar_idx=i)
                elif cfg.eod_flat_min is not None and min_of_day[i] >= cfg.eod_flat_min:
                    close_position(c[i], hit_sl=False, bar_idx=i)

        if pos_dir == 0 and pend_dir == 0 and (not daily_locked) and sig_dir[i] != 0 and i + 1 < n:
            if cfg.eod_flat_min is None or min_of_day[i] < cfg.eod_flat_min - 5:
                pend_dir = int(sig_dir[i])
                pend_is_stop = bool(sig_is_stop[i])
                pend_entry = float(sig_entry[i]) if pend_is_stop else 0.0
                pend_sl = float(sig_sl[i])
                pend_expiry = i + 2 if pend_is_stop else i + 1

    if pos_dir != 0:
        close_position(c[-1], hit_sl=False, bar_idx=n - 1)

    pf = (gross_profit / gross_loss) if gross_loss > 0 else (99.0 if gross_profit > 0 else 0.0)
    win_rate = (wins / trades * 100.0) if trades > 0 else 0.0
    exp_r = float(np.mean(r_list)) if len(r_list) > 0 else 0.0
    med_sl = float(np.median(sl_dists)) if sl_dists else 0.0
    med_sl_pct = float(np.median(sl_pcts)) if sl_pcts else 0.0
    med_cost_r = float(np.median(cost_r_list)) if cost_r_list else 0.0

    return {
        "final_balance": round(balance, 2),
        "return_pct": round((balance - 1000.0) / 10.0, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "trades": trades,
        "win_rate_pct": round(win_rate, 1),
        "profit_factor": round(pf, 2),
        "expectancy_r": round(exp_r, 3),
        "med_sl": med_sl,
        "med_sl_pct": round(med_sl_pct, 3),
        "med_cost_r": round(med_cost_r, 3),
        "total_cost_usd": round(total_cost_usd, 2),
    }


def main():
    strat_map = {s.code: s for s in STRATEGIES}
    cache = {}
    results = []

    for code, mode in TOP_PERFORMERS:
        cfg = strat_map[code]
        if cfg.csv_file not in cache:
            cache[cfg.csv_file] = load_data(cfg.csv_file)
        data = cache[cfg.csv_file]
        sig_dir, sig_entry, sig_sl, sig_is_stop = generate_signals(data, cfg)

        h_starts = {
            h_name: int(np.searchsorted(data["ts_ns"], pd.Timestamp(h_str, tz="UTC").value))
            for h_name, h_str in HORIZONS.items()
        }

        entry = {
            "code": cfg.code,
            "name": cfg.name,
            "symbol": cfg.symbol,
            "tf": cfg.tf,
            "mode": mode,
            "tiers": {},
        }

        for t_key, t_cfg in FRICTION_TIERS.items():
            entry["tiers"][t_key] = {}
            for h_name in ["3M", "1Y", "3Y", "5Y"]:
                entry["tiers"][t_key][h_name] = run_backtest_with_friction(
                    data, sig_dir, sig_entry, sig_sl, sig_is_stop,
                    cfg, h_starts[h_name], mode, t_cfg
                )

        results.append(entry)

    with open(os.path.join(OUT_DIR, "phase2_stress_results.json"), "w") as f:
        json.dump(results, f, indent=2)

    print("=== PHASE 2 STRESS TEST: 1-YEAR FINAL BALANCE & MAX DD ACROSS FRICTION TIERS ===")
    for r in results:
        t0 = r["tiers"]["T0_Zero"]["1Y"]
        t1 = r["tiers"]["T1_RawECN"]["1Y"]
        t2 = r["tiers"]["T2_StdRetail"]["1Y"]
        t3 = r["tiers"]["T3_Harsh"]["1Y"]
        # Format median SL nicely
        if r["symbol"] in ("EURUSD", "GBPUSD"):
            sl_str = f"{t1['med_sl']*10000:.1f}p"
        elif r["symbol"] == "XAUUSD":
            sl_str = f"${t1['med_sl']:.2f}"
        else:
            sl_str = f"{t1['med_sl_pct']:.2f}%"
        print(f"{r['code']} {r['symbol']:6s} {r['tf']:3s} ({r['mode']:8s}) | MedSL={sl_str:7s} | Cost@T1={t1['med_cost_r']:.3f}R | "
              f"T0: ${t0['final_balance']:7.2f} (PF {t0['profit_factor']:.2f}) | "
              f"T1_ECN: ${t1['final_balance']:7.2f} (DD {t1['max_dd_pct']:4.1f}%, PF {t1['profit_factor']:.2f}) | "
              f"T2_Std: ${t2['final_balance']:7.2f} (DD {t2['max_dd_pct']:4.1f}%, PF {t2['profit_factor']:.2f}) | "
              f"T3_Harsh: ${t3['final_balance']:7.2f} (DD {t3['max_dd_pct']:4.1f}%, PF {t3['profit_factor']:.2f})")

    print("\n=== PHASE 2 STRESS TEST: 5-YEAR FINAL BALANCE ACROSS FRICTION TIERS ===")
    for r in results:
        t0 = r["tiers"]["T0_Zero"]["5Y"]
        t1 = r["tiers"]["T1_RawECN"]["5Y"]
        t2 = r["tiers"]["T2_StdRetail"]["5Y"]
        t3 = r["tiers"]["T3_Harsh"]["5Y"]
        print(f"{r['code']} {r['symbol']:6s} {r['tf']:3s} ({r['mode']:8s}) | "
              f"T0: ${t0['final_balance']:7.2f} | "
              f"T1_ECN: ${t1['final_balance']:7.2f} (DD {t1['max_dd_pct']:4.1f}%, PF {t1['profit_factor']:.2f}) | "
              f"T2_Std: ${t2['final_balance']:7.2f} (DD {t2['max_dd_pct']:4.1f}%, PF {t2['profit_factor']:.2f}) | "
              f"T3_Harsh: ${t3['final_balance']:7.2f} (DD {t3['max_dd_pct']:4.1f}%, PF {t3['profit_factor']:.2f})")

    print("\n=== PHASE 2 SURVIVORS DETAIL (T1_RawECN ACROSS ALL 4 HORIZONS) ===")
    for r in results:
        m3m, m1y, m3y, m5y = [r["tiers"]["T1_RawECN"][h] for h in ["3M", "1Y", "3Y", "5Y"]]
        print(f"{r['code']} {r['symbol']:6s} {r['tf']:3s} ({r['mode']:8s}): "
              f"3M=${m3m['final_balance']:7.2f} (DD {m3m['max_dd_pct']:4.1f}%) | "
              f"1Y=${m1y['final_balance']:7.2f} (DD {m1y['max_dd_pct']:4.1f}%, {m1y['trades']} tr, WR {m1y['win_rate_pct']}%, PF {m1y['profit_factor']}) | "
              f"3Y=${m3y['final_balance']:7.2f} (DD {m3y['max_dd_pct']:4.1f}%) | "
              f"5Y=${m5y['final_balance']:7.2f} (DD {m5y['max_dd_pct']:4.1f}%)")

if __name__ == "__main__":
    main()
