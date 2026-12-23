# Poursamadi H1 Quantitative Portfolio (MT5 + TRA Deterministic Gate)

Quantitative trading portfolio combining **Mohammad Ali Poursamadi's Price Action setups** (SP2L + P-Gap, Pro BTB, E-Gap Reversal) with the **BijectiveLabs/Bitra (TRA)** deterministic risk architecture (*"Rule proposes, deterministic gate decides"*).

## Repository Structure
- `mql5/` — Standalone MetaEditor-ready MQL5 Expert Advisors:
  - `EmergencyAccountProtector.mq5` (2% per-position gap cap + 3% UTC daily drawdown lock `TRA_DAILY_LOCK`)
  - `PoursamadiH1/U18_XAUUSD_H1_SP2L_HTF.mq5` (Magic `200118`)
  - `PoursamadiH1/U07_XAUUSD_H1_EGap_Rev.mq5` (Magic `200107`)
  - `PoursamadiH1/U12_SOLUSD_H1_SP2L_HTF.mq5` (Magic `200112`)
  - `PoursamadiH1/U04_XAUUSD_H1_ProBTB_HTF.mq5` (Magic `200104`)
  - `PoursamadiH1/U08_BTCUSD_H1_ProBTB_HTF.mq5` (Magic `200108`)
- `runners/` — Automated MT5 compile & Strategy Tester scripts for **Windows VPS** (`run_mt5_tests.ps1`) and **Linux VPS via Wine + Xvfb** (`run_mt5_tests_linux.sh`), driven by `strategy_matrix.csv`.
- `backtest/` — Reproducible Python backtest engines (Phase 1 zero-friction, Phase 2 broker friction stress test, Phase 3 H1 structural upgrade, and 5-strategy synchronized portfolio simulator).
- `results/` — Complete JSON outputs from the 5-year (`2021-12-23` to `2026-12-22`) empirical backtests.

## 5-Year Synchronized Portfolio Summary (T1 Raw ECN, $1,000 Initial Deposit)
| Risk / Trade | 5Y Final Balance | CAGR | Max DD | Calmar | Trades / PF | Avg Monthly Corr | Early 3Y IS | Recent 2Y OOS | 1Y Recent |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **0.75%** | **$1,520.05** (+52.0%) | 8.7% | 29.4% | 0.30 | 802 / 1.10 | 0.02 | $1,147.56 | $1,324.60 | $1,368.10 |
| **1.00%** | **$1,688.12** (+68.8%) | 11.0% | 38.0% | 0.29 | 800 / 1.10 | 0.02 | $1,164.57 | $1,449.56 | $1,512.56 |
| **1.50%** | **$2,086.08** (+108.6%) | 15.8% | 50.4% | 0.31 | 787 / 1.11 | 0.03 | $1,110.31 | $1,878.82 | $1,809.80 |

> **Broker Requirement:** A **Raw ECN** account is essential. Under Standard Retail spreads (T2), 5-year portfolio returns flatten to breakeven (~$977–$1,008).

## Quick Push to GitHub
```bash
unzip poursamadi-h1-mt5-portfolio.zip
cd poursamadi-h1-mt5-portfolio
git init -b main
git add .
git commit -m "Initial commit: Poursamadi H1 portfolio, MQL5 EAs, and MT5 runners"
gh repo create poursamadi-h1-mt5-portfolio --private --source=. --push
```
