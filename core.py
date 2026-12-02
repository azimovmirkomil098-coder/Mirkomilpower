"""
core.py — BotForge yadrosi: baza, sozlamalar, shablonlar, AI klient, yordamchilar.
"""
import json
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.types import CallbackQuery

MAIN_TOKEN = os.getenv("BOT_TOKEN", "")
ADMINS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}

TZ = timezone(timedelta(hours=5))  # Toshkent vaqti

# ============================================================ BAZA
DB_PATH = os.getenv("DB_PATH", "botforge.db")
os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row

SCHEMA = """
create table if not exists users(id integer primary key, name text, balance integer default 0);
create table if not exists setting(key text primary key, value text);
create table if not exists bots(id integer primary key autoincrement, token text unique,
    owner integer, username text, template text, design text);
create table if not exists cusers(token text, uid integer, primary key(token, uid));
create table if not exists items(id integer primary key autoincrement, token text, kind text,
    name text, sub text, price integer default 0, file_id text);
create table if not exists orders(id integer primary key autoincrement, token text, uid integer,
    item text, info text, total integer, status text);
create table if not exists payments(id integer primary key autoincrement, uid integer,
    amount integer, status text);
create table if not exists history(id integer primary key autoincrement, ts integer, uid integer,
    uname text, bot text, tpl text, event text, amount integer default 0);
create table if not exists cadmins(token text, uid integer, primary key(token, uid));
create table if not exists chans(id integer primary key autoincrement, token text, kind text,
    chat text, title text, link text);
create table if not exists titles(id integer primary key autoincrement, token text, kind text,
    code integer, name text, genre text, year text, lang text, descr text, poster text,
    file_id text, views integer default 0, ts integer default 0);
create table if not exists episodes(id integer primary key autoincrement, token text,
    title_id integer, num integer, file_id text);
create table if not exists favs(token text, uid integer, title_id integer,
    primary key(token, uid, title_id));
create table if not exists sched(id integer primary key autoincrement, token text,
    title_id integer, chat text, chat_title text, next_ts integer, every integer default 0,
    until_ts integer default 0, del_old integer default 0, last_msg integer default 0,
    sent integer default 0, active integer default 1);
create table if not exists paym(id integer primary key autoincrement, token text,
    name text, info text);
create table if not exists cfg(token text, key text, value text, primary key(token, key));
create table if not exists usage(token text, uid integer, day text, n integer default 0,
    primary key(token, uid, day));
create table if not exists quiz_cat(id integer primary key autoincrement, token text,
    name text, minutes integer default 0);
create table if not exists quiz_q(id integer primary key autoincrement, token text,
    cat integer, q text, opts text, ans integer);
create table if not exists quiz_res(id integer primary key autoincrement, token text,
    uid integer, name text, cat integer, score integer, total integer, ts integer);
"""

COLS = [
    ("bots", "expires", "integer default 0"), ("bots", "active", "integer default 1"),
    ("bots", "warned", "integer default 0"),
    ("items", "cat", "integer default 0"), ("items", "extra", "text default ''"),
    ("items", "photo", "text default ''"),
    ("orders", "kind", "text default ''"), ("orders", "extra", "text default ''"),
    ("orders", "receipt", "text default ''"), ("orders", "ts", "integer default 0"),
    ("cusers", "name", "text default ''"), ("cusers", "ts", "integer default 0"),
    ("cusers", "banned", "integer default 0"), ("cusers", "credits", "integer default 0"),
]


def sql(q, a=()):
    cur = db.execute(q, a)
    db.commit()
    return cur


def one(q, a=()):
    return db.execute(q, a).fetchone()


def many(q, a=()):
    return db.execute(q, a).fetchall()


DEFAULT_SETTINGS = {
    "price_smm": "50000", "price_kino": "50000", "price_anime": "50000", "price_stars": "70000",
    "price_shop": "60000", "price_test": "50000", "price_video": "80000",
    "card": "💳 Karta: 0000 0000 0000 0000 (Ism Familiya)", "admin_contact": "@admin",
    "price_hosting": "20000", "hosting_days": "30",
    "premium_text": ("⭐ Premium hosting\n\nTezkor server, 24/7 barqaror ishlash va ustuvor qoʻllab-quvvatlash.\n\n"
                     "Buyurtma berish va narxlarni bilish uchun adminga murojaat qiling 👇"),
}


