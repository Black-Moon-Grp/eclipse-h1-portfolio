import json
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple, Dict
import numpy as np
import pandas as pd

DATA_DIR = "data_raw"
OUT_DIR = "artifacts/file_generation/ttl=63d/intermediate"
os.makedirs(OUT_DIR, exist_ok=True)

HORIZONS = {
    "3M": "2026-09-23 00:00:00",
    "1Y": "2025-12-23 00:00:00",
    "3Y": "2023-12-23 00:00:00",
    "5Y": "2021-12-23 00:00:00",
}

@dataclass
class StrategyConfig:
    rank_init: int
    code: str
    name: str
    symbol: str
    tf: str
    csv_file: str
    setup_type: str
    windows_utc: List[Tuple[int, int]]
    window_label: str
    eod_flat_min: Optional[int]
    rr_target: float
    half_close_rr: Optional[float]


STRATEGIES: List[StrategyConfig] = [
    StrategyConfig(1, "Strat01", "SP2L + P-Gap", "XAUUSD", "M5", "XAUUSD_M5_5y.csv",
                   "sp2l", [(12*60+30, 16*60+30)], "12:30–16:30 (flat 20:55)", 20*60+55, 2.0, None),
    StrategyConfig(2, "Strat02", "MicroMap E2 (H2/L2)", "BTCUSD", "M15", "BTCUSD_M15_5y.csv",
                   "micromap_e2", [(13*60, 20*60)], "13:00–20:00 (24/7)", None, 3.0, 2.0),
    StrategyConfig(3, "Strat03", "Pro BTB", "EURUSD", "M5", "EURUSD_M5_5y.csv",
                   "pro_btb", [(7*60, 15*60)], "07:00–15:00 (flat 20:55)", 20*60+55, 2.0, None),
    StrategyConfig(4, "Strat04", "SP2L + P-Gap", "ETHUSD", "M15", "ETHUSD_M15_5y.csv",
                   "sp2l", [(13*60, 21*60)], "13:00–21:00 (24/7)", None, 2.5, None),
    StrategyConfig(5, "Strat05", "E-Gap Reversal", "XAUUSD", "M15", "XAUUSD_M15_5y.csv",
                   "egap_rev", [(13*60+30, 17*60+30)], "13:30–17:30 (flat 20:55)", 20*60+55, 2.5, None),
    StrategyConfig(6, "Strat06", "MicroMap Inside Bar", "GBPUSD", "M5", "GBPUSD_M5_5y.csv",
                   "micromap_ib", [(7*60, 11*60)], "07:00–11:00 (flat 20:55)", 20*60+55, 3.0, 2.0),
    StrategyConfig(7, "Strat07", "Pro BTB Macro", "BTCUSD", "H1", "BTCUSD_H1_5y.csv",
                   "pro_btb", [(0, 24*60)], "00:00–23:59 (24/7)", None, 2.5, None),
    StrategyConfig(8, "Strat08", "SP2L TimePoint", "USDJPY", "M15", "USDJPY_M15_5y.csv",
                   "sp2l", [(0, 3*60), (12*60+30, 16*60)], "00:00–03:00 & 12:30–16:00", 20*60+55, 2.0, None),
    StrategyConfig(9, "Strat09", "MicroMap E3 (H3/L3)", "SOLUSD", "M15", "SOLUSD_M15_5y.csv",
                   "micromap_e3", [(13*60, 21*60)], "13:00–21:00 (24/7)", None, 3.0, 2.0),
    StrategyConfig(10, "Strat10", "NY Close BTB", "XAUUSD", "M5", "XAUUSD_M5_5y.csv",
                   "pro_btb", [(18*60, 20*60+30)], "18:00–20:30 (flat 20:55)", 20*60+55, 2.0, None),
]


