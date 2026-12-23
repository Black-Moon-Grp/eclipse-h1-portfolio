#!/usr/bin/env bash
# ==============================================================================
# Automated MetaTrader 5 Compiler & Strategy Tester Runner (Linux VPS via Wine)
# Requires: wine, xvfb (xvfb-run), and MT5 installed inside WINEPREFIX
# ==============================================================================
set -euo pipefail

# --- Configuration (edit these paths for your Linux VPS) ---
export WINEPREFIX="${WINEPREFIX:-$HOME/.mt5_wine}"
export WINEDEBUG="${WINEDEBUG:--all}"
MT5_DIR="${MT5_DIR:-$WINEPREFIX/drive_c/Program Files/MetaTrader 5}"
PORTABLE="${PORTABLE:-1}"               # 1 = /portable (recommended), 0 = default AppData
SYMBOL_SUFFIX="${SYMBOL_SUFFIX:-}"      # e.g. ".raw" or "m" if broker uses suffixes
DEPOSIT="${DEPOSIT:-1000}"
CURRENCY="${CURRENCY:-USD}"
LEVERAGE="${LEVERAGE:-100}"
MODEL="${MODEL:-4}"                     # 4 = Every tick based on real ticks; 1 = 1-minute OHLC
HORIZONS="${HORIZONS:-1Y 5Y}"           # Space-separated subset of: 3M 1Y 3Y 5Y

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CSV_PATH="$SCRIPT_DIR/strategy_matrix.csv"
INI_DIR="$SCRIPT_DIR/generated_ini"
LOG_DIR="$SCRIPT_DIR/compile_logs"
EXPERTS_DIR="$MT5_DIR/MQL5/Experts/PoursamadiH1"

# --- Preflight Checks ---
for cmd in wine winepath xvfb-run; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "[ERROR] Missing dependency: $cmd"
        echo "Install on Ubuntu/Debian: sudo apt-get update && sudo apt-get install -y wine64 xvfb"
        exit 1
    fi
done

TERMINAL_EXE="$MT5_DIR/terminal64.exe"
METAEDITOR_EXE="$MT5_DIR/metaeditor64.exe"

[[ -f "$TERMINAL_EXE" ]]   || { echo "[ERROR] terminal64.exe not found at $TERMINAL_EXE"; exit 1; }
[[ -f "$METAEDITOR_EXE" ]] || { echo "[ERROR] metaeditor64.exe not found at $METAEDITOR_EXE"; exit 1; }
[[ -f "$CSV_PATH" ]]       || { echo "[ERROR] Missing $CSV_PATH"; exit 1; }
[[ -d "$EXPERTS_DIR" ]]    || { echo "[ERROR] Copy your .mq5 files into $EXPERTS_DIR first"; exit 1; }

mkdir -p "$INI_DIR" "$LOG_DIR" "$MT5_DIR/reports"

PORTABLE_FLAG=""
[[ "$PORTABLE" == "1" ]] && PORTABLE_FLAG="/portable"

# --- Step 1: Compile all .mq5 files headlessly ---
echo "=== Step 1: Compiling .mq5 Experts (Wine + Xvfb) ==="
shopt -s nullglob
for mq5 in "$EXPERTS_DIR"/*.mq5; do
    base="$(basename "$mq5" .mq5)"
    log_unix="$LOG_DIR/${base}.log"
    mq5_win="$(winepath -w "$mq5")"
    log_win="$(winepath -w "$log_unix")"

    xvfb-run -a wine "$METAEDITOR_EXE" /compile:"$mq5_win" /log:"$log_win" $PORTABLE_FLAG || true

    if [[ -f "${mq5%.mq5}.ex5" ]]; then
        echo "[OK] Compiled: ${base}.mq5"
    else
        echo "[FAIL] Compile error in ${base}.mq5 — check $log_unix"
        [[ -f "$log_unix" ]] && iconv -f UTF-16LE -t UTF-8 "$log_unix" 2>/dev/null | tail -n 15 || true
    fi
done

# --- Step 2: Run MT5 Strategy Tester sequentially ---
echo ""
echo "=== Step 2: Running MT5 Strategy Tester (Headless) ==="
tail -n +2 "$CSV_PATH" | while IFS=, read -r ea_name symbol period from_3m from_1y from_3y from_5y to_date; do
    # Strip trailing CR if edited on Windows
    to_date="${to_date//$'\r'/}"
    sym="${symbol}${SYMBOL_SUFFIX}"

    for h in $HORIZONS; do
        case "$h" in
            3M) from_date="$from_3m" ;;
            1Y) from_date="$from_1y" ;;
            3Y) from_date="$from_3y" ;;
            5Y) from_date="$from_5y" ;;
            *)  echo "[WARN] Unknown horizon: $h"; continue ;;
        esac

        tag="${ea_name}_${sym}_${h}"
        ini_unix="$INI_DIR/${tag}.ini"
        ini_win="$(winepath -w "$ini_unix")"

        cat > "$ini_unix" <<EOF
[Tester]
Expert=PoursamadiH1\\${ea_name}.ex5
Symbol=${sym}
Period=${period}
Model=${MODEL}
ExecutionMode=0
Optimization=0
FromDate=${from_date}
ToDate=${to_date}
ForwardMode=0
Deposit=${DEPOSIT}
Currency=${CURRENCY}
ProfitInPips=0
Leverage=${LEVERAGE}
Report=reports\\${tag}
ReplaceReport=1
ShutdownTerminal=1
Visual=0
EOF

        echo "Running $tag ($from_date -> $to_date)..."
        xvfb-run -a wine "$TERMINAL_EXE" /config:"$ini_win" $PORTABLE_FLAG
        echo "  [DONE] Report: $MT5_DIR/reports/${tag}.htm"
    done
done

echo ""
echo "All Linux MT5 backtests completed. Reports saved in: $MT5_DIR/reports/"
