import json
import os
from typing import Dict, List, Tuple, Optional
import numpy as np
import pandas as pd

from run_backtests import HORIZONS, StrategyConfig, generate_signals
from run_phase2_stress import FRICTION_TIERS, get_cost_px

DATA_DIR = "data_raw"
OUT_DIR = "artifacts/file_generation/ttl=63d/intermediate"
os.makedirs(OUT_DIR, exist_ok=True)

# Candidate upgraded setups: higher timeframes (M15 / H1 / H4) + Cost/SL <= 0.08R + HTF H4/D1 EMA60 regime filter
UPGRADED_SETUPS = [
    # (id, name, symbol, tf, csv_file, resample_rule, setup_type, mode, windows_utc, window_label, eod_flat, rr, hc_rr, htf_rule, use_htf_trend)
    ("U01", "Pro BTB H1 (HTF-Aligned)", "EURUSD", "H1", "EURUSD_M5_5y.csv", "1h", "pro_btb", "Original",
     [(7*60, 16*60)], "07:00–16:00 UTC", None, 2.5, None, "4h", True),
    ("U02", "Pro BTB H1 (HTF-Aligned)", "GBPUSD", "H1", "GBPUSD_M5_5y.csv", "1h", "pro_btb", "Original",
     [(7*60, 16*60)], "07:00–16:00 UTC", None, 2.5, None, "4h", True),
    ("U03", "Pro BTB H1 (HTF-Aligned)", "USDJPY", "H1", "USDJPY_M15_5y.csv", "1h", "pro_btb", "Original",
     [(0, 4*60), (12*60, 17*60)], "00:00–04:00 & 12:00–17:00", None, 2.5, None, "4h", True),
    ("U04", "Pro BTB H1 (HTF-Aligned)", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "pro_btb", "Original",
     [(12*60, 20*60)], "12:00–20:00 UTC", None, 2.5, None, "4h", True),
    ("U05", "Pro BTB H1 (Hybrid, HTF)", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "pro_btb", "Hybrid",
     [(12*60, 20*60)], "12:00–20:00 UTC", None, 2.0, None, "4h", True),
    ("U06", "E-Gap Reversal M15 (HTF)", "XAUUSD", "M15", "XAUUSD_M15_5y.csv", None, "egap_rev", "Original",
     [(13*60+30, 17*60+30)], "13:30–17:30 (flat 20:55)", 20*60+55, 2.5, None, "4h", False),
    ("U07", "E-Gap Reversal H1 (24h)", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "egap_rev", "Original",
     [(0, 24*60)], "00:00–23:59 UTC", None, 2.5, None, "4h", False),
    ("U08", "Pro BTB H1 (HTF-Aligned)", "BTCUSD", "H1", "BTCUSD_H1_5y.csv", None, "pro_btb", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None, "1D", True),
    ("U09", "Pro BTB H4 (HTF-Aligned)", "BTCUSD", "H4", "BTCUSD_H1_5y.csv", "4h", "pro_btb", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None, "1D", True),
    ("U10", "SP2L + P-Gap H1 (HTF)", "BTCUSD", "H1", "BTCUSD_H1_5y.csv", None, "sp2l", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None, "1D", True),
    ("U11", "SP2L + P-Gap H1 (HTF)", "ETHUSD", "H1", "ETHUSD_M15_5y.csv", "1h", "sp2l", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None, "1D", True),
    ("U12", "SP2L + P-Gap H1 (HTF)", "SOLUSD", "H1", "SOLUSD_M15_5y.csv", "1h", "sp2l", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None, "1D", True),
    ("U13", "MicroMap E2 H1 (HTF)", "BTCUSD", "H1", "BTCUSD_H1_5y.csv", None, "micromap_e2", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 3.0, 2.0, "1D", True),
    ("U14", "MicroMap E2 H1 (Reverse)", "BTCUSD", "H1", "BTCUSD_H1_5y.csv", None, "micromap_e2", "Reverse",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 3.0, 2.0, "1D", False),
    ("U15", "MicroMap E2 H1 (HTF)", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "micromap_e2", "Original",
     [(7*60, 20*60)], "07:00–20:00 UTC", None, 3.0, 2.0, "4h", True),
    ("U16", "Pro BTB H4 (HTF-Aligned)", "ETHUSD", "H4", "ETHUSD_M15_5y.csv", "4h", "pro_btb", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None, "1D", True),
    ("U17", "Pro BTB H4 (HTF-Aligned)", "SOLUSD", "H4", "SOLUSD_M15_5y.csv", "4h", "pro_btb", "Original",
     [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None, "1D", True),
    ("U18", "SP2L + P-Gap H1 (HTF)", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "sp2l", "Original",
     [(7*60, 20*60)], "07:00–20:00 UTC", None, 2.5, None, "4h", True),
]


def load_and_resample(csv_file: str, resample_rule: Optional[str], htf_rule: str) -> Dict[str, np.ndarray]:
    df = pd.read_csv(os.path.join(DATA_DIR, csv_file))
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.set_index("ts").sort_index()

    if resample_rule is not None:
        df_tf = df.resample(resample_rule).agg({
            "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"
        }).dropna(subset=["open", "high", "low", "close"])
    else:
        df_tf = df

    # Build strict causal HTF trend array (shift HTF bar by 1 so only CLOSED HTF bars are visible!)
    df_htf = df.resample(htf_rule).agg({"close": "last"}).dropna()
    htf_ema60 = df_htf["close"].ewm(span=60, adjust=False).mean()
    htf_slope = htf_ema60 - htf_ema60.shift(1)
    # Shift by 1 HTF bar so bar t only sees the most recently CLOSED HTF bar (zero lookahead)
    htf_bull = ((df_htf["close"] > htf_ema60) & (htf_slope > 0)).shift(1).fillna(False)
    htf_bear = ((df_htf["close"] < htf_ema60) & (htf_slope < 0)).shift(1).fillna(False)

    htf_regime = pd.Series(0, index=df_htf.index, dtype=np.int8)
    htf_regime[htf_bull] = 1
    htf_regime[htf_bear] = -1
    # Align onto df_tf via forward-fill (reindex with pad)
    htf_aligned = htf_regime.reindex(df_tf.index, method="ffill").fillna(0).to_numpy(dtype=np.int8)

    o = df_tf["open"].to_numpy(dtype=np.float64)
    h = df_tf["high"].to_numpy(dtype=np.float64)
    l = df_tf["low"].to_numpy(dtype=np.float64)
    c = df_tf["close"].to_numpy(dtype=np.float64)

    ema60 = pd.Series(c).ewm(span=60, adjust=False).mean().to_numpy(dtype=np.float64)
    prev_c = np.roll(c, 1)
    prev_c[0] = c[0]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    atr14 = pd.Series(tr).ewm(alpha=1.0/14.0, adjust=False).mean().to_numpy(dtype=np.float64)
    hh20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(dtype=np.float64)
    ll20 = pd.Series(l).rolling(20).min().shift(1).to_numpy(dtype=np.float64)

    idx = df_tf.index
    minute_of_day = (idx.hour * 60 + idx.minute).to_numpy(dtype=np.int32)
    day_id = (idx.year * 10000 + idx.month * 100 + idx.day).to_numpy(dtype=np.int32)
    ts_ns = idx.astype("int64").to_numpy()

    return {
        "ts_ns": ts_ns, "day_id": day_id, "min_of_day": minute_of_day,
        "o": o, "h": h, "l": l, "c": c,
        "ema60": ema60, "atr14": atr14, "hh20": hh20, "ll20": ll20,
        "htf_regime": htf_aligned,
    }


def run_upgraded_backtest(
    data: Dict[str, np.ndarray],
    sig_dir: np.ndarray,
    sig_entry: np.ndarray,
    sig_sl: np.ndarray,
    sig_is_stop: np.ndarray,
    cfg: StrategyConfig,
    start_idx: int,
    end_idx: int,
    mode: str,
    tier_cfg: Dict,
    use_htf_trend: bool,
    max_cost_r: float = 0.08,
) -> Dict:
    o, h, l, c = data["o"], data["h"], data["l"], data["c"]
    day_id = data["day_id"]
    min_of_day = data["min_of_day"]
    htf_regime = data["htf_regime"]

    balance = 1000.0
    peak_equity = 1000.0
    max_dd = 0.0

    cur_day = -1
    day_start_bal = 1000.0
    daily_locked = False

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
    pos_cost_r = 0.0

    pend_dir = 0
    pend_is_stop = False
    pend_entry = 0.0
    pend_sl = 0.0
    pend_expiry = -1

    trades = 0
    wins = 0
    gross_profit = 0.0
    gross_loss = 0.0
    rejected_cost = 0
    cost_r_list = []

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
        nonlocal pos_hc_realized, pos_risk_usd, pos_rem_frac, pos_is_reverse, pos_cost_r, rejected_cost
        sl_dist = abs(entry_px - sl_px)
        if sl_dist <= 1e-9 or balance <= 1.0:
            return False

        # Gate A: Hard Cost/SL <= max_cost_r filter (measured against T1 Raw ECN reference!)
        ref_cost_px = get_cost_px(cfg.symbol, entry_px, FRICTION_TIERS["T1_RawECN"])
        if ref_cost_px / sl_dist > max_cost_r:
            rejected_cost += 1
            return False

        daily_floor = day_start_bal * 0.97
        rem_budget = balance - daily_floor
        if rem_budget <= 0.5:
            return False

        risk_usd = min(balance * 0.02, rem_budget * (0.90 if is_rev else 0.95))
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
        cost_r_list.append(cost_r)
        return True

    def close_position(exit_px: float, hit_sl: bool, bar_idx: int):
        nonlocal balance, daily_locked, pos_dir, trades, wins, gross_profit, gross_loss
        sl_dist = abs(pos_entry - pos_sl)
        raw_r = pos_dir * (exit_px - pos_entry) / sl_dist if sl_dist > 1e-9 else 0.0
        net_r_rem = raw_r - pos_cost_r
        rem_pnl = net_r_rem * pos_risk_usd * pos_rem_frac

        max_loss_cap = -balance * 0.02
        if rem_pnl < max_loss_cap:
            rem_pnl = max_loss_cap

        daily_floor = day_start_bal * 0.97
        if balance + rem_pnl <= daily_floor:
            rem_pnl = daily_floor - balance
            daily_locked = True

        balance += rem_pnl
        net_trade_pnl = pos_hc_realized + rem_pnl
        trades += 1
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

        if balance <= daily_floor + 1e-6:
            daily_locked = True

        if mode == "Hybrid" and hit_sl and (not was_rev) and (not daily_locked):
            if cfg.eod_flat_min is None or min_of_day[bar_idx] < cfg.eod_flat_min - 15:
                rev_dir = -old_dir
                rev_entry = exit_px
                rev_sl = rev_entry - rev_dir * old_sl_dist
                open_position(rev_dir, rev_entry, rev_sl, is_rev=True)

    for i in range(max(start_idx, 66), min(end_idx, len(c))):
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
                        open_position(inv_dir, entry_px, entry_px - inv_dir * sl_dist, is_rev=False)
                    else:
                        open_position(pend_dir, entry_px, pend_sl, is_rev=False)
                pend_dir = 0
            else:
                triggered = False
                fill_px = pend_entry
                if pend_dir == 1 and h[i] >= pend_entry:
                    triggered, fill_px = True, max(o[i], pend_entry)
                elif pend_dir == -1 and l[i] <= pend_entry:
                    triggered, fill_px = True, min(o[i], pend_entry)
                if triggered:
                    if mode == "Reverse":
                        sl_dist = abs(fill_px - pend_sl)
                        inv_dir = -pend_dir
                        open_position(inv_dir, fill_px, fill_px - inv_dir * sl_dist, is_rev=False)
                    else:
                        open_position(pend_dir, fill_px, pend_sl, is_rev=False)
                    pend_dir = 0

        if pos_dir != 0:
            sl_dist = abs(pos_entry - pos_sl)
            worst_px = l[i] if pos_dir == 1 else h[i]
            worst_r = (pos_dir * (worst_px - pos_entry) / sl_dist - pos_cost_r) if sl_dist > 1e-9 else 0.0
            worst_pnl = max(worst_r * pos_risk_usd * pos_rem_frac, -balance * 0.02)
            update_dd(max(balance + worst_pnl, day_start_bal * 0.97))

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

        if pos_dir == 0 and pend_dir == 0 and (not daily_locked) and sig_dir[i] != 0 and i + 1 < min(end_idx, len(c)):
            # Gate B: HTF Regime filter (strictly causal closed HTF bar)
            if use_htf_trend and htf_regime[i] != sig_dir[i]:
                continue
            if cfg.eod_flat_min is None or min_of_day[i] < cfg.eod_flat_min - 5:
                pend_dir = int(sig_dir[i])
                pend_is_stop = bool(sig_is_stop[i])
                pend_entry = float(sig_entry[i]) if pend_is_stop else 0.0
                pend_sl = float(sig_sl[i])
                pend_expiry = i + 2 if pend_is_stop else i + 1

    if pos_dir != 0:
        close_position(c[min(end_idx, len(c)) - 1], hit_sl=False, bar_idx=min(end_idx, len(c)) - 1)

    pf = (gross_profit / gross_loss) if gross_loss > 0 else (99.0 if gross_profit > 0 else 0.0)
    win_rate = (wins / trades * 100.0) if trades > 0 else 0.0
    med_cost_r = float(np.median(cost_r_list)) if cost_r_list else 0.0

    return {
        "final_balance": round(balance, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "trades": trades,
        "win_rate_pct": round(win_rate, 1),
        "profit_factor": round(pf, 2),
        "med_cost_r": round(med_cost_r, 3),
        "rejected_cost": rejected_cost,
    }


def main():
    cache = {}
    results = []

    split_ts = pd.Timestamp("2024-12-23 00:00:00", tz="UTC").value
    y1_ts = pd.Timestamp("2025-12-23 00:00:00", tz="UTC").value

    for row in UPGRADED_SETUPS:
        uid, name, sym, tf, csv_file, resamp, setup_type, mode, wins_utc, w_lbl, eod_f, rr, hc_rr, htf_rule, use_htf = row
        key = (csv_file, resamp, htf_rule)
        if key not in cache:
            cache[key] = load_and_resample(csv_file, resamp, htf_rule)
        data = cache[key]
        cfg = StrategyConfig(0, uid, name, sym, tf, csv_file, setup_type, wins_utc, w_lbl, eod_f, rr, hc_rr)
        sig_dir, sig_entry, sig_sl, sig_is_stop = generate_signals(data, cfg)

        n = len(data["c"])
        split_idx = int(np.searchsorted(data["ts_ns"], split_ts))
        y1_idx = int(np.searchsorted(data["ts_ns"], y1_ts))

        # Evaluate at T1_RawECN (full 5Y, Early 3Y IS, Recent 2Y OOS, 1Y) and T2_StdRetail (full 5Y, 1Y)
        t1_5y = run_upgraded_backtest(data, sig_dir, sig_entry, sig_sl, sig_is_stop, cfg, 0, n, mode, FRICTION_TIERS["T1_RawECN"], use_htf)
        t1_is = run_upgraded_backtest(data, sig_dir, sig_entry, sig_sl, sig_is_stop, cfg, 0, split_idx, mode, FRICTION_TIERS["T1_RawECN"], use_htf)
        t1_oos = run_upgraded_backtest(data, sig_dir, sig_entry, sig_sl, sig_is_stop, cfg, split_idx, n, mode, FRICTION_TIERS["T1_RawECN"], use_htf)
        t1_1y = run_upgraded_backtest(data, sig_dir, sig_entry, sig_sl, sig_is_stop, cfg, y1_idx, n, mode, FRICTION_TIERS["T1_RawECN"], use_htf)
        t2_5y = run_upgraded_backtest(data, sig_dir, sig_entry, sig_sl, sig_is_stop, cfg, 0, n, mode, FRICTION_TIERS["T2_StdRetail"], use_htf)
        t2_1y = run_upgraded_backtest(data, sig_dir, sig_entry, sig_sl, sig_is_stop, cfg, y1_idx, n, mode, FRICTION_TIERS["T2_StdRetail"], use_htf)

        results.append({
            "uid": uid, "name": name, "symbol": sym, "tf": tf, "mode": mode, "htf": htf_rule if use_htf else "None",
            "t1_5y": t1_5y, "t1_is": t1_is, "t1_oos": t1_oos, "t1_1y": t1_1y,
            "t2_5y": t2_5y, "t2_1y": t2_1y,
        })

    # Sort by T1 Raw ECN 5Y Final Balance descending
    results.sort(key=lambda x: x["t1_5y"]["final_balance"], reverse=True)

    with open(os.path.join(OUT_DIR, "phase3_upgrade_results.json"), "w") as f:
        json.dump(results, f, indent=2)

    print("=== PHASE 3 STRUCTURAL UPGRADE (COST/SL <= 0.08R + HTF REGIME) RANKED BY 5Y T1 RAW ECN ===")
    for r in results:
        a, is3, oos2, y1, s5, s1 = r["t1_5y"], r["t1_is"], r["t1_oos"], r["t1_1y"], r["t2_5y"], r["t2_1y"]
        print(f"{r['uid']} {r['symbol']:6s} {r['tf']:3s} {r['name']:24s} | Cost={a['med_cost_r']:.3f}R | "
              f"5Y_T1: ${a['final_balance']:8.2f} (DD {a['max_dd_pct']:4.1f}%, {a['trades']:3d} tr, WR {a['win_rate_pct']:4.1f}%, PF {a['profit_factor']:4.2f}) | "
              f"IS(3Y): ${is3['final_balance']:7.2f} | OOS(2Y): ${oos2['final_balance']:7.2f} | "
              f"1Y_T1: ${y1['final_balance']:7.2f} | 5Y_T2: ${s5['final_balance']:8.2f}")

if __name__ == "__main__":
    main()