def load_data(csv_file: str) -> Dict[str, np.ndarray]:
    path = os.path.join(DATA_DIR, csv_file)
    df = pd.read_csv(path)
    nans = int(df[["open", "high", "low", "close"]].isna().sum().sum())
    dups = int(df["ts"].duplicated().sum())
    if nans > 0 or dups > 0:
        df = df.dropna(subset=["open", "high", "low", "close"]).drop_duplicates(subset=["ts"])
    ts = pd.to_datetime(df["ts"], utc=True)
    o = df["open"].to_numpy(dtype=np.float64)
    h = df["high"].to_numpy(dtype=np.float64)
    l = df["low"].to_numpy(dtype=np.float64)
    c = df["close"].to_numpy(dtype=np.float64)

    ema60 = pd.Series(c).ewm(span=60, adjust=False).mean().to_numpy(dtype=np.float64)
    prev_c = np.roll(c, 1)
    prev_c[0] = c[0]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    atr14 = pd.Series(tr).ewm(alpha=1.0/14.0, adjust=False).mean().to_numpy(dtype=np.float64)
    hh20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(dtype=np.float64)
    ll20 = pd.Series(l).rolling(20).min().shift(1).to_numpy(dtype=np.float64)

    minute_of_day = (ts.dt.hour * 60 + ts.dt.minute).to_numpy(dtype=np.int32)
    day_id = (ts.dt.year * 10000 + ts.dt.month * 100 + ts.dt.day).to_numpy(dtype=np.int32)
    ts_ns = ts.astype("int64").to_numpy()

    return {
        "rows": len(c), "nans": nans, "dups": dups,
        "start": str(ts.iloc[0]), "end": str(ts.iloc[-1]),
        "ts_ns": ts_ns, "day_id": day_id, "min_of_day": minute_of_day,
        "o": o, "h": h, "l": l, "c": c,
        "ema60": ema60, "atr14": atr14, "hh20": hh20, "ll20": ll20,
    }


def in_windows(min_arr: np.ndarray, windows: List[Tuple[int, int]]) -> np.ndarray:
    mask = np.zeros(len(min_arr), dtype=bool)
    for start_m, end_m in windows:
        mask |= (min_arr >= start_m) & (min_arr < end_m)
    return mask


