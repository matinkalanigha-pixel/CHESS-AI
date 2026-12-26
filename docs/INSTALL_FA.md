# نصب CHESS-AI از مخزن GitHub

این راهنما برای دریافت یک clone تازه از مخزن است؛ برای انتقال داده‌های شخصی از نسخهٔ قبلی، دیتابیس‌ها و فایل‌های PGN را جداگانه و با بررسی محتوا منتقل کنید.

## نصب در Ubuntu / Debian

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-tk git

git clone https://github.com/matinkalanigha-pixel/CHESS-AI.git
cd CHESS-AI
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## اجرا

```bash
./start_bot.sh
```

از منوی برنامه می‌توان Lichess BOT، چالش‌دادن به BOTهای آنلاین، رابط دسکتاپ و تست‌ها را اجرا کرد.

## تست‌ها

```bash
python -m compileall -q src scripts tests
PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py' -v
```

## Stockfish اختیاری

برای استفاده از موتور خارجی UCI، Stockfish را جداگانه نصب کنید. فایل اجرایی آن در مخزن CHESS-AI قرار ندارد.

```bash
sudo apt install stockfish
```

اگر در `PATH` پیدا نشد:

```bash
export STOCKFISH_PATH="/path/to/stockfish"
```

## داده‌های محلی

دیتابیس‌های SQLite، بازی‌های PGN، فایل‌های خروجی JSONL و لاگ‌ها نباید بدون بررسی به مخزن عمومی اضافه شوند. `.gitignore` آن‌ها را مستثنا می‌کند.
