# تغییرات دور دوم: زمان‌بندی هوشمند و پشتیبانی از Stockfish

## چه چیزی اضافه شد

- `engine/time_manager.py`: محاسبهٔ زمان هر حرکت بر اساس ساعت باقی‌مانده و increment.
  هیچ حرکتی بیش از ۲۵٪ ساعت باقی‌مانده نمی‌گیرد و همیشه ذخیرهٔ ۰٫۳ ثانیه‌ای نگه داشته می‌شود.
- `engine/external.py`: اتصال به هر موتور UCI (مثل Stockfish). اگر باینری پیدا نشود، موتور داخلی استفاده می‌شود.
- `platform/lichess_bot.py`: اگر ساعت در gameState موجود باشد، زمان از ساعت محاسبه می‌شود؛ در غیر این صورت `time_limit` قدیمی استفاده می‌شود. پارامتر جدید `external_engine` اختیاری است.
- `tests/test_time_and_external.py`: ۱۵ تست جدید (۳ تست با Stockfish واقعی اجرا می‌شود اگر نصب باشد).

## تغییر رفتاری مهم

در بازی‌هایی که ساعت دارند، دیگر زمان ثابت ۱٫۵ ثانیه استفاده نمی‌شود. مثلاً در 5+3 حدود ۱۲ ثانیه برای هر حرکت صرف می‌شود. اگر این مقدار را نمی‌خواهید، `allocate_time` را با `max_time` کوچک‌تر صدا بزنید.

## نصب Stockfish

    sudo apt install stockfish        # Ubuntu/Debian
    export STOCKFISH_PATH=/usr/games/stockfish

سپس در کد:

    from chess_ai.engine.external import ExternalEngine, find_uci_binary
    engine = ExternalEngine(find_uci_binary(), skill_level=20)

Stockfish تحت GPLv3 منتشر می‌شود؛ اگر بات را توزیع می‌کنید، شرایط آن را بخوانید.

## نتیجهٔ محدود

۴ بازی کوتاه (۰٫۳ ثانیه برای موتور داخلی، ۰٫۱ ثانیه برای Stockfish با Skill Level 3):
موتور داخلی ۰ برد، ۴ باخت. این عدد نشان می‌دهد که موتور Python هنوز با موتورهای قوی فاصلهٔ زیادی دارد.
برای تعیین Elo باید مجموعهٔ بزرگ‌تری بازی شود.