def generate_signals(data: Dict[str, np.ndarray], cfg: StrategyConfig):
    n = len(data["c"])
    o, h, l, c = data["o"], data["h"], data["l"], data["c"]
    ema60, atr = data["ema60"], data["atr14"]
    hh20, ll20 = data["hh20"], data["ll20"]
    win_mask = in_windows(data["min_of_day"], cfg.windows_utc)

    sig_dir = np.zeros(n, dtype=np.int8)
    sig_entry = np.full(n, np.nan, dtype=np.float64)
    sig_sl = np.full(n, np.nan, dtype=np.float64)
    sig_is_stop = np.zeros(n, dtype=bool)

    rng = np.maximum(h - l, 1e-12)
    body = np.abs(c - o)
    bull = c > o
    bear = c < o

    if cfg.setup_type == "sp2l":
        for i in range(65, n - 2):
            if not win_mask[i] or atr[i] <= 0:
                continue
            if (bull[i-2] and body[i-2] >= 0.55 * rng[i-2] and rng[i-2] >= 1.0 * atr[i-2]
                and l[i-1] > h[i-3]
                and bear[i] and l[i] > l[i-2] and c[i] > ema60[i]):
                sl = l[i] - 0.10 * atr[i]
                risk = h[i] - sl
                if 0.4 * atr[i] <= risk <= 3.0 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = 1, h[i], sl, True
            elif (bear[i-2] and body[i-2] >= 0.55 * rng[i-2] and rng[i-2] >= 1.0 * atr[i-2]
                  and h[i-1] < l[i-3]
                  and bull[i] and h[i] < h[i-2] and c[i] < ema60[i]):
                sl = h[i] + 0.10 * atr[i]
                risk = sl - l[i]
                if 0.4 * atr[i] <= risk <= 3.0 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = -1, l[i], sl, True

    elif cfg.setup_type == "micromap_e2":
        for i in range(65, n - 2):
            if not win_mask[i] or atr[i] <= 0:
                continue
            if (bull[i-2] and rng[i-2] >= 1.2 * atr[i-2] and body[i-2] >= 0.5 * rng[i-2]
                and c[i-2] > ema60[i-2]
                and h[i-1] < h[i-2] and h[i] < h[i-1]
                and l[i] > l[i-2] and c[i] > ema60[i]):
                sl = min(l[i], l[i-1]) - 0.10 * atr[i]
                risk = h[i] - sl
                if 0.4 * atr[i] <= risk <= 3.0 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = 1, h[i], sl, True
            elif (bear[i-2] and rng[i-2] >= 1.2 * atr[i-2] and body[i-2] >= 0.5 * rng[i-2]
                  and c[i-2] < ema60[i-2]
                  and l[i-1] > l[i-2] and l[i] > l[i-1]
                  and h[i] < h[i-2] and c[i] < ema60[i]):
                sl = max(h[i], h[i-1]) + 0.10 * atr[i]
                risk = sl - l[i]
                if 0.4 * atr[i] <= risk <= 3.0 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = -1, l[i], sl, True

    elif cfg.setup_type == "micromap_e3":
        for i in range(65, n - 2):
            if not win_mask[i] or atr[i] <= 0:
                continue
            if (bull[i-3] and rng[i-3] >= 1.2 * atr[i-3] and body[i-3] >= 0.5 * rng[i-3]
                and c[i-3] > ema60[i-3]
                and h[i-2] < h[i-3] and h[i-1] < h[i-2] and h[i] < h[i-1]
                and l[i] > l[i-3] and c[i] > ema60[i]):
                sl = min(l[i], l[i-1]) - 0.10 * atr[i]
                risk = h[i] - sl
                if 0.4 * atr[i] <= risk <= 3.5 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = 1, h[i], sl, True
            elif (bear[i-3] and rng[i-3] >= 1.2 * atr[i-3] and body[i-3] >= 0.5 * rng[i-3]
                  and c[i-3] < ema60[i-3]
                  and l[i-2] > l[i-3] and l[i-1] > l[i-2] and l[i] > l[i-1]
                  and h[i] < h[i-3] and c[i] < ema60[i]):
                sl = max(h[i], h[i-1]) + 0.10 * atr[i]
                risk = sl - l[i]
                if 0.4 * atr[i] <= risk <= 3.5 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = -1, l[i], sl, True

    elif cfg.setup_type == "micromap_ib":
        for i in range(65, n - 2):
            if not win_mask[i] or atr[i] <= 0:
                continue
            if h[i] <= h[i-1] and l[i] >= l[i-1]:
                if (bull[i-1] and rng[i-1] >= 1.3 * atr[i-1] and body[i-1] >= 0.55 * rng[i-1]
                    and c[i-1] > ema60[i-1]):
                    sl = l[i] - 0.10 * atr[i]
                    risk = h[i] - sl
                    if 0.35 * atr[i] <= risk <= 2.5 * atr[i]:
                        sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = 1, h[i], sl, True
                elif (bear[i-1] and rng[i-1] >= 1.3 * atr[i-1] and body[i-1] >= 0.55 * rng[i-1]
                      and c[i-1] < ema60[i-1]):
                    sl = h[i] + 0.10 * atr[i]
                    risk = sl - l[i]
                    if 0.35 * atr[i] <= risk <= 2.5 * atr[i]:
                        sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = -1, l[i], sl, True

    elif cfg.setup_type == "pro_btb":
        bo_dir = 0
        bo_level = 0.0
        bo_origin_extreme = 0.0
        bo_bar = -100
        bo_extended = False

        for i in range(65, n - 2):
            if atr[i] <= 0 or np.isnan(hh20[i]):
                continue
            if bull[i] and c[i] > hh20[i] and rng[i] >= 1.1 * atr[i] and body[i] >= 0.5 * rng[i]:
                bo_dir, bo_level, bo_origin_extreme, bo_bar = 1, hh20[i], l[i], i
                bo_extended = (h[i] - bo_level) >= 1.0 * atr[i]
                continue
            elif bear[i] and c[i] < ll20[i] and rng[i] >= 1.1 * atr[i] and body[i] >= 0.5 * rng[i]:
                bo_dir, bo_level, bo_origin_extreme, bo_bar = -1, ll20[i], h[i], i
                bo_extended = (bo_level - l[i]) >= 1.0 * atr[i]
                continue

            if bo_dir == 0:
                continue
            age = i - bo_bar
            if age > 24:
                bo_dir = 0
                continue

            if bo_dir == 1:
                if (h[i] - bo_level) >= 1.0 * atr[i]:
                    bo_extended = True
                if bo_extended and age >= 3 and win_mask[i]:
                    if l[i] <= bo_level + 0.25 * atr[i] and l[i] >= bo_origin_extreme - 0.5 * atr[i] and bull[i] and c[i] > bo_level:
                        sl = min(l[i], bo_origin_extreme) - 0.15 * atr[i]
                        risk = c[i] - sl
                        if 0.4 * atr[i] <= risk <= 3.5 * atr[i]:
                            sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = 1, np.nan, sl, False
                            bo_dir = 0
            elif bo_dir == -1:
                if (bo_level - l[i]) >= 1.0 * atr[i]:
                    bo_extended = True
                if bo_extended and age >= 3 and win_mask[i]:
                    if h[i] >= bo_level - 0.25 * atr[i] and h[i] <= bo_origin_extreme + 0.5 * atr[i] and bear[i] and c[i] < bo_level:
                        sl = max(h[i], bo_origin_extreme) + 0.15 * atr[i]
                        risk = sl - c[i]
                        if 0.4 * atr[i] <= risk <= 3.5 * atr[i]:
                            sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = -1, np.nan, sl, False
                            bo_dir = 0

    elif cfg.setup_type == "egap_rev":
        for i in range(65, n - 2):
            if not win_mask[i] or atr[i] <= 0:
                continue
            if ((h[i-1] - ema60[i-1]) >= 1.8 * atr[i-1]
                and bull[i-1] and rng[i-1] >= 1.5 * atr[i-1] and l[i-1] > h[i-3]
                and bear[i] and c[i] < (o[i-1] + c[i-1]) * 0.5):
                sl = max(h[i], h[i-1]) + 0.15 * atr[i]
                risk = sl - c[i]
                if 0.4 * atr[i] <= risk <= 3.5 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = -1, np.nan, sl, False
            elif ((ema60[i-1] - l[i-1]) >= 1.8 * atr[i-1]
                  and bear[i-1] and rng[i-1] >= 1.5 * atr[i-1] and h[i-1] < l[i-3]
                  and bull[i] and c[i] > (o[i-1] + c[i-1]) * 0.5):
                sl = min(l[i], l[i-1]) - 0.15 * atr[i]
                risk = c[i] - sl
                if 0.4 * atr[i] <= risk <= 3.5 * atr[i]:
                    sig_dir[i], sig_entry[i], sig_sl[i], sig_is_stop[i] = 1, np.nan, sl, False

    return sig_dir, sig_entry, sig_sl, sig_is_stop