def init_db():
    """Bazani yaratish/yangilash (zaxiradan tiklagandan keyin ham chaqiriladi)."""
    db.executescript(SCHEMA)
    for t, c, ddl in COLS:
        try:
            db.execute(f"alter table {t} add column {c} {ddl}")
        except sqlite3.OperationalError:
            pass
    db.execute("update bots set expires=? where expires=0 or expires is null",
               (int(time.time()) + 30 * 86400,))
    for k, v in DEFAULT_SETTINGS.items():
        db.execute("insert or ignore into setting values(?,?)", (k, v))
    db.commit()
    migrate_legacy()


def money(n) -> str:
    try:
        return f"{int(n):,}".replace(",", " ")
    except Exception:
        return str(n)


def fmt(ts) -> str:
    return datetime.fromtimestamp(int(ts), TZ).strftime("%d.%m.%Y %H:%M")


def today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def log(uid, uname, bot, tpl, event, amount=0):
    sql("insert into history(ts,uid,uname,bot,tpl,event,amount) values(?,?,?,?,?,?,?)",
        (int(time.time()), uid, uname, bot, tpl, event, amount))


def setting(k, d=""):
    r = one("select value from setting where key=?", (k,))
    return r["value"] if r else d


def price(tpl):
    return int(setting("price_" + tpl, "50000"))


def balance(uid):
    r = one("select balance from users where id=?", (uid,))
    return r["balance"] if r else 0


def ensure_user(u):
    sql("insert or ignore into users(id,name) values(?,?)", (u.id, u.full_name))


def cget(token, key, default=""):
    r = one("select value from cfg where token=? and key=?", (token, key))
    return r["value"] if r else default


def cset(token, key, value):
    sql("insert or replace into cfg values(?,?,?)", (token, key, str(value)))


def cjson(token, key, default):
    try:
        return json.loads(cget(token, key, "")) if cget(token, key, "") else default
    except Exception:
        return default


def next_code(token) -> int:
    r = one("select coalesce(max(code),99) m from titles where token=?", (token,))
    return int(r["m"]) + 1


def migrate_legacy():
    """Eski versiyadagi kino/anime yozuvlarini yangi jadvallarga koʻchirish (bir marta)."""
    if one("select 1 from setting where key='mig_titles'"):
        return
    now = int(time.time())
    for r in many("select * from items where kind='movie'"):
        code = int(r["sub"]) if str(r["sub"] or "").isdigit() else next_code(r["token"])
        if one("select 1 from titles where token=? and code=?", (r["token"], code)):
            code = next_code(r["token"])
        sql("insert into titles(token,kind,code,name,genre,year,lang,descr,poster,file_id,ts) "
            "values(?,?,?,?,?,?,?,?,?,?,?)",
            (r["token"], "movie", code, r["name"], "", "", "", "", "", r["file_id"], now))
    for g in many("select token, name from items where kind='anime' group by token, name"):
        cur = sql("insert into titles(token,kind,code,name,genre,year,lang,descr,poster,file_id,ts) "
                  "values(?,?,?,?,?,?,?,?,?,?,?)",
                  (g["token"], "anime", next_code(g["token"]), g["name"], "", "", "", "", "", "", now))
        eps = many("select * from items where token=? and kind='anime' and name=? order by id",
                   (g["token"], g["name"]))
        for i, e in enumerate(eps, 1):
            n = int(e["sub"]) if str(e["sub"] or "").isdigit() else i
            sql("insert into episodes(token,title_id,num,file_id) values(?,?,?,?)",
                (g["token"], cur.lastrowid, n, e["file_id"]))
    sql("delete from items where kind in ('movie','anime')")
    sql("insert or replace into setting values('mig_titles','1')")


