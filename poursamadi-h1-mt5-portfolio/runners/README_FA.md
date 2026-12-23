# راهنمای اجرای خودکار بک‌تست‌های MT5 روی سرور ویندوز و لینوکس

این بسته شامل اسکریپت‌های اجرای خودکار کامپایل و بک‌تست برای هر دو سیستم‌عامل است:
- `strategy_matrix.csv` — جدول مشترک نام اکسپرت‌ها، نمادها و بازه‌های زمانی (۳ ماهه، ۱ ساله، ۳ ساله و ۵ ساله).
- `run_mt5_tests.ps1` — اسکریپت PowerShell برای سرور **ویندوز (Windows VPS)**.
- `run_mt5_tests_linux.sh` — اسکریپت Bash برای سرور **لینوکس (Ubuntu/Debian VPS)** با استفاده از `Wine` و `Xvfb` (کاملاً بدون نیاز به محیط گرافیکی).

---

## ۱. آماده‌سازی مشترک (قبل از اجرای اسکریپت)
1. فایل‌های `.mq5` بسته قبلی (`Poursamadi_H1_Portfolio_MQL5.zip`) را در مسیر زیر داخل پوشه MetaTrader 5 کپی کنید:
   `MQL5/Experts/PoursamadiH1/`
2. یک‌بار MetaTrader 5 را باز کرده و به حساب دمو/واقعی بروکر خود (ترجیحاً حساب Raw ECN) لاگین کنید تا دیتای تاریخی نمادها (`XAUUSD`, `BTCUSD`, `SOLUSD`) دانلود شود و تیک ذخیره پسورد فعال باشد.
3. اگر بروکر شما پسوند نماد دارد (مثل `XAUUSD.raw` یا `XAUUSDm`)، نیازی به ویرایش CSV نیست؛ کافی است پارامتر `SymbolSuffix` را به اسکریپت بدهید.

---

## ۲. اجرا روی سرور ویندوز (PowerShell)
PowerShell را در پوشه همین فایل‌ها باز کنید و دستور زیر را اجرا کنید:

```powershell
powershell -ExecutionPolicy Bypass -File .un_mt5_tests.ps1 `
  -Mt5Dir "C:\Program Files\MetaTrader 5" `
  -Portable `
  -SymbolSuffix "" `
  -Model 4 `
  -Horizons "3M","1Y","3Y","5Y"
```

خروجی گزارش‌ها (`.htm` و `.xml`) در پوشه `reports/` داخل مسیر MetaTrader 5 ذخیره می‌شوند.

---

## ۳. اجرا روی سرور لینوکس (Ubuntu / Debian + Wine)
ابتدا پیش‌نیازها را نصب کنید (در صورتی که قبلاً نصب نشده‌اند):

```bash
sudo dpkg --add-architecture i386
sudo apt-get update && sudo apt-get install -y wine64 xvfb
```

سپس دسترسی اجرا به اسکریپت بدهید و اجرا کنید:

```bash
chmod +x run_mt5_tests_linux.sh
MT5_DIR="$HOME/.mt5_wine/drive_c/Program Files/MetaTrader 5" SYMBOL_SUFFIX="" MODEL=4 HORIZONS="3M 1Y 3Y 5Y" ./run_mt5_tests_linux.sh
```

### نکات مهم
- مقدار `MODEL=4` معادل **Every tick based on real ticks** (دقیق‌ترین حالت) و `MODEL=1` معادل **1-minute OHLC** (سریع‌تر) است.
- به دلیل تنظیم `ShutdownTerminal=1` در فایل‌های `.ini`، پس از اتمام هر تست، MT5 خودکار بسته شده و بلافاصله تست بعدی شروع می‌شود.
- پس از پایان تست‌ها، کافی است فایل‌های `.htm` پوشه `reports/` را اینجا ارسال کنید تا مقایسه دقیق با نتایج پایتون انجام شود.