def run_backtest(
    data: Dict[str, np.ndarray],
    sig_dir: np.ndarray,
    sig_entry: np.ndarray,
    sig_sl: np.ndarray,
    sig_is_stop: np.ndarray,
    cfg: StrategyConfig,
    start_idx: int,
    mode: str,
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

    # Pending order queued from closed bar i-1 (either stop or market-on-open)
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
        nonlocal pos_hc_realized, pos_risk_usd, pos_rem_frac, pos_is_reverse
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
        return True

    def close_position(exit_px: float, hit_sl: bool, bar_idx: int):
        nonlocal balance, daily_locked, daily_halts, pos_dir, trades, wins, gross_profit, gross_loss
        sl_dist = abs(pos_entry - pos_sl)
        raw_r = pos_dir * (exit_px - pos_entry) / sl_dist if sl_dist > 1e-9 else 0.0
        rem_pnl = raw_r * pos_risk_usd * pos_rem_frac

        # Emergency 2% per-trade protection cap on gap slippage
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

        # Hybrid immediate reverse on SL hit (only on original trade, max 1 reverse per setup)
        if mode == "Hybrid" and hit_sl and (not was_rev) and (not daily_locked):
            if cfg.eod_flat_min is None or min_of_day[bar_idx] < cfg.eod_flat_min - 15:
                rev_dir = -old_dir
                rev_entry = exit_px
                rev_sl = rev_entry - rev_dir * old_sl_dist
                open_position(rev_dir, rev_entry, rev_sl, is_rev=True)

    for i in range(max(start_idx, 66), n):
        # 1. UTC Day boundary rollover
        d = day_id[i]
        if d != cur_day:
            cur_day = d
            day_start_bal = balance
            daily_locked = False

        # 2. Execute queued market-on-open or pending stop order on bar i
        if pos_dir == 0 and pend_dir != 0:
            if daily_locked or i > pend_expiry or (cfg.eod_flat_min is not None and min_of_day[i] >= cfg.eod_flat_min):
                pend_dir = 0
            elif not pend_is_stop:
                # Market-on-open execution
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

        # 3. Manage open position on bar i (conservative: SL checked before TP)
        if pos_dir != 0:
            sl_dist = abs(pos_entry - pos_sl)
            worst_px = l[i] if pos_dir == 1 else h[i]
            worst_r = pos_dir * (worst_px - pos_entry) / sl_dist if sl_dist > 1e-9 else 0.0
            worst_pnl = max(worst_r * pos_risk_usd * pos_rem_frac, -balance * 0.02)
            update_dd(max(balance + worst_pnl, day_start_bal * 0.97))

            sl_hit = (pos_dir == 1 and l[i] <= pos_sl) or (pos_dir == -1 and h[i] >= pos_sl)
            if sl_hit:
                exit_px = min(o[i], pos_sl) if pos_dir == 1 else max(o[i], pos_sl)
                close_position(exit_px, hit_sl=True, bar_idx=i)
            else:
                if pos_hc_tp > 0 and not pos_hc_done:
                    hc_hit = (pos_dir == 1 and h[i] >= pos_hc_tp) or (pos_dir == -1 and l[i] <= pos_hc_tp)
                    if hc_hit:
                        hc_pnl = cfg.half_close_rr * pos_risk_usd * 0.5
                        balance += hc_pnl
                        pos_hc_realized = hc_pnl
                        pos_hc_done = True
                        pos_rem_frac = 0.5
                        update_dd(balance)

                tp_hit = (pos_dir == 1 and h[i] >= pos_tp) or (pos_dir == -1 and l[i] <= pos_tp)
                if tp_hit:
                    close_position(pos_tp, hit_sl=False, bar_idx=i)
                elif cfg.eod_flat_min is not None and min_of_day[i] >= cfg.eod_flat_min:
                    close_position(c[i], hit_sl=False, bar_idx=i)

        # 4. Queue closed-bar signal from bar i for bar i+1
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

    return {
        "final_balance": round(balance, 2),
        "return_pct": round((balance - 1000.0) / 10.0, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "trades": trades,
        "win_rate_pct": round(win_rate, 1),
        "profit_factor": round(pf, 2),
        "expectancy_r": round(exp_r, 3),
        "daily_halts": daily_halts,
    }


def main():
    cache = {}
    all_results = []
    data_audit = {}

    for cfg in STRATEGIES:
        if cfg.csv_file not in cache:
            cache[cfg.csv_file] = load_data(cfg.csv_file)
            d = cache[cfg.csv_file]
            data_audit[cfg.csv_file] = {
                "rows": d["rows"], "nans": d["nans"], "dups": d["dups"],
                "start": d["start"], "end": d["end"]
            }
        data = cache[cfg.csv_file]
        sig_dir, sig_entry, sig_sl, sig_is_stop = generate_signals(data, cfg)

        h_starts = {
            h_name: int(np.searchsorted(data["ts_ns"], pd.Timestamp(h_str, tz="UTC").value))
            for h_name, h_str in HORIZONS.items()
        }

        strat_res = {
            "code": cfg.code, "name": cfg.name, "symbol": cfg.symbol, "tf": cfg.tf,
            "window_label": cfg.window_label,
            "rr": f"1:{cfg.rr_target:.1f}" + (f" (HC 1:{cfg.half_close_rr:.0f})" if cfg.half_close_rr else ""),
            "modes": {},
        }

        for mode in ["Original", "Reverse", "Hybrid"]:
            strat_res["modes"][mode] = {
                h_name: run_backtest(data, sig_dir, sig_entry, sig_sl, sig_is_stop, cfg, h_starts[h_name], mode)
                for h_name in ["3M", "1Y", "3Y", "5Y"]
            }

        best_mode = max(
            ["Original", "Reverse", "Hybrid"],
            key=lambda m: (strat_res["modes"][m]["1Y"]["final_balance"], strat_res["modes"][m]["5Y"]["final_balance"])
        )
        strat_res["best_mode_1y"] = best_mode
        all_results.append(strat_res)

    with open(os.path.join(OUT_DIR, "backtest_results.json"), "w") as f:
        json.dump({"data_audit": data_audit, "results": all_results}, f, indent=2)

    print("=== DATA AUDIT ===")
    for k, v in data_audit.items():
        print(f"  {k:20s}: {v['rows']:7d} bars | {v['start']} -> {v['end']} | NaNs={v['nans']} Dups={v['dups']}")

    print("\n=== RANKED TOP 10 (BY 1Y FINAL BALANCE, ADOPTED MODE) ===")
    ranked = sorted(all_results, key=lambda x: x["modes"][x["best_mode_1y"]]["1Y"]["final_balance"], reverse=True)
    for rank, r in enumerate(ranked, 1):
        bm = r["best_mode_1y"]
        m3m, m1y, m3y, m5y = [r["modes"][bm][h] for h in ["3M", "1Y", "3Y", "5Y"]]
        print(f"#{rank:2d} {r['code']} {r['symbol']:6s} {r['tf']:3s} {r['name']:20s} | Mode={bm:8s} | RR={r['rr']:13s} | "
              f"1Y: ${m1y['final_balance']:8.2f} (DD {m1y['max_dd_pct']:5.1f}%, {m1y['trades']:3d} tr, WR {m1y['win_rate_pct']:4.1f}%, PF {m1y['profit_factor']:4.2f}, halts={m1y['daily_halts']}) | "
              f"3M: ${m3m['final_balance']:7.2f} ({m3m['trades']:3d} tr, DD {m3m['max_dd_pct']:4.1f}%) | "
              f"3Y: ${m3y['final_balance']:8.2f} ({m3y['trades']:4d} tr, DD {m3y['max_dd_pct']:5.1f}%) | "
              f"5Y: ${m5y['final_balance']:8.2f} ({m5y['trades']:4d} tr, DD {m5y['max_dd_pct']:5.1f}%)")

    print("\n=== ALL 3 MODES (1Y / 5Y FINAL BALANCE) ===")
    for r in ranked:
        o = r["modes"]["Original"]
        rv = r["modes"]["Reverse"]
        hy = r["modes"]["Hybrid"]
        print(f"{r['code']} {r['symbol']:6s} {r['tf']:3s}: "
              f"Orig=1Y:${o['1Y']['final_balance']:7.2f} 5Y:${o['5Y']['final_balance']:7.2f} | "
              f"Rev=1Y:${rv['1Y']['final_balance']:7.2f} 5Y:${rv['5Y']['final_balance']:7.2f} | "
              f"Hyb=1Y:${hy['1Y']['final_balance']:7.2f} 5Y:${hy['5Y']['final_balance']:7.2f} -> {r['best_mode_1y']}")

if __name__ == "__main__":
    main()
