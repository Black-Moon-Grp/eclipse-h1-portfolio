<#
.SYNOPSIS
    Automated MetaTrader 5 Compiler & Strategy Tester Runner (Windows Server / VPS)
.DESCRIPTION
    1. Compiles all .mq5 files in the Experts subfolder via metaeditor64.exe
    2. Generates .ini files for each strategy x horizon in strategy_matrix.csv
    3. Executes terminal64.exe /config:... sequentially and saves reports
#>

param(
    [string]$Mt5Dir        = "C:\Program Files\MetaTrader 5",
    [string]$DataDir       = "",             # Leave empty to auto-detect or use /portable inside $Mt5Dir
    [switch]$Portable      = $true,          # Recommended on VPS: keeps MQL5\ and reports inside $Mt5Dir
    [string]$SymbolSuffix  = "",             # e.g. ".raw", "m", ".pro" if your broker uses suffixes
    [int]$Deposit          = 1000,
    [string]$Currency      = "USD",
    [int]$Leverage         = 100,
    [int]$Model            = 4,              # 4 = Every tick based on real ticks; 1 = 1-minute OHLC
    [string[]]$Horizons    = @("1Y", "5Y")   # Options: "3M", "1Y", "3Y", "5Y"
)

$ErrorActionPreference = "Stop"

$TerminalExe   = Join-Path $Mt5Dir "terminal64.exe"
$MetaEditorExe = Join-Path $Mt5Dir "metaeditor64.exe"

if (-not (Test-Path $TerminalExe))   { throw "terminal64.exe not found at: $TerminalExe" }
if (-not (Test-Path $MetaEditorExe)) { throw "metaeditor64.exe not found at: $MetaEditorExe" }

if ([string]::IsNullOrWhiteSpace($DataDir)) {
    if ($Portable) {
        $DataDir = $Mt5Dir
    } else {
        $TerminalRoot = Join-Path $env:APPDATA "MetaQuotes\Terminal"
        $Latest = Get-ChildItem $TerminalRoot -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $Latest) { throw "Could not auto-detect MT5 DataDir. Pass -DataDir explicitly." }
        $DataDir = $Latest.FullName
    }
}

$ExpertsDir = Join-Path $DataDir "MQL5\Experts\PoursamadiH1"
$ScriptDir  = Split-Path -Parent $MyInvocation.MyCommand.Path
$CsvPath    = Join-Path $ScriptDir "strategy_matrix.csv"
$IniDir     = Join-Path $ScriptDir "generated_ini"
$LogDir     = Join-Path $ScriptDir "compile_logs"

New-Item -ItemType Directory -Force -Path $IniDir, $LogDir | Out-Null

if (-not (Test-Path $CsvPath))    { throw "Missing strategy_matrix.csv at $CsvPath" }
if (-not (Test-Path $ExpertsDir)) { throw "Copy your .mq5 files into: $ExpertsDir" }

# --- Step 1: Compile all .mq5 files ---
Write-Host "=== Step 1: Compiling .mq5 Experts ===" -ForegroundColor Cyan
$Mq5Files = Get-ChildItem -Path $ExpertsDir -Filter "*.mq5"
foreach ($f in $Mq5Files) {
    $logFile = Join-Path $LogDir ($f.BaseName + ".log")
    $argsList = @("/compile:`"$($f.FullName)`"", "/log:`"$logFile`"")
    if ($Portable) { $argsList += "/portable" }

    $proc = Start-Process -FilePath $MetaEditorExe -ArgumentList $argsList -Wait -PassThru -NoNewWindow
    $ex5Path = [System.IO.Path]::ChangeExtension($f.FullName, ".ex5")
    if (Test-Path $ex5Path) {
        Write-Host "[OK] Compiled: $($f.Name)" -ForegroundColor Green
    } else {
        Write-Host "[FAIL] Compile error in $($f.Name). Check log: $logFile" -ForegroundColor Red
        if (Test-Path $logFile) { Get-Content $logFile | Select-Object -Last 15 }
    }
}

# --- Step 2: Run Strategy Tester sequentially ---
Write-Host "`n=== Step 2: Running MT5 Strategy Tester ===" -ForegroundColor Cyan
$Matrix = Import-Csv $CsvPath

foreach ($row in $Matrix) {
    $eaName = $row.ea_name
    $sym    = $row.symbol + $SymbolSuffix
    $tf     = $row.period
    $toDate = $row.to_date

    foreach ($h in $Horizons) {
        $fromDate = switch ($h) {
            "3M" { $row.from_3m }
            "1Y" { $row.from_1y }
            "3Y" { $row.from_3y }
            "5Y" { $row.from_5y }
            default { throw "Unknown horizon: $h" }
        }

        $tag        = "${eaName}_${sym}_${h}"
        $iniFile    = Join-Path $IniDir "${tag}.ini"
        $reportRel  = "reports\${tag}"

        $iniContent = @"
[Tester]
Expert=PoursamadiH1\${eaName}.ex5
Symbol=${sym}
Period=${tf}
Model=${Model}
ExecutionMode=0
Optimization=0
FromDate=${fromDate}
ToDate=${toDate}
ForwardMode=0
Deposit=${Deposit}
Currency=${Currency}
ProfitInPips=0
Leverage=${Leverage}
Report=${reportRel}
ReplaceReport=1
ShutdownTerminal=1
Visual=0
"@
        Set-Content -Path $iniFile -Value $iniContent -Encoding ASCII

        Write-Host "Running $tag ($fromDate -> $toDate)..." -ForegroundColor Yellow
        $tArgs = @("/config:`"$iniFile`"")
        if ($Portable) { $tArgs += "/portable" }

        $p = Start-Process -FilePath $TerminalExe -ArgumentList $tArgs -Wait -PassThru
        Write-Host "  Finished $tag (exit code: $($p.ExitCode))" -ForegroundColor Green
    }
}

Write-Host "`nAll tests completed. Reports saved under: $(Join-Path $DataDir 'reports')" -ForegroundColor Cyan
