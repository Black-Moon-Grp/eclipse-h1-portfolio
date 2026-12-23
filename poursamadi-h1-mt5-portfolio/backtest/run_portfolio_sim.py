import json
import os
from typing import Dict, List
import numpy as np
import pandas as pd

from run_backtests import StrategyConfig, generate_signals
from run_phase2_stress import FRICTION_TIERS, get_cost_px
from run_phase3_upgrade import load_and_resample

OUT_DIR = "artifacts/file_generation/ttl=63d/intermediate"

PORTFOLIO_STRATS = [
    ("U18", "XAUUSD H1 SP2L + P-Gap", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "sp2l", [(7*60, 20*60)], 2.5, "4h", True),
    ("U07", "XAUUSD H1 E-Gap Reversal", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "egap_rev", [(0, 24*60)], 2.5, "4h", False),
    ("U12", "SOLUSD H1 SP2L + P-Gap", "SOLUSD", "H1", "SOLUSD_M15_5y.csv", "1h", "sp2l", [(0, 24*60)], 2.5, "1D", True),
    ("U04", "XAUUSD H1 Pro BTB", "XAUUSD", "H1", "XAUUSD_M15_5y.csv", "1h", "pro_btb", [(12*60, 20*60)], 2.5, "4h", True),
    ("U08", "BTCUSD H1 Pro BTB", "BTCUSD", "H1", "BTCUSD_H1_5y.csv", None, "pro_btb", [(0, 24*60)], 2.5, "1D", True),
]


def prepare_streams():
    streams = []
    all_ts = set()
    for uid, name, sym, tf, csv_file, resamp, setup_type, wins_utc, rr, htf_rule, use_htf in PORTFOLIO_STRATS:
        data = load_and_resample(csv_file, resamp, htf_rule)
        cfg = StrategyConfig(0, uid, name, sym, tf, csv_file, setup_type, wins_utc, "", None, rr, None)
        sig_dir, sig_entry, sig_sl, sig_is_stop = generate_signals(data, cfg)
        ts_to_idx = {int(t): idx for idx, t in enumerate(data["ts_ns"])}
        all_ts.update(ts_to_idx.keys())
        streams.append({
            "uid": uid, "name": name, "symbol": sym, "cfg": cfg, "use_htf": use_htf,
            "data": data, "sig_dir": sig_dir, "sig_entry": sig_entry, "sig_sl": sig_sl, "sig_is_stop": sig_is_stop,
            "ts_to_idx": ts_to_idx,
        })
    master_ts = np.array(sorted(all_ts), dtype=np.int64)
    return streams, master_ts


