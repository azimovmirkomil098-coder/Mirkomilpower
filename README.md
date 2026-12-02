# BotForge — pulli Telegram bot-konstruktor

Shablonlar: 📈 SMM, 🎬 Kino, 🌸 Anime, ⭐ Stars/Premium (+gift, oʻyin donat), 🛍 Doʻkon, 📝 Mock test, 🎞 Video.

## Fayllar
- `botforge_bot.py` — asosiy bot (bot yaratish, balans, admin panel, health server)
- `core.py` — baza, shablonlar, yordamchilar
- `child.py` — mijoz botlari: menyu, majburiy obuna, admin panel, savdo
- `media.py` — kino/anime: avtomatik kod, qismlar, post, rejalashtirilgan post
- `extras.py` — mock test, video yaratuvchi

## Lokal ishga tushirish
```
pip install -r requirements.txt
export BOT_TOKEN="asosiy_bot_tokeni"
export ADMIN_IDS="telegram_id"
python botforge_bot.py
```

## Render (bepul Web Service)
Build: `pip install -r requirements.txt` · Start: `python botforge_bot.py`
Environment: `BOT_TOKEN`, `ADMIN_IDS`, `PYTHON_VERSION=3.12.3`


## Muhim
- **Bot admini:** bot yaratishda mijoz admin ID sini yuboradi. U botga /start bosgach «👑 Admin panel» chiqadi.
- **Majburiy obuna / post kanallar:** botni oldin kanalga ADMIN qiling.
- **Zaxira:** bepul tarifda disk doimiy emas — bot bazani har 30 daqiqada adminga fayl qilib yuboradi (ichida bot tokenlari bor, begonalarga bermang).
  Tiklash: faylni «/restore» izohi bilan yuboring.
- **Video bot:** rasm/matndan slayd-video (ffmpeg). Bepul serverda bir vaqtda bitta video tayyorlanadi.
- **Narxlar** (Stars, UC, xizmatlar) — namuna. Har bir bot adminlari oʻzlariga moslab oʻzgartiradi.

Tokenlarni hech qachon repoga yozmang — faqat muhit oʻzgaruvchilarida saqlang.
