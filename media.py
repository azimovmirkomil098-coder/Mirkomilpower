"""
media.py — Kino va Anime botlari: katalog, avtomatik kod, qismlar, sevimlilar, post va rejalashtirilgan postlar.
"""
import asyncio
import logging
import re
import time

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from core import RUNNING, Ctx, cid, dur_text, fmt, many, next_code, one, parse_dur, parse_when, show, sql

PER = 8


class AddT(StatesGroup):
    val = State()


class EpUp(StatesGroup):
    go = State()


class TEdit(StatesGroup):
    val = State()


class Sch(StatesGroup):
    when = State()
    rep = State()
    every = State()
    until_ = State()
    old = State()


def B(text, cb=None, url=None):
    return InlineKeyboardButton(text=text, callback_data=cb, url=url)


def M(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


def vid_id(m: Message):
    if m.video:
        return m.video.file_id
    if m.document and (m.document.mime_type or "").startswith("video/"):
        return m.document.file_id
    return None


def card(t) -> str:
    e = "🌸" if t["kind"] == "anime" else "🎬"
    lines = [f"{e} {t['name']}"]
    if t["genre"]:
        lines.append(f"🎭 Janr: {t['genre']}")
    if t["year"]:
        lines.append(f"📅 Yil: {t['year']}")
    if t["lang"]:
        lines.append(f"🌐 Til: {t['lang']}")
    lines.append(f"🔢 Kod: {t['code']}")
    if t["kind"] == "anime":
        n = one("select count(*) c from episodes where title_id=?", (t["id"],))["c"]
        lines.append(f"🎞 Qismlar: {n}")
    if t["descr"]:
        lines += ["", t["descr"][:600]]
    return "\n".join(lines)[:1000]


async def post_title(bot, username, chat, t) -> int:
    kb = M([[B("▶️ Tomosha qilish", url=f"https://t.me/{username}?start=t{t['id']}")]])
    if t["poster"]:
        msg = await bot.send_photo(cid(chat), t["poster"], caption=card(t), reply_markup=kb)
    else:
        msg = await bot.send_message(cid(chat), card(t), reply_markup=kb)
    return msg.message_id


# ============================================================ REJALASHTIRILGAN POSTLAR (global sikl)
async def scheduler_loop():
    while True:
        await asyncio.sleep(15)
        try:
            now = int(time.time())
            for s in many("select * from sched where active=1 and next_ts<=?", (now,)):
                try:
                    await fire(s, now)
                except Exception as e:
                    logging.error("reja #%s xatosi: %s", s["id"], e)
        except Exception as e:
            logging.error("scheduler xatosi: %s", e)


async def fire(s, now):
    b = one("select * from bots where token=?", (s["token"],))
    if not b:
        sql("delete from sched where id=?", (s["id"],))
        return
    bot = RUNNING.get(s["token"])
    if not bot or not b["active"] or b["expires"] <= now:
        return  # bot ishlamayapti — ishga tushganda yuboriladi
    t = one("select * from titles where id=?", (s["title_id"],))
    if not t:
        sql("delete from sched where id=?", (s["id"],))
        return
    chats = [s["chat"]] if s["chat"] != "all" else [r["chat"] for r in many(
        "select chat from chans where token=? and kind='post'", (s["token"],))]
    last = 0
    for ch in chats:
        try:
            if s["del_old"] and s["last_msg"]:
                try:
                    await bot.delete_message(cid(ch), s["last_msg"])
                except Exception:
                    pass
            last = await post_title(bot, b["username"], ch, t)
        except Exception as e:
            logging.error("rejalangan post yuborilmadi (%s): %s", ch, e)
    nxt, active = s["next_ts"], 1
    if s["every"] > 0:
        nxt += s["every"]
        while nxt <= now:
            nxt += s["every"]
        if s["until_ts"] and nxt > s["until_ts"]:
            active = 0
    else:
        active = 0
    sql("update sched set next_ts=?, active=?, last_msg=?, sent=sent+1 where id=?", (nxt, active, last, s["id"]))


# ============================================================ ASOSIY RODYUSER
def register(dp, C: Ctx, A):
    token, tpl = C.token, C.tpl
    kind = "anime" if tpl == "anime" else "movie"
    E = "🌸" if kind == "anime" else "🎬"
    NAME = "Anime" if kind == "anime" else "Kino"

    # ---------------- foydalanuvchi tomoni ----------------
    def ep_kb(t, page, uid):
        eps = many("select id, num from episodes where title_id=? order by num", (t["id"],))
        per = 30
        chunk = eps[page * per:(page + 1) * per]
        rows, row = [], []
        for e in chunk:
            row.append(B(str(e["num"]), f"ue:{e['id']}"))
            if len(row) == 5:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        nav = []
        if page > 0:
            nav.append(B("⬅️", f"up:{t['id']}:{page - 1}"))
        if (page + 1) * per < len(eps):
            nav.append(B("➡️", f"up:{t['id']}:{page + 1}"))
        if nav:
            rows.append(nav)
        rows.append([fav_btn(t, uid)])
        return M(rows)

    def fav_btn(t, uid):
        f = one("select 1 from favs where token=? and uid=? and title_id=?", (token, uid, t["id"]))
        return B("💔 Sevimlilardan olib tashlash" if f else "❤️ Sevimlilarga qoʻshish", f"fv:{t['id']}")

    async def open_title(m: Message, t, uid):
        sql("update titles set views=views+1 where id=?", (t["id"],))
        if kind == "anime":
            kb = ep_kb(t, 0, uid)
            if t["poster"]:
                return await m.answer_photo(t["poster"], caption=card(t), reply_markup=kb)
            return await m.answer(card(t), reply_markup=kb)
        kb = M([[fav_btn(t, uid)]])
        if t["file_id"]:
            await m.answer_video(t["file_id"], caption=card(t), reply_markup=kb)
        elif t["poster"]:
            await m.answer_photo(t["poster"], caption=card(t), reply_markup=kb)
        else:
            await m.answer(card(t), reply_markup=kb)

    async def send_list(target, mode, page, uid):
        base = "select t.* from titles t"
        w, a = " where t.token=? and t.kind=?", [token, kind]
        if mode == "f":
            base += " join favs f on f.title_id=t.id and f.uid=? and f.token=t.token"
            a = [uid] + a
        order = {"a": " order by t.name", "n": " order by t.ts desc, t.id desc", "t": " order by t.views desc",
                 "f": " order by t.id desc"}[mode]
        total = len(many(base + w, a))
        rs = many(base + w + order + " limit ? offset ?", a + [PER, page * PER])
        title = {"a": f"{E} Barchasi", "n": "🆕 Soʻnggi qoʻshilganlar", "t": "🏆 Eng koʻp koʻrilganlar",
                 "f": "❤️ Sevimlilar"}[mode]
        if not rs:
            txt = "Hozircha boʻsh." if mode != "f" else "Sevimlilar roʻyxati boʻsh. Biror koʻrganingizda ❤️ bosing."
            return await (target.message.answer(txt) if isinstance(target, CallbackQuery) else target.answer(txt))
        rows = [[B(f"{r['code']} · {r['name']}", f"ut:{r['id']}")] for r in rs]
        nav = []
        if page > 0:
            nav.append(B("⬅️", f"lst:{mode}:{page - 1}"))
        if (page + 1) * PER < total:
            nav.append(B("➡️", f"lst:{mode}:{page + 1}"))
        if nav:
            rows.append(nav)
        txt = f"{title} ({page * PER + 1}–{min((page + 1) * PER, total)} / {total})"
        if isinstance(target, CallbackQuery):
            await show(target, txt, M(rows))
        else:
            await target.answer(txt, reply_markup=M(rows))

    @dp.callback_query(F.data.startswith("lst:"))
    async def lst(c: CallbackQuery):
        _, mode, page = c.data.split(":")
        await send_list(c, mode, int(page), c.from_user.id)
        await c.answer()

    @dp.callback_query(F.data.startswith("ut:"))
    async def ut(c: CallbackQuery):
        t = one("select * from titles where id=? and token=?", (int(c.data[3:]), token))
        if not t:
            return await c.answer("Topilmadi", show_alert=True)
        await open_title(c.message, t, c.from_user.id)
        await c.answer()

    @dp.callback_query(F.data.startswith("up:"))
    async def up(c: CallbackQuery):
        _, tid, page = c.data.split(":")
        t = one("select * from titles where id=? and token=?", (int(tid), token))
        if t:
            try:
                await c.message.edit_reply_markup(reply_markup=ep_kb(t, int(page), c.from_user.id))
            except Exception:
                pass
        await c.answer()

    @dp.callback_query(F.data.startswith("ue:"))
    async def ue(c: CallbackQuery):
        e = one("select * from episodes where id=? and token=?", (int(c.data[3:]), token))
        if not e:
            return await c.answer("Topilmadi", show_alert=True)
        t = one("select * from titles where id=?", (e["title_id"],))
        prev = one("select id, num from episodes where title_id=? and num<? order by num desc limit 1", (t["id"], e["num"]))
        nxt = one("select id, num from episodes where title_id=? and num>? order by num limit 1", (t["id"], e["num"]))
        nav = []
        if prev:
            nav.append(B(f"⏮ {prev['num']}-qism", f"ue:{prev['id']}"))
        if nxt:
            nav.append(B(f"{nxt['num']}-qism ⏭", f"ue:{nxt['id']}"))
        rows = ([nav] if nav else []) + [[B("📃 Barcha qismlar", f"ut:{t['id']}")]]
        await c.message.answer_video(e["file_id"], caption=f"🌸 {t['name']} — {e['num']}-qism", reply_markup=M(rows))
        await c.answer()

    @dp.callback_query(F.data.startswith("fv:"))
    async def fv(c: CallbackQuery):
        tid = int(c.data[3:])
        t = one("select * from titles where id=? and token=?", (tid, token))
        if not t:
            return await c.answer()
        if one("select 1 from favs where token=? and uid=? and title_id=?", (token, c.from_user.id, tid)):
            sql("delete from favs where token=? and uid=? and title_id=?", (token, c.from_user.id, tid))
            await c.answer("💔 Sevimlilardan olib tashlandi")
        else:
            sql("insert or ignore into favs values(?,?,?)", (token, c.from_user.id, tid))
            await c.answer("❤️ Sevimlilarga qoʻshildi")
        try:
            if kind == "anime":
                await c.message.edit_reply_markup(reply_markup=ep_kb(t, 0, c.from_user.id))
            else:
                await c.message.edit_reply_markup(reply_markup=M([[fav_btn(t, c.from_user.id)]]))
        except Exception:
            pass

    async def a_code(m, s):
        await m.answer(f"🔢 {NAME} kodini yuboring (raqam):")

    async def a_search(m, s):
        await m.answer(f"🔍 {NAME} nomini yozing:")

    async def a_list(m, s):
        await send_list(m, "a", 0, m.from_user.id)

    async def a_new(m, s):
        await send_list(m, "n", 0, m.from_user.id)

    async def a_top(m, s):
        await send_list(m, "t", 0, m.from_user.id)

    async def a_fav(m, s):
        await send_list(m, "f", 0, m.from_user.id)

    C.actions.update({"b_code": a_code, "b_search": a_search, "b_list": a_list, "b_new": a_new,
                      "b_top": a_top, "b_fav": a_fav})

    async def fallback(m: Message, state):
        t = m.text.strip()
        if t.isdigit():
            r = one("select * from titles where token=? and kind=? and code=?", (token, kind, int(t)))
            if r:
                return await open_title(m, r, m.from_user.id)
            return await m.answer("😕 Bu kod boʻyicha hech narsa topilmadi.")
        rs = many("select * from titles where token=? and kind=? and name like ? order by views desc limit 20",
                  (token, kind, f"%{t}%"))
        if not rs:
            return await m.answer("😕 Topilmadi. Boshqa nom yoki kod bilan urinib koʻring.")
        if len(rs) == 1:
            return await open_title(m, rs[0], m.from_user.id)
        await m.answer("🔎 Topilganlar:", reply_markup=M([[B(f"{r['code']} · {r['name']}", f"ut:{r['id']}")] for r in rs]))

    C.fallback = fallback

    async def deeplink(m: Message, arg: str):
        r = None
        if re.fullmatch(r"t\d+", arg):
            r = one("select * from titles where id=? and token=?", (int(arg[1:]), token))
        elif re.fullmatch(r"c\d+", arg):
            r = one("select * from titles where code=? and token=?", (int(arg[1:]), token))
        if r:
            await open_title(m, r, m.from_user.id)

    C.deeplink = deeplink

    def stats():
        n = one("select count(*) c, coalesce(sum(views),0) v from titles where token=? and kind=?", (token, kind))
        t = f"{E} {NAME}lar: {n['c']}\n👁 Jami koʻrishlar: {n['v']}"
        if kind == "anime":
            t += f"\n🎞 Qismlar: {one('select count(*) c from episodes where token=?', (token,))['c']}"
        top = many("select name, views from titles where token=? and kind=? order by views desc limit 3", (token, kind))
        if top:
            t += "\n\n🏆 Top:\n" + "\n".join(f"{i}. {r['name']} — {r['views']}" for i, r in enumerate(top, 1))
        sc = one("select count(*) c from sched where token=? and active=1", (token,))["c"]
        return t + f"\n\n🗓 Faol rejalashtirilgan postlar: {sc}"

    C.stats_extra = stats

    # ---------------- ADMIN: qoʻshish ----------------
    STEPS = ["name", "genre", "year", "lang", "descr", "poster"] + (["video"] if kind == "movie" else [])
    PROMPT = {"name": f"📝 {NAME} nomini yuboring:", "genre": "🎭 Janrini yuboring (masalan: Jangari, Drama):",
              "year": "📅 Chiqqan yilini yuboring (masalan: 2024):",
              "lang": "🌐 Qaysi tilda? Quyidan tanlang yoki oʻzingiz yozing:",
              "descr": "📖 Qisqacha tavsif yuboring ('-' — oʻtkazib yuborish):",
              "poster": "🖼 Poster (rasm) yuboring ('-' — oʻtkazib yuborish):",
              "video": "🎞 Kino videosini yuboring:"}
    LANGS = {"uz": "Oʻzbek tilida", "ru": "Rus tilida", "en": "Original (subtitr bilan)"}

    async def ask(msg: Message, step):
        kb = None
        if step == "lang":
            kb = M([[B("🇺🇿 Oʻzbek tilida", "tl:uz")], [B("🇷🇺 Rus tilida", "tl:ru")],
                    [B("🇬🇧 Original (subtitr)", "tl:en")]])
        await msg.answer(PROMPT[step], reply_markup=kb)

    async def sec_add(c: CallbackQuery, state: FSMContext):
        await state.set_state(AddT.val)
        await state.update_data(steps=list(STEPS), vals={})
        await c.message.answer(f"➕ Yangi {NAME.lower()} qoʻshish (kod avtomatik beriladi).\nBekor qilish: /start")
        await ask(c.message, STEPS[0])

    async def t_step(msg: Message, state: FSMContext, text=None, photo=None, video=None):
        s = await state.get_data()
        steps, vals, cur = s["steps"], s["vals"], s["steps"][0]
        if cur == "poster":
            if photo:
                vals["poster"] = photo
            elif text == "-":
                vals["poster"] = ""
            else:
                return await msg.answer("Rasm yuboring yoki '-' deb yozing.")
        elif cur == "video":
            if not video:
                return await msg.answer("Video yuboring (video yoki fayl koʻrinishida).")
            vals["file_id"] = video
        else:
            if not text:
                return await msg.answer("Matn yuboring.")
            if cur == "year" and not re.fullmatch(r"\d{4}", text):
                return await msg.answer("Yilni 4 xonali raqam bilan yozing (masalan: 2023).")
            vals[cur] = "" if (cur == "descr" and text == "-") else text[:700]
        steps = steps[1:]
        await state.update_data(steps=steps, vals=vals)
        if steps:
            return await ask(msg, steps[0])
        code = next_code(token)
        tid = sql("insert into titles(token,kind,code,name,genre,year,lang,descr,poster,file_id,ts) "
                  "values(?,?,?,?,?,?,?,?,?,?,?)",
                  (token, kind, code, vals["name"], vals.get("genre", ""), vals.get("year", ""), vals.get("lang", ""),
                   vals.get("descr", ""), vals.get("poster", ""), vals.get("file_id", ""), int(time.time()))).lastrowid
        if kind == "anime":
            await state.set_state(EpUp.go)
            await state.update_data(tid=tid)
            return await msg.answer(f"✅ Anime qoʻshildi!\n🔢 Kod: {code}\n\n🎞 Endi qismlarni ketma-ket yuboring (1-qismdan boshlab). "
                                    "Qism raqamini izohga yozsangiz ham boʻladi.\nTugatgach ✅ tugmasini bosing.",
                                    reply_markup=M([[B("✅ Tugatish", "epdone")]]))
        await state.clear()
        await after_add(msg, tid, code)

    async def after_add(msg: Message, tid, code):
        await msg.answer(f"✅ Kino qoʻshildi!\n🔢 Avtomatik kod: {code}",
                         reply_markup=M([[B("📤 Kanalga joylash", f"pn:{tid}")], [B("🗓 Rejalashtirish", f"sn:{tid}")],
                                         [B("➕ Yana qoʻshish", "ad:add")], [B("⬅️ Panel", "ad:home")]]))

    @dp.message(AddT.val, A)
    async def add_msg(m: Message, state: FSMContext):
        await t_step(m, state, text=(m.text or "").strip() or None,
                     photo=m.photo[-1].file_id if m.photo else None, video=vid_id(m))

    @dp.callback_query(F.data.startswith("tl:"), AddT.val, A)
    async def add_lang(c: CallbackQuery, state: FSMContext):
        s = await state.get_data()
        if s["steps"][0] != "lang":
            return await c.answer()
        await c.answer()
        await t_step(c.message, state, text=LANGS[c.data[3:]])

    @dp.message(EpUp.go, A)
    async def ep_add(m: Message, state: FSMContext):
        tid = (await state.get_data())["tid"]
        v = vid_id(m)
        if not v:
            return await m.answer("Video yuboring yoki ✅ Tugatish tugmasini bosing.",
                                  reply_markup=M([[B("✅ Tugatish", "epdone")]]))
        cap = (m.caption or "").strip()
        if cap.isdigit():
            num = int(cap)
        else:
            num = one("select coalesce(max(num),0)+1 n from episodes where title_id=?", (tid,))["n"]
        ex = one("select id from episodes where title_id=? and num=?", (tid, num))
        if ex:
            sql("update episodes set file_id=? where id=?", (v, ex["id"]))
        else:
            sql("insert into episodes(token,title_id,num,file_id) values(?,?,?,?)", (token, tid, num, v))
        await m.answer(f"✅ {num}-qism saqlandi.", reply_markup=M([[B("✅ Tugatish", "epdone")]]))

    @dp.callback_query(F.data == "epdone", EpUp.go, A)
    async def ep_done(c: CallbackQuery, state: FSMContext):
        tid = (await state.get_data())["tid"]
        await state.clear()
        t = one("select * from titles where id=?", (tid,))
        n = one("select count(*) c from episodes where title_id=?", (tid,))["c"]
        await c.message.answer(f"✅ Tayyor! {t['name']} — {n} ta qism.\n🔢 Kod: {t['code']}",
                               reply_markup=M([[B("📤 Kanalga joylash", f"pn:{tid}")], [B("🗓 Rejalashtirish", f"sn:{tid}")],
                                               [B("⬅️ Panel", "ad:home")]]))
        await c.answer()

    # ---------------- ADMIN: roʻyxat va boshqarish ----------------
    async def admin_list(c: CallbackQuery, mode, page):
        total = one("select count(*) c from titles where token=? and kind=?", (token, kind))["c"]
        rs = many("select * from titles where token=? and kind=? order by id desc limit ? offset ?",
                  (token, kind, PER, page * PER))
        if not rs:
            return await show(c, f"Hozircha {NAME.lower()} yoʻq. «➕ Qoʻshish» orqali qoʻshing.", M([[B("⬅️ Panel", "ad:home")]]))
        cb = {"m": "tm", "p": "pn", "s": "sn"}[mode]
        rows = [[B(f"{r['code']} · {r['name']}", f"{cb}:{r['id']}")] for r in rs]
        nav = []
        if page > 0:
            nav.append(B("⬅️", f"al:{mode}:{page - 1}"))
        if (page + 1) * PER < total:
            nav.append(B("➡️", f"al:{mode}:{page + 1}"))
        if nav:
            rows.append(nav)
        rows.append([B("⬅️ Panel", "ad:home")])
        head = {"m": "📂 Boshqarish", "p": "📤 Qaysi birini joylaymiz?", "s": "🗓 Qaysi birini rejalashtiramiz?"}[mode]
        await show(c, f"{head} ({total} ta):", M(rows))

    @dp.callback_query(F.data.startswith("al:"), A)
    async def al(c: CallbackQuery, state: FSMContext):
        await state.clear()
        _, mode, page = c.data.split(":")
        await admin_list(c, mode, int(page))
        await c.answer()

    async def sec_manage(c, state):
        await admin_list(c, "m", 0)

    async def sec_post(c, state):
        await admin_list(c, "p", 0)

    @dp.callback_query(F.data.startswith("tm:"), A)
    async def tm(c: CallbackQuery):
        t = one("select * from titles where id=? and token=?", (int(c.data[3:]), token))
        if not t:
            return await c.answer("Topilmadi", show_alert=True)
        rows = []
        if kind == "anime":
            rows.append([B("➕ Qism qoʻshish", f"ea:{t['id']}"), B("🗑 Qism oʻchirish", f"ex:{t['id']}")])
        rows += [[B("✏️ Tahrirlash", f"te:{t['id']}")],
                 [B("📤 Kanalga joylash", f"pn:{t['id']}"), B("🗓 Rejalashtirish", f"sn:{t['id']}")],
                 [B("🗑 Butunlay oʻchirish", f"td:{t['id']}")], [B("⬅️ Roʻyxat", "al:m:0")]]
        await show(c, card(t) + f"\n👁 Koʻrishlar: {t['views']}", M(rows))
        await c.answer()

    @dp.callback_query(F.data.startswith("ea:"), A)
    async def ea(c: CallbackQuery, state: FSMContext):
        tid = int(c.data[3:])
        await state.set_state(EpUp.go)
        await state.update_data(tid=tid)
        n = one("select coalesce(max(num),0) n from episodes where title_id=?", (tid,))["n"]
        await c.message.answer(f"🎞 Hozir {n} ta qism bor. Keyingi qismlarni yuboring ({n + 1}-qismdan boshlab).",
                               reply_markup=M([[B("✅ Tugatish", "epdone")]]))
        await c.answer()

    @dp.callback_query(F.data.startswith("ex:"), A)
    async def ex(c: CallbackQuery):
        tid = int(c.data[3:])
        eps = many("select id, num from episodes where title_id=? order by num", (tid,))
        rows, row = [], []
        for e in eps:
            row.append(B(f"🗑 {e['num']}", f"ey:{e['id']}"))
            if len(row) == 4:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([B("⬅️ Orqaga", f"tm:{tid}")])
        await show(c, "Qaysi qismni oʻchiramiz?" if eps else "Qismlar yoʻq.", M(rows))
        await c.answer()

    @dp.callback_query(F.data.startswith("ey:"), A)
    async def ey(c: CallbackQuery):
        e = one("select * from episodes where id=? and token=?", (int(c.data[3:]), token))
        if e:
            sql("delete from episodes where id=?", (e["id"],))
            await c.answer(f"🗑 {e['num']}-qism oʻchirildi")
            await c.message.answer("Oʻchirildi.", reply_markup=M([[B("⬅️ Orqaga", f"ex:{e['title_id']}")]]))
        else:
            await c.answer()

    @dp.callback_query(F.data.startswith("td:"), A)
    async def td(c: CallbackQuery):
        tid = int(c.data[3:])
        await show(c, "⚠️ Rostdan oʻchirasizmi? (barcha qismlar ham oʻchadi)",
                   M([[B("✅ Ha, oʻchirish", f"td2:{tid}"), B("❌ Yoʻq", f"tm:{tid}")]]))
        await c.answer()

    @dp.callback_query(F.data.startswith("td2:"), A)
    async def td2(c: CallbackQuery):
        tid = int(c.data[4:])
        sql("delete from episodes where title_id=? and token=?", (tid, token))
        sql("delete from favs where title_id=? and token=?", (tid, token))
        sql("delete from sched where title_id=? and token=?", (tid, token))
        sql("delete from titles where id=? and token=?", (tid, token))
        await show(c, "🗑 Oʻchirildi.", M([[B("⬅️ Roʻyxat", "al:m:0")]]))
        await c.answer()

    FIELDS = {"name": "Nomi", "genre": "Janri", "year": "Yili", "lang": "Tili", "descr": "Tavsifi", "poster": "Posteri"}

    @dp.callback_query(F.data.startswith("te:"), A)
    async def te(c: CallbackQuery):
        tid = int(c.data[3:])
        rows = [[B(v, f"tf:{tid}:{k}")] for k, v in FIELDS.items()] + [[B("⬅️ Orqaga", f"tm:{tid}")]]
        await show(c, "Nimani oʻzgartiramiz?", M(rows))
        await c.answer()

    @dp.callback_query(F.data.startswith("tf:"), A)
    async def tf(c: CallbackQuery, state: FSMContext):
        _, tid, f = c.data.split(":")
        await state.set_state(TEdit.val)
        await state.update_data(tid=int(tid), f=f)
        await c.message.answer("🖼 Yangi posterni yuboring:" if f == "poster" else f"Yangi {FIELDS[f].lower()}ni yuboring:")
        await c.answer()

    @dp.message(TEdit.val, A)
    async def tf_save(m: Message, state: FSMContext):
        s = await state.get_data()
        f = s["f"]
        if f == "poster":
            if not m.photo:
                return await m.answer("Rasm yuboring.")
            val = m.photo[-1].file_id
        else:
            val = (m.text or "").strip()
            if not val:
                return await m.answer("Matn yuboring.")
            if f == "year" and not re.fullmatch(r"\d{4}", val):
                return await m.answer("4 xonali yil yozing.")
        sql(f"update titles set {f}=? where id=? and token=?", (val, s["tid"], token))
        await state.clear()
        await m.answer("✅ Saqlandi.", reply_markup=M([[B("⬅️ Orqaga", f"tm:{s['tid']}")]]))

    # ---------------- ADMIN: kanalga joylash ----------------
    def post_chans():
        return many("select * from chans where token=? and kind='post'", (token,))

    @dp.callback_query(F.data.startswith("pn:"), A)
    async def pn(c: CallbackQuery, state: FSMContext):
        await state.clear()
        tid = int(c.data[3:])
        chs = post_chans()
        if not chs:
            await c.message.answer("📮 Avval «📮 Post kanallar» boʻlimida kanal qoʻshing (bot kanalda admin boʻlishi kerak).",
                                   reply_markup=M([[B("⬅️ Panel", "ad:home")]]))
            return await c.answer()
        rows = [[B(f"📢 {ch['title'] or ch['chat']}", f"pq:{tid}:{ch['id']}")] for ch in chs]
        if len(chs) > 1:
            rows.append([B("🌍 Hammasiga", f"pq:{tid}:0")])
        rows.append([B("⬅️ Orqaga", f"tm:{tid}")])
        await show(c, "Qaysi kanalga joylaymiz?", M(rows))
        await c.answer()

    @dp.callback_query(F.data.startswith("pq:"), A)
    async def pq(c: CallbackQuery):
        _, tid, chid = c.data.split(":")
        t = one("select * from titles where id=? and token=?", (int(tid), token))
        if not t:
            return await c.answer("Topilmadi", show_alert=True)
        chs = post_chans() if chid == "0" else many("select * from chans where id=? and token=?", (int(chid), token))
        ok = 0
        err = ""
        for ch in chs:
            try:
                await post_title(c.bot, C.username, ch["chat"], t)
                ok += 1
            except Exception as e:
                err = str(e)
        await c.message.answer(f"✅ {ok} ta kanalga joylandi." + (f"\n⚠️ Xato: {err}" if err else ""),
                               reply_markup=M([[B("⬅️ Panel", "ad:home")]]))
        await c.answer()

    # ---------------- ADMIN: rejalashtirilgan post ----------------
    async def sec_sched(c: CallbackQuery, state):
        n = one("select count(*) c from sched where token=? and active=1", (token,))["c"]
        await show(c, f"🗓 Rejalashtirilgan postlar\n\nFaol: {n} ta\n\nPostni belgilangan vaqtda, hohlasangiz takrorlab, "
                      "kanalga avtomatik joylaydi.",
                   M([[B("➕ Yangi reja", "al:s:0")], [B("📋 Rejalar roʻyxati", "ad:sl")], [B("⬅️ Panel", "ad:home")]]))

    async def sec_sched_list(c: CallbackQuery, state):
        rs = many("select s.*, t.name from sched s join titles t on t.id=s.title_id where s.token=? order by s.id desc limit 20",
                  (token,))
        rows = [[B(f"{'▶️' if r['active'] else '⏹'} {r['name'][:18]} → {(r['chat_title'] or '')[:12]} • {fmt(r['next_ts'])}",
                   f"sv:{r['id']}")] for r in rs]
        rows.append([B("⬅️ Orqaga", "ad:sch")])
        await show(c, "📋 Rejalar:" if rs else "Rejalar yoʻq.", M(rows))

    async def render_sv(c: CallbackQuery, sid: int):
        r = one("select s.*, t.name from sched s join titles t on t.id=s.title_id where s.id=? and s.token=?",
                (sid, token))
        if not r:
            return False
        txt = (f"🗓 Reja #{r['id']}\n{E} {r['name']}\n📢 Kanal: {r['chat_title'] or 'hammasi'}\n"
               f"⏰ Keyingi: {fmt(r['next_ts'])}\n🔁 Takror: {('har ' + dur_text(r['every'])) if r['every'] else 'yoʻq'}\n"
               f"⌛ Tugash: {fmt(r['until_ts']) if r['until_ts'] else 'cheksiz'}\n"
               f"🧹 Eskisini oʻchirish: {'ha' if r['del_old'] else 'yoʻq'}\n📨 Yuborilgan: {r['sent']} marta\n"
               f"Holat: {'faol' if r['active'] else 'toʻxtagan'}")
        await show(c, txt, M([[B("⏯ Toʻxtat/yoq", f"sp:{r['id']}"), B("🚀 Hozir", f"sk:{r['id']}")],
                              [B("🗑 Oʻchirish", f"sx:{r['id']}")], [B("⬅️ Orqaga", "ad:sl")]]))
        return True

    @dp.callback_query(F.data.startswith("sv:"), A)
    async def sv(c: CallbackQuery):
        if not await render_sv(c, int(c.data[3:])):
            return await c.answer("Topilmadi", show_alert=True)
        await c.answer()

    @dp.callback_query(F.data.startswith("sp:"), A)
    async def sp(c: CallbackQuery):
        r = one("select * from sched where id=? and token=?", (int(c.data[3:]), token))
        if r:
            nxt = r["next_ts"]
            if not r["active"] and r["every"]:
                nxt = max(nxt, int(time.time()) + 60)
            sql("update sched set active=?, next_ts=? where id=?", (0 if r["active"] else 1, nxt, r["id"]))
            await render_sv(c, r["id"])
        await c.answer("Oʻzgartirildi")

    @dp.callback_query(F.data.startswith("sk:"), A)
    async def sk(c: CallbackQuery):
        sql("update sched set next_ts=?, active=1 where id=? and token=?", (int(time.time()), int(c.data[3:]), token))
        await c.answer("🚀 15 soniya ichida joylanadi", show_alert=True)

    @dp.callback_query(F.data.startswith("sx:"), A)
    async def sx(c: CallbackQuery):
        sql("delete from sched where id=? and token=?", (int(c.data[3:]), token))
        await c.answer("🗑 Oʻchirildi")
        await sec_sched_list(c, None)

    @dp.callback_query(F.data.startswith("sn:"), A)
    async def sn(c: CallbackQuery, state: FSMContext):
        await state.clear()
        tid = int(c.data[3:])
        chs = post_chans()
        if not chs:
            await c.message.answer("📮 Avval «📮 Post kanallar» boʻlimida kanal qoʻshing.",
                                   reply_markup=M([[B("⬅️ Panel", "ad:home")]]))
            return await c.answer()
        rows = [[B(f"📢 {ch['title'] or ch['chat']}", f"sc:{tid}:{ch['id']}")] for ch in chs]
        if len(chs) > 1:
            rows.append([B("🌍 Hammasiga", f"sc:{tid}:0")])
        await show(c, "Qaysi kanalga rejalashtiramiz?", M(rows))
        await c.answer()

    @dp.callback_query(F.data.startswith("sc:"), A)
    async def sc(c: CallbackQuery, state: FSMContext):
        _, tid, chid = c.data.split(":")
        if chid == "0":
            chat, ctitle = "all", "hammasi"
        else:
            ch = one("select * from chans where id=? and token=?", (int(chid), token))
            if not ch:
                return await c.answer("Topilmadi", show_alert=True)
            chat, ctitle = ch["chat"], ch["title"] or ch["chat"]
        await state.set_state(Sch.when)
        await state.update_data(tid=int(tid), chat=chat, ctitle=ctitle)
        await c.message.answer("⏰ Post qachon joylansin?\n\n• hozir\n• +30m  (30 daqiqadan keyin), +2h, +1d\n"
                               "• 18:30  (bugun, oʻtib ketgan boʻlsa ertaga)\n• 25.12 18:30  yoki  25.12.2026 18:30\n\n"
                               "(Vaqt — Toshkent vaqti. Bekor qilish: /start)")
        await c.answer()

    @dp.message(Sch.when, A, F.text)
    async def sch_when(m: Message, state: FSMContext):
        ts = parse_when(m.text)
        if not ts:
            return await m.answer("❌ Vaqt tushunarsiz. Masalan: +30m, 18:30, 25.12 18:30")
        await state.update_data(when=ts)
        await state.set_state(Sch.rep)
        await m.answer(f"✅ Birinchi post: {fmt(ts)}\n\n🔁 Takrorlansinmi?",
                       reply_markup=M([[B("Takrorlanmasin", "sr:0")], [B("Har 1 soat", "sr:3600"), B("Har 6 soat", "sr:21600")],
                                       [B("Har 12 soat", "sr:43200"), B("Har 24 soat", "sr:86400")],
                                       [B("✍️ Oʻzim kiritaman", "sr:x")]]))

    async def ask_until(msg: Message, state: FSMContext):
        await state.set_state(Sch.rep)  # callbacklar uchun
        await msg.answer("⌛ Qancha vaqt davomida takrorlansin?",
                         reply_markup=M([[B("Cheksiz", "su:0")], [B("1 kun", "su:86400"), B("3 kun", "su:259200")],
                                         [B("7 kun", "su:604800"), B("30 kun", "su:2592000")],
                                         [B("✍️ Oʻzim kiritaman", "su:x")]]))

    @dp.callback_query(F.data.startswith("sr:"), Sch.rep, A)
    async def sr(c: CallbackQuery, state: FSMContext):
        v = c.data[3:]
        await c.answer()
        if v == "x":
            await state.set_state(Sch.every)
            return await c.message.answer("Takrorlash oraligʻini yozing: 30m, 2h, 1d, 1h30m")
        await state.update_data(every=int(v))
        if int(v) == 0:
            return await finish_sched(c.message, state, 0, 0)
        await ask_until(c.message, state)

    @dp.message(Sch.every, A, F.text)
    async def sch_every(m: Message, state: FSMContext):
        d = parse_dur(m.text)
        if not d or d < 60:
            return await m.answer("❌ Masalan: 30m, 2h, 1d (kamida 1 daqiqa).")
        await state.update_data(every=d)
        await ask_until(m, state)

    @dp.callback_query(F.data.startswith("su:"), Sch.rep, A)
    async def su(c: CallbackQuery, state: FSMContext):
        v = c.data[3:]
        await c.answer()
        if v == "x":
            await state.set_state(Sch.until_)
            return await c.message.answer("Qancha vaqt davomida? Masalan: 12h, 3d, 1d12h")
        await ask_old(c.message, state, int(v))

    @dp.message(Sch.until_, A, F.text)
    async def sch_until(m: Message, state: FSMContext):
        d = parse_dur(m.text)
        if not d:
            return await m.answer("❌ Masalan: 12h, 3d")
        await ask_old(m, state, d)

    async def ask_old(msg: Message, state: FSMContext, until_dur: int):
        await state.update_data(until_dur=until_dur)
        s = await state.get_data()
        if s["chat"] == "all":
            return await finish_sched(msg, state, until_dur, 0)
        await state.set_state(Sch.old)
        await msg.answer("🧹 Har yangi postda eskisi kanaldan oʻchirilsinmi?",
                         reply_markup=M([[B("Ha, oʻchirilsin", "sd:1"), B("Yoʻq, qolsin", "sd:0")]]))

    @dp.callback_query(F.data.startswith("sd:"), Sch.old, A)
    async def sd(c: CallbackQuery, state: FSMContext):
        await c.answer()
        s = await state.get_data()
        await finish_sched(c.message, state, s["until_dur"], int(c.data[3:]))

    async def finish_sched(msg: Message, state: FSMContext, until_dur: int, del_old: int):
        s = await state.get_data()
        until_ts = s["when"] + until_dur if until_dur else 0
        sql("insert into sched(token,title_id,chat,chat_title,next_ts,every,until_ts,del_old) values(?,?,?,?,?,?,?,?)",
            (token, s["tid"], s["chat"], s["ctitle"], s["when"], s.get("every", 0), until_ts, del_old))
        await state.clear()
        t = one("select name from titles where id=?", (s["tid"],))
        every = s.get("every", 0)
        await msg.answer(f"✅ Reja saqlandi!\n\n{E} {t['name']}\n📢 {s['ctitle']}\n⏰ Boshlanishi: {fmt(s['when'])}\n"
                         f"🔁 Takror: {('har ' + dur_text(every)) if every else 'yoʻq'}\n"
                         f"⌛ Tugash: {fmt(until_ts) if until_ts else 'cheksiz' if every else '—'}",
                         reply_markup=M([[B("📋 Rejalar", "ad:sl")], [B("⬅️ Panel", "ad:home")]]))

    # ---------------- boʻlimlar ----------------
    C.add_section("add", f"➕ {NAME} qoʻshish", sec_add)
    C.add_section("ml", f"📂 {NAME}larni boshqarish", sec_manage)
    C.add_section("pp", "📤 Kanalga post joylash", sec_post)
    C.add_section("sch", "🗓 Rejalashtirilgan post", sec_sched)
    C.sec["sl"] = sec_sched_list