def simulate_portfolio(streams, master_ts, start_ts: int, end_ts: int, risk_pct: float, tier_key: str, max_cost_r: float = 0.08):
    tier_cfg = FRICTION_TIERS[tier_key]
    balance = 1000.0
    peak_eq = 1000.0
    max_dd = 0.0
    cur_day = -1
    day_start_bal = 1000.0
    daily_locked = False
    daily_halts = 0

    # Per-strategy position & pending state
    n_s = len(streams)
    pos = [None] * n_s      # dict or None
    pend = [None] * n_s     # dict or None

    trades = 0
    wins = 0
    gross_profit = 0.0
    gross_loss = 0.0
    strat_pnl = {s["uid"]: 0.0 for s in streams}
    strat_trades = {s["uid"]: 0 for s in streams}
    monthly_pnl = {}  # (year, month) -> {uid: pnl}
    equity_curve = []

    def update_dd(eq: float):
        nonlocal peak_eq, max_dd
        if eq > peak_eq:
            peak_eq = eq
        if peak_eq > 0:
            dd = (peak_eq - eq) / peak_eq
            if dd > max_dd:
                max_dd = dd

    # Filter master_ts range
    s_i = int(np.searchsorted(master_ts, start_ts))
    e_i = int(np.searchsorted(master_ts, end_ts))

    for t_idx in range(s_i, e_i):
        ts_val = int(master_ts[t_idx])
        dt = pd.Timestamp(ts_val, tz="UTC")
        d = dt.year * 10000 + dt.month * 100 + dt.day
        ym = (dt.year, dt.month)

        if d != cur_day:
            cur_day = d
            day_start_bal = balance
            daily_locked = False

        # Step 1: Process each strategy that has a bar at ts_val
        for k, s in enumerate(streams):
            idx = s["ts_to_idx"].get(ts_val)
            if idx is None or idx < 66:
                continue
            data = s["data"]
            o, h, l, c = data["o"][idx], data["h"][idx], data["l"][idx], data["c"][idx]
            sym = s["symbol"]

            # Execute pending order
            if pos[k] is None and pend[k] is not None:
                p = pend[k]
                if daily_locked or idx > p["expiry"]:
                    pend[k] = None
                else:
                    filled = False
                    fill_px = 0.0
                    if not p["is_stop"]:
                        if (p["dir"] == 1 and o > p["sl"]) or (p["dir"] == -1 and o < p["sl"]):
                            filled, fill_px = True, o
                        pend[k] = None
                    else:
                        if p["dir"] == 1 and h >= p["entry"]:
                            filled, fill_px = True, max(o, p["entry"])
                            pend[k] = None
                        elif p["dir"] == -1 and l <= p["entry"]:
                            filled, fill_px = True, min(o, p["entry"])
                            pend[k] = None

                    if filled:
                        sl_dist = abs(fill_px - p["sl"])
                        ref_cost = get_cost_px(sym, fill_px, FRICTION_TIERS["T1_RawECN"])
                        if sl_dist > 1e-9 and (ref_cost / sl_dist) <= max_cost_r and balance > 1.0:
                            daily_floor = day_start_bal * 0.97
                            rem_budget = balance - daily_floor
                            risk_usd = min(balance * risk_pct, rem_budget * 0.90)
                            if risk_usd > 0.5:
                                cost_px = get_cost_px(sym, fill_px, tier_cfg)
                                pos[k] = {
                                    "dir": p["dir"], "entry": fill_px, "sl": p["sl"],
                                    "tp": fill_px + p["dir"] * sl_dist * s["cfg"].rr_target,
                                    "risk_usd": risk_usd, "cost_r": cost_px / sl_dist,
                                    "half_cost": 0.5 * cost_px,
                                }

            # Manage active position
            if pos[k] is not None:
                pk = pos[k]
                sl_dist = abs(pk["entry"] - pk["sl"])
                hc = pk["half_cost"]
                sl_hit = (pk["dir"] == 1 and (l - hc) <= pk["sl"]) or (pk["dir"] == -1 and (h + hc) >= pk["sl"])
                tp_hit = (pk["dir"] == 1 and (h - hc) >= pk["tp"]) or (pk["dir"] == -1 and (l + hc) <= pk["tp"])

                if sl_hit or tp_hit:
                    if sl_hit:
                        exit_px = min(o, pk["sl"]) if pk["dir"] == 1 else max(o, pk["sl"])
                    else:
                        exit_px = pk["tp"]

                    raw_r = pk["dir"] * (exit_px - pk["entry"]) / sl_dist
                    pnl = (raw_r - pk["cost_r"]) * pk["risk_usd"]
                    # Emergency 2% per-position cap
                    if pnl < -balance * 0.02:
                        pnl = -balance * 0.02
                    # Shared 3% daily portfolio floor
                    daily_floor = day_start_bal * 0.97
                    if balance + pnl <= daily_floor:
                        pnl = daily_floor - balance
                        if not daily_locked:
                            daily_locked = True
                            daily_halts += 1

                    balance += pnl
                    trades += 1
                    strat_trades[s["uid"]] += 1
                    strat_pnl[s["uid"]] += pnl
                    monthly_pnl.setdefault(ym, {st["uid"]: 0.0 for st in streams})
                    monthly_pnl[ym][s["uid"]] += pnl

                    if pnl > 0:
                        wins += 1
                        gross_profit += pnl
                    else:
                        gross_loss += abs(pnl)
                    pos[k] = None
                    update_dd(balance)

            # Queue new closed-bar signal
            if pos[k] is None and pend[k] is None and (not daily_locked) and s["sig_dir"][idx] != 0:
                if (not s["use_htf"]) or (data["htf_regime"][idx] == s["sig_dir"][idx]):
                    is_st = bool(s["sig_is_stop"][idx])
                    pend[k] = {
                        "dir": int(s["sig_dir"][idx]),
                        "is_stop": is_st,
                        "entry": float(s["sig_entry"][idx]) if is_st else 0.0,
                        "sl": float(s["sig_sl"][idx]),
                        "expiry": idx + (2 if is_st else 1),
                    }

        # Check combined worst-case floating equity for portfolio DD tracking
        float_worst = 0.0
        for k, s in enumerate(streams):
            if pos[k] is not None:
                idx = s["ts_to_idx"].get(ts_val)
                if idx is not None:
                    pk = pos[k]
                    sl_dist = abs(pk["entry"] - pk["sl"])
                    w_px = s["data"]["l"][idx] if pk["dir"] == 1 else s["data"]["h"][idx]
                    w_r = pk["dir"] * (w_px - pk["entry"]) / sl_dist - pk["cost_r"]
                    float_worst += max(w_r * pk["risk_usd"], -balance * 0.02)
        update_dd(max(balance + float_worst, day_start_bal * 0.97))

        # Force close all if daily lock triggered intrabar
        if daily_locked:
            for k, s in enumerate(streams):
                if pos[k] is not None:
                    pos[k] = None
                    pend[k] = None

        if dt.hour == 23:
            equity_curve.append((str(dt.date()), round(balance, 2)))

    years = max((end_ts - start_ts) / (365.25 * 86400 * 1e9), 0.1)
    cagr = ((balance / 1000.0) ** (1.0 / years) - 1.0) * 100.0 if balance > 0 else -100.0
    pf = (gross_profit / gross_loss) if gross_loss > 0 else 0.0
    wr = (wins / trades * 100.0) if trades > 0 else 0.0

    # Monthly correlation matrix across strategies
    corr_df = pd.DataFrame.from_dict(monthly_pnl, orient="index").fillna(0.0)
    avg_corr = 0.0
    if len(corr_df) > 3:
        cm = corr_df.corr().to_numpy()
        off_diag = cm[~np.eye(cm.shape[0], dtype=bool)]
        avg_corr = float(np.nanmean(off_diag))

    return {
        "final_balance": round(balance, 2),
        "total_return_pct": round((balance - 1000.0) / 10.0, 2),
        "cagr_pct": round(cagr, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "calmar": round(cagr / (max_dd * 100.0), 2) if max_dd > 0 else 0.0,
        "trades": trades,
        "win_rate_pct": round(wr, 1),
        "profit_factor": round(pf, 2),
        "daily_halts": daily_halts,
        "avg_monthly_corr": round(avg_corr, 3),
        "strat_pnl": {k: round(v, 2) for k, v in strat_pnl.items()},
        "strat_trades": strat_trades,
    }


def main():
    streams, master_ts = prepare_streams()
    t_5y = pd.Timestamp("2021-12-23 00:00:00", tz="UTC").value
    t_split = pd.Timestamp("2024-12-23 00:00:00", tz="UTC").value
    t_1y = pd.Timestamp("2025-12-23 00:00:00", tz="UTC").value
    t_end = int(master_ts[-1]) + 1

    out = {}
    for risk_pct in [0.0075, 0.010, 0.015]:
        r_lbl = f"{risk_pct*100:.2f}%"
        out[r_lbl] = {}
        for tier in ["T1_RawECN", "T2_StdRetail"]:
            res_5y = simulate_portfolio(streams, master_ts, t_5y, t_end, risk_pct, tier)
            res_is = simulate_portfolio(streams, master_ts, t_5y, t_split, risk_pct, tier)
            res_oos = simulate_portfolio(streams, master_ts, t_split, t_end, risk_pct, tier)
            res_1y = simulate_portfolio(streams, master_ts, t_1y, t_end, risk_pct, tier)
            out[r_lbl][tier] = {"5Y": res_5y, "IS_3Y": res_is, "OOS_2Y": res_oos, "1Y": res_1y}
            print(f"Risk={r_lbl:5s} | {tier:12s} | "
                  f"5Y: ${res_5y['final_balance']:8.2f} (CAGR {res_5y['cagr_pct']:5.1f}%, DD {res_5y['max_dd_pct']:4.1f}%, Calmar {res_5y['calmar']:.2f}, {res_5y['trades']} tr, PF {res_5y['profit_factor']:.2f}, Corr {res_5y['avg_monthly_corr']:.2f}) | "
                  f"IS(3Y): ${res_is['final_balance']:7.2f} | OOS(2Y): ${res_oos['final_balance']:7.2f} | 1Y: ${res_1y['final_balance']:7.2f}")

    print("\n=== PER-STRATEGY CONTRIBUTION (1.00% RISK, T1_RawECN, 5Y) ===")
    p1 = out["1.00%"]["T1_RawECN"]["5Y"]
    for uid in p1["strat_pnl"]:
        print(f"  {uid}: ${p1['strat_pnl'][uid]:+8.2f} ({p1['strat_trades'][uid]} trades)")

    with open(os.path.join(OUT_DIR, "portfolio_5y_results.json"), "w") as f:
        json.dump(out, f, indent=2)

if __name__ == "__main__":
    main()