# ============================================================ VAQT PARSERLARI
def parse_dur(s: str):
    """'30m', '2h', '1d', '1h30m', '2 soat', '45' (daqiqa) -> soniya. Notoʻgʻri boʻlsa None."""
    s = (s or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if s.isdigit():
        return int(s) * 60 or None
    m = re.fullmatch(r"(?:(\d+)(?:kun|d))?(?:(\d+)(?:soat|h))?(?:(\d+)(?:daqiqa|daq|min|m))?", s)
    if not m or not any(m.groups()):
        return None
    d, h, mi = (int(x) if x else 0 for x in m.groups())
    sec = d * 86400 + h * 3600 + mi * 60
    return sec or None


def parse_when(text: str):
    """'hozir', '+30m', '2h', '18:30', '25.12 18:30', '25.12.2026 18:30' -> unix vaqt."""
    t = (text or "").strip().lower()
    now = datetime.now(TZ)
    if t in ("hozir", "now", "0"):
        return int(now.timestamp())
    if t.startswith("+"):
        d = parse_dur(t[1:])
        return int(now.timestamp()) + d if d else None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
    try:
        if m:
            dt = now.replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
            if dt <= now:
                dt += timedelta(days=1)
            return int(dt.timestamp())
        m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s+(\d{1,2}):(\d{2})", t)
        if m:
            dt = datetime(int(m[3] or now.year), int(m[2]), int(m[1]), int(m[4]), int(m[5]), tzinfo=TZ)
            if not m[3] and dt < now:
                dt = dt.replace(year=dt.year + 1)
            return int(dt.timestamp())
    except ValueError:
        return None
    d = parse_dur(t)
    return int(now.timestamp()) + d if d else None


def dur_text(sec: int) -> str:
    if not sec:
        return "—"
    d, r = divmod(int(sec), 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    return " ".join(x for x in (f"{d} kun" if d else "", f"{h} soat" if h else "", f"{m} daq" if m else "") if x)


# ============================================================ SHABLONLAR
COMMON = {"contact": "@admin", "card": "💳 Rekvizit hali kiritilmagan",
          "done": "✅ Buyurtmangiz bajarildi, rahmat!",
          "help": "❓ Savollar boʻlsa «Aloqa» tugmasi orqali admin bilan bogʻlaning."}

TEMPLATES = {
    "smm": {"name": "📈 SMM bot", "welcome": "📈 SMM xizmatlar botiga xush kelibsiz!\nKerakli xizmatni tanlang.",
            "buttons": [("b_serv", "📈 Xizmatlar"), ("b_orders", "📦 Buyurtmalarim"),
                        ("b_pay", "💳 Toʻlov usullari"), ("b_help", "❓ Yordam"), ("b_contact", "☎️ Aloqa")]},
    "kino": {"name": "🎬 Kino bot", "welcome": "🎬 Kino botga xush kelibsiz!\nKino kodini yuboring yoki nomini yozing.",
             "buttons": [("b_code", "🔢 Kod orqali"), ("b_search", "🔍 Nom boʻyicha"), ("b_new", "🔥 Soʻnggi kinolar"),
                         ("b_top", "🏆 Top kinolar"), ("b_fav", "❤️ Sevimlilar"),
                         ("b_contact", "📞 Kanal egasiga murojaat")]},
    "anime": {"name": "🌸 Anime bot", "welcome": "🌸 Anime botga xush kelibsiz!\nAnime kodini yuboring yoki nomini yozing.",
              "buttons": [("b_code", "🔢 Kod orqali"), ("b_search", "🔍 Nom boʻyicha"), ("b_list", "🌸 Animelar"),
                          ("b_new", "🆕 Yangi qismlar"), ("b_fav", "❤️ Sevimlilar"),
                          ("b_contact", "📞 Kanal egasiga murojaat")]},
    "stars": {"name": "⭐ Premium/Stars bot",
              "welcome": "⭐ Telegram Stars, Premium, sovgʻa va oʻyin donat xarid boti!\nBoʻlimni tanlang.",
              "buttons": [("b_stars", "⭐ Stars"), ("b_prem", "💎 Premium"), ("b_gift", "🎁 Sovgʻalar"),
                          ("b_game", "🎮 Oʻyin donat"), ("b_prices", "💰 Narxlar"), ("b_orders", "📦 Buyurtmalarim"),
                          ("b_pay", "💳 Toʻlov usullari"), ("b_contact", "☎️ Aloqa")]},
    "shop": {"name": "🛍 Doʻkon bot", "welcome": "🛍 Doʻkonimizga xush kelibsiz!\nKatalogdan tanlang.",
             "buttons": [("b_shop", "🛍 Katalog"), ("b_orders", "📦 Buyurtmalarim"), ("b_pay", "💳 Toʻlov usullari"),
                         ("b_help", "❓ Yordam"), ("b_contact", "☎️ Aloqa")]},
    "test": {"name": "📝 Mock test bot", "welcome": "📝 Mock test botiga xush kelibsiz!\nBilimingizni sinab koʻring.",
             "buttons": [("b_start", "📝 Test topshirish"), ("b_top", "🏆 Reyting"), ("b_my", "📊 Natijalarim"),
                         ("b_help", "❓ Yordam"), ("b_contact", "☎️ Aloqa")]},
    "video": {"name": "🎞 Video yaratuvchi bot",
              "welcome": "🎞 Video yaratuvchi botga xush kelibsiz!\nRasm yoki matndan qisqa video yarating.",
              "buttons": [("b_make", "🖼 Rasmdan video"), ("b_text", "📝 Matndan video"),
                          ("b_buy", "💳 Hisob / Paketlar"), ("b_help", "❓ Yordam"), ("b_contact", "☎️ Aloqa")]},
}
BASE_LABELS = {"welcome": "👋 Salomlashuv matni", "contact": "☎️ Aloqa (@username)", "help": "❓ Yordam matni",
               "done": "✅ Buyurtma bajarildi matni"}
LEGACY_BTN = {"smm": ["b_serv", "b_orders", "b_contact"], "stars": ["b_stars", "b_prem", "b_contact"],
              "kino": ["b_code", "b_new", "b_contact"], "anime": ["b_list", "b_search", "b_contact"]}


def design_labels(tpl):
    d = dict(BASE_LABELS)
    for k, lbl in TEMPLATES[tpl]["buttons"]:
        d[k] = f"🔘 Tugma: {lbl}"
    return d


def default_design(tpl):
    T = TEMPLATES[tpl]
    return {**COMMON, "welcome": T["welcome"], **{k: v for k, v in T["buttons"]}}


def get_design(token):
    r = one("select design, template from bots where token=?", (token,))
    if not r:
        return None
    try:
        saved = json.loads(r["design"] or "{}")
    except Exception:
        saved = {}
    tpl = r["template"]
    for i, k in enumerate(LEGACY_BTN.get(tpl, [])):  # eski btn1..btn3 ni yangi kalitlarga oʻtkazish
        if f"btn{i + 1}" in saved and k not in saved:
            saved[k] = saved[f"btn{i + 1}"]
    return {**default_design(tpl), **saved}


def save_design(token, d):
    sql("update bots set design=? where token=?", (json.dumps(d, ensure_ascii=False), token))


def _ins(token, kind, name, price=0, cat=0, extra="", photo=""):
    return sql("insert into items(token,kind,name,price,cat,extra,photo) values(?,?,?,?,?,?,?)",
               (token, kind, name, price, cat, extra, photo)).lastrowid


def seed(token, tpl):
    """Yangi bot uchun namunaviy maʼlumotlar (narxlarni admin oʻzgartiradi)."""
    if tpl == "smm":
        for cat, rows in {"Instagram": [("Obunachi (1000 ta)", 15000), ("Layk (1000 ta)", 8000)],
                          "Telegram": [("Aʼzo (1000 ta)", 12000), ("Koʻrishlar (1000 ta)", 3000)],
                          "TikTok": [("Obunachi (1000 ta)", 18000)]}.items():
            cid = _ins(token, "cat", cat)
            for n, p in rows:
                _ins(token, "service", n, p, cid, "100-100000")
    elif tpl == "stars":
        for n, p in [("50 Stars", 12000), ("100 Stars", 23000), ("500 Stars", 110000)]:
            _ins(token, "stars", n, p)
        for n, p in [("Premium 3 oy", 170000), ("Premium 6 oy", 230000), ("Premium 12 oy", 400000)]:
            _ins(token, "premium", n, p)
        for n, p in [("🧸 Ayiqcha (15⭐)", 4500), ("🎁 Sovgʻa (25⭐)", 7500), ("🎂 Tort (50⭐)", 14000),
                     ("🏆 Kubok (100⭐)", 27000)]:
            _ins(token, "gift", n, p)
        for g, ask, packs in [("PUBG Mobile", "PUBG ID raqamingizni yuboring", [("60 UC", 14000), ("325 UC", 70000), ("660 UC", 140000)]),
                              ("Free Fire", "Free Fire ID raqamingizni yuboring", [("100 💎", 12000), ("310 💎", 36000), ("520 💎", 60000)]),
                              ("Mobile Legends", "ID va Server raqamini yuboring (masalan: 12345678 (1234))", [("86 💎", 20000), ("172 💎", 40000)])]:
            gid = _ins(token, "game", g, 0, 0, ask)
            for n, p in packs:
                _ins(token, "pack", n, p, gid)
    elif tpl == "shop":
        _ins(token, "cat", "Mahsulotlar")
    elif tpl == "video":
        _ins(token, "vpack", "5 ta video", 10000, 0, "5")
        _ins(token, "vpack", "20 ta video", 30000, 0, "20")
    elif tpl == "test":
        cid = sql("insert into quiz_cat(token,name,minutes) values(?,?,?)", (token, "Umumiy bilim (namuna)", 10)).lastrowid
        for q, opts, a in [("Oʻzbekiston poytaxti qaysi shahar?", ["Samarqand", "Toshkent", "Buxoro", "Xiva"], 1),
                           ("2 + 2 × 2 = ?", ["8", "6", "4", "2"], 1),
                           ("Yer Quyosh atrofida necha kunda aylanadi?", ["30", "180", "365", "720"], 2)]:
            sql("insert into quiz_q(token,cat,q,opts,ans) values(?,?,?,?,?)",
                (token, cid, q, json.dumps(opts, ensure_ascii=False), a))


# ============================================================ ISHLAYOTGAN BOTLAR
RUNNING: dict[str, Bot] = {}  # token -> Bot (faqat hozir polling qilayotganlar)


# ============================================================ CTX (bitta bola bot kontekst)
class Ctx:
    def __init__(self, token):
        b = one("select * from bots where token=?", (token,))
        self.token, self.tpl, self.username = token, b["template"], b["username"]
        self.actions, self.sections, self.sec = {}, [], {}
        self.fallback = None      # async fn(m, state) — oddiy matn uchun
        self.deeplink = None      # async fn(m, arg)
        self.stats_extra = None   # fn() -> str
        self.settings = []        # [(key, label, default, "int"|"text")]

    @property
    def owner(self):
        r = one("select owner from bots where token=?", (self.token,))
        return r["owner"] if r else 0

    def admin_ids(self):
        return {self.owner} | {r["uid"] for r in many("select uid from cadmins where token=?", (self.token,))}

    def is_admin(self, uid):
        return uid in self.admin_ids()

    def D(self):
        return get_design(self.token)

    def add_section(self, key, text, fn):
        self.sections.append((key, text))
        self.sec[key] = fn

    async def notify(self, bot, text, **kw):
        for a in self.admin_ids():
            try:
                await bot.send_message(a, text, **kw)
            except Exception:
                pass

    async def notify_photo(self, bot, photo, caption, reply_markup=None):
        for a in self.admin_ids():
            try:
                await bot.send_photo(a, photo, caption=caption, reply_markup=reply_markup)
            except Exception:
                pass


async def show(c: CallbackQuery, text: str, kb=None):
    """Xabarni tahrirlaydi, iloji boʻlmasa yangisini yuboradi."""
    try:
        await c.message.edit_text(text, reply_markup=kb)
    except Exception:
        await c.message.answer(text, reply_markup=kb)


# ============================================================ LIMITLAR / KREDIT
def quota(token, uid, free_default="2"):
    free = int(cget(token, "free_daily", free_default) or 0)
    r = one("select n from usage where token=? and uid=? and day=?", (token, uid, today()))
    used = r["n"] if r else 0
    cr = one("select credits from cusers where token=? and uid=?", (token, uid))
    return max(free - used, 0), (cr["credits"] if cr else 0) or 0


def spend(token, uid, free_default="2") -> bool:
    f, c = quota(token, uid, free_default)
    if f > 0:
        sql("insert into usage(token,uid,day,n) values(?,?,?,1) on conflict(token,uid,day) do update set n=n+1",
            (token, uid, today()))
        return True
    if c > 0:
        sql("update cusers set credits=credits-1 where token=? and uid=?", (token, uid))
        return True
    return False


init_db()


def cid(x):
    """Kanal identifikatori: raqam boʻlsa int, aks holda @username."""
    x = str(x)
    return int(x) if x.lstrip("-").isdigit() else x
