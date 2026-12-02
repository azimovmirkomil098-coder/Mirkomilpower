"""
child.py — mijoz botlari: umumiy qism (menyu, majburiy obuna, admin panel) + savdo shablonlari
(SMM, Stars/Premium/Gift/Oʻyin donat, Doʻkon, Video paketlari).
"""
import asyncio
import json
import re
import time

from aiogram import BaseMiddleware, Dispatcher, F
from aiogram.filters import CommandObject, CommandStart, Filter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import extras
import media
from core import (Ctx, TEMPLATES, cget, cjson, cset, design_labels, fmt, many, money, one, save_design,
                  show, sql)

ADMIN_BTN = "👑 Admin panel"
COMMERCE = ("smm", "stars", "shop", "video")


# ------------------------------------------------------------ holatlar
class Order(StatesGroup):
    info = State()
    qty = State()
    pay = State()
    receipt = State()


class AddItem(StatesGroup):
    val = State()


class EditItem(StatesGroup):
    val = State()


class PmAdd(StatesGroup):
    name = State()
    info = State()


class ChanAdd(StatesGroup):
    chat = State()


class Bc(StatesGroup):
    msg = State()


class DesignE(StatesGroup):
    val = State()


class CustomAdd(StatesGroup):
    text = State()
    content = State()


class UserBan(StatesGroup):
    uid = State()


class AdmAdd(StatesGroup):
    uid = State()


class SetVal(StatesGroup):
    val = State()


class UMsg(StatesGroup):
    text = State()


class ARep(StatesGroup):
    text = State()


class IsAdm(Filter):
    def __init__(self, C: Ctx):
        self.C = C

    async def __call__(self, event) -> bool:
        u = getattr(event, "from_user", None)
        return bool(u and self.C.is_admin(u.id))


# ------------------------------------------------------------ menyu
def menu_kb(C: Ctx, uid: int):
    d = C.D()
    labels = [d[k] for k, _ in TEMPLATES[C.tpl]["buttons"]]
    labels += [x["t"] for x in cjson(C.token, "custom", [])]
    rows = [[KeyboardButton(text=t) for t in labels[i:i + 2]] for i in range(0, len(labels), 2)]
    if C.is_admin(uid):
        rows.append([KeyboardButton(text=ADMIN_BTN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def valid_username(s: str) -> bool:
    return bool(re.fullmatch(r"@[A-Za-z0-9_]{4,32}", s.strip()))


# ------------------------------------------------------------ majburiy obuna
_sub_cache: dict = {}


def _cid(x):
    x = str(x)
    return int(x) if x.lstrip("-").isdigit() else x


async def missing_subs(bot, token, uid):
    key = (token, uid)
    if time.time() - _sub_cache.get(key, 0) < 60:
        return []
    out = []
    for ch in many("select * from chans where token=? and kind='force'", (token,)):
        try:
            mem = await bot.get_chat_member(_cid(ch["chat"]), uid)
            if mem.status in ("left", "kicked") or (mem.status == "restricted" and not getattr(mem, "is_member", True)):
                out.append(ch)
        except Exception:
            continue  # bot kanalda admin emas — foydalanuvchini toʻsmaymiz
    if not out:
        _sub_cache[key] = time.time()
    return out


def sub_kb(miss):
    kb = InlineKeyboardBuilder()
    for i, ch in enumerate(miss, 1):
        if ch["link"]:
            kb.button(text=f"📢 {ch['title'] or i}", url=ch["link"])
    kb.button(text="✅ Tekshirish", callback_data="chk")
    kb.adjust(1)
    return kb.as_markup()


class Guard(BaseMiddleware):
    """Foydalanuvchini roʻyxatga olish, ban va majburiy obunani tekshirish."""

    def __init__(self, C: Ctx):
        self.C = C

    async def __call__(self, handler, event, data):
        u = data.get("event_from_user")
        if u is None or u.is_bot:
            return await handler(event, data)
        C = self.C
        sql("insert or ignore into cusers(token,uid,name,ts) values(?,?,?,?)",
            (C.token, u.id, u.full_name, int(time.time())))
        if C.is_admin(u.id):
            return await handler(event, data)
        r = one("select banned from cusers where token=? and uid=?", (C.token, u.id))
        if r and r["banned"]:
            return
        if isinstance(event, CallbackQuery) and event.data == "chk":
            return await handler(event, data)
        miss = await missing_subs(data["bot"], C.token, u.id)
        if miss:
            target = event if isinstance(event, Message) else event.message
            await target.answer("📢 Botdan foydalanish uchun quyidagi kanallarga obuna boʻling, "
                                "soʻng «✅ Tekshirish»ni bosing:", reply_markup=sub_kb(miss))
            if isinstance(event, CallbackQuery):
                await event.answer()
            return
        return await handler(event, data)


# ============================================================ BOLA BOT QURISH
def build_child(token: str) -> Dispatcher:
    C = Ctx(token)
    dp = Dispatcher()
    g = Guard(C)
    dp.message.outer_middleware(g)
    dp.callback_query.outer_middleware(g)
    A = IsAdm(C)

    reg_start(dp, C)
    if C.tpl in COMMERCE:
        reg_commerce(dp, C, A)
    if C.tpl in ("kino", "anime"):
        media.register(dp, C, A)
    elif C.tpl == "test":
        extras.reg_test(dp, C, A)
    elif C.tpl == "video":
        extras.reg_video(dp, C, A)
    reg_admin_common(dp, C, A)
    reg_menu(dp, C, A)  # eng oxirida: umumiy matn handleri
    return dp


# ============================================================ /start va obuna tekshiruvi
def reg_start(dp, C: Ctx):
    @dp.message(CommandStart())
    async def start(m: Message, state: FSMContext, command: CommandObject):
        await state.clear()
        await m.answer(C.D()["welcome"], reply_markup=menu_kb(C, m.from_user.id))
        if command.args and C.deeplink:
            await C.deeplink(m, command.args)

    @dp.callback_query(F.data == "chk")
    async def chk(c: CallbackQuery):
        _sub_cache.pop((C.token, c.from_user.id), None)
        miss = await missing_subs(c.bot, C.token, c.from_user.id)
        if miss:
            return await c.answer("❌ Hali hamma kanalga obuna boʻlmadingiz.", show_alert=True)
        try:
            await c.message.delete()
        except Exception:
            pass
        await c.message.answer("✅ Rahmat! Endi botdan foydalanishingiz mumkin.\n\n" + C.D()["welcome"],
                               reply_markup=menu_kb(C, c.from_user.id))
        await c.answer()


# ============================================================ UMUMIY MENYU / ALOQA
def reg_menu(dp, C: Ctx, A):
    token = C.token

    async def act_contact(m: Message, state: FSMContext):
        c = C.D()["contact"].strip()
        kb = InlineKeyboardBuilder()
        if valid_username(c):
            kb.button(text=f"📞 {c}", url=f"https://t.me/{c[1:]}")
        kb.button(text="✍️ Xabar yozish", callback_data="um")
        kb.adjust(1)
        await m.answer(f"☎️ Aloqa: {c}", reply_markup=kb.as_markup())

    async def act_help(m: Message, state: FSMContext):
        await m.answer(C.D()["help"])

    C.actions.setdefault("b_contact", act_contact)
    C.actions.setdefault("b_help", act_help)

    @dp.callback_query(F.data == "um")
    async def um(c: CallbackQuery, state: FSMContext):
        await state.set_state(UMsg.text)
        await c.message.answer("✍️ Xabaringizni yozing (matn, rasm, fayl...). Bekor qilish: /start")
        await c.answer()

    @dp.message(UMsg.text)
    async def um_send(m: Message, state: FSMContext):
        kb = InlineKeyboardBuilder()
        kb.button(text="↩️ Javob berish", callback_data=f"ur:{m.from_user.id}")
        for a in C.admin_ids():
            try:
                await m.bot.send_message(a, f"📩 Xabar: {m.from_user.full_name} (@{m.from_user.username}, {m.from_user.id})")
                await m.copy_to(a, reply_markup=kb.as_markup())
            except Exception:
                pass
        await state.clear()
        await m.answer("✅ Xabaringiz yuborildi.")

    @dp.callback_query(F.data.startswith("ur:"), A)
    async def ur(c: CallbackQuery, state: FSMContext):
        await state.set_state(ARep.text)
        await state.update_data(uid=int(c.data[3:]))
        await c.message.answer("Javob matnini yozing:")
        await c.answer()

    @dp.message(ARep.text, A)
    async def ur_send(m: Message, state: FSMContext):
        uid = (await state.get_data())["uid"]
        await state.clear()
        try:
            await m.bot.send_message(uid, "💬 Admin javobi:")
            await m.copy_to(uid)
            await m.answer("✅ Yuborildi.")
        except Exception:
            await m.answer("❌ Yuborib boʻlmadi.")

    @dp.message(F.text, F.text.startswith("/"))
    async def cmd_unknown(m: Message, state: FSMContext):
        if m.text.split()[0] in ("/panel", "/admin") and C.is_admin(m.from_user.id):
            await state.clear()
            return await panel_msg(m)
        await m.answer("Menyudan foydalaning 👇", reply_markup=menu_kb(C, m.from_user.id))

    async def panel_msg(m: Message):
        await m.answer(f"👑 Admin panel — @{C.username}", reply_markup=panel_kb(C))

    @dp.message(F.text, ~F.text.startswith("/"))
    async def on_text(m: Message, state: FSMContext):
        if await state.get_state() is not None:
            return
        t, d = m.text.strip(), C.D()
        if t == ADMIN_BTN and C.is_admin(m.from_user.id):
            return await panel_msg(m)
        for k, _ in TEMPLATES[C.tpl]["buttons"]:
            if d.get(k) == t and k in C.actions:
                return await C.actions[k](m, state)
        for x in cjson(token, "custom", []):
            if x["t"] == t:
                kb = None
                if x.get("u"):
                    b = InlineKeyboardBuilder()
                    b.button(text=f"🔗 {x['t']}", url=x["u"])
                    kb = b.as_markup()
                return await m.answer(x.get("r") or "👇", reply_markup=kb)
        if C.fallback:
            await C.fallback(m, state)


# ============================================================ ADMIN PANEL (umumiy)
def panel_kb(C: Ctx):
    kb = InlineKeyboardBuilder()
    for key, text in C.sections:
        kb.button(text=text, callback_data=f"ad:{key}")
    kb.adjust(2)
    return kb.as_markup()


def back_kb(extra=None):
    kb = InlineKeyboardBuilder()
    for t, cb in (extra or []):
        kb.button(text=t, callback_data=cb)
    kb.button(text="⬅️ Panel", callback_data="ad:home")
    kb.adjust(1)
    return kb.as_markup()


def reg_admin_common(dp, C: Ctx, A):
    token = C.token

    # ---------- statistika
    async def sec_stat(c: CallbackQuery, state):
        u = one("select count(*) c from cusers where token=?", (token,))["c"]
        new = one("select count(*) c from cusers where token=? and ts>?", (token, int(time.time()) - 86400))["c"]
        ban = one("select count(*) c from cusers where token=? and banned=1", (token,))["c"]
        t = f"📊 Statistika — @{C.username}\n\n👥 Foydalanuvchilar: {u}\n🆕 Oxirgi 24 soatda: {new}\n🚫 Banlangan: {ban}"
        if C.tpl in COMMERCE:
            o = one("select count(*) c, coalesce(sum(total),0) s from orders where token=? and status='done'", (token,))
            p = one("select count(*) c from orders where token=? and status='pending'", (token,))["c"]
            t += f"\n\n📦 Bajarilgan buyurtmalar: {o['c']}\n💵 Tushum: {money(o['s'])} soʻm\n⏳ Kutilayotgan: {p}"
        if C.stats_extra:
            t += "\n\n" + C.stats_extra()
        await show(c, t, back_kb())

    # ---------- xabar yuborish
    async def sec_bc(c: CallbackQuery, state: FSMContext):
        await state.set_state(Bc.msg)
        await show(c, "📣 Barcha foydalanuvchilarga yuboriladigan xabarni yuboring (matn/rasm/video).\nBekor qilish: /start")

    @dp.message(Bc.msg, A)
    async def bc_send(m: Message, state: FSMContext):
        await state.clear()
        users = many("select uid from cusers where token=? and banned=0", (token,))
        await m.answer(f"⏳ {len(users)} ta foydalanuvchiga yuborilmoqda...")
        n = 0
        for r in users:
            try:
                await m.copy_to(r["uid"])
                n += 1
            except Exception:
                pass
            await asyncio.sleep(0.05)
        await m.answer(f"📣 {n}/{len(users)} ta foydalanuvchiga yuborildi.", reply_markup=back_kb())

    # ---------- kanallar (majburiy / post)
    def chan_section(kind, title, hint):
        async def sec(c: CallbackQuery, state):
            rs = many("select * from chans where token=? and kind=?", (token, kind))
            kb = InlineKeyboardBuilder()
            for r in rs:
                kb.button(text=f"🗑 {r['title'] or r['chat']}", callback_data=f"cd:{r['id']}")
            kb.button(text="➕ Kanal qoʻshish", callback_data=f"ca:{kind}")
            kb.button(text="⬅️ Panel", callback_data="ad:home")
            kb.adjust(1)
            await show(c, f"{title}\n\n{hint}\n\nHozir: {len(rs)} ta (🗑 — oʻchirish)", kb.as_markup())
        return sec

    @dp.callback_query(F.data.startswith("ca:"), A)
    async def ca(c: CallbackQuery, state: FSMContext):
        await state.set_state(ChanAdd.chat)
        await state.update_data(kind=c.data[3:])
        await c.message.answer("Kanalni qoʻshish uchun:\n• @username yuboring, yoki\n• -100... ID yuboring, yoki\n"
                               "• kanaldan biror xabarni shu yerga forward qiling.\n\n"
                               "⚠️ Bot avval shu kanalda ADMIN boʻlishi shart!\nBekor qilish: /start")
        await c.answer()

    @dp.message(ChanAdd.chat, A)
    async def ca_save(m: Message, state: FSMContext):
        kind = (await state.get_data())["kind"]
        fo = getattr(m, "forward_origin", None)
        ref = getattr(getattr(fo, "chat", None), "id", None) or (m.text or "").strip()
        if not ref:
            return await m.answer("Kanal @username yoki ID yuboring.")
        try:
            chat = await m.bot.get_chat(_cid(ref))
            me = await m.bot.get_me()
            mem = await m.bot.get_chat_member(chat.id, me.id)
            if mem.status not in ("administrator", "creator"):
                return await m.answer("❌ Bot bu kanalda admin emas. Avval botni kanalga admin qiling, keyin qayta yuboring.")
        except Exception as e:
            return await m.answer(f"❌ Kanal topilmadi yoki bot kira olmadi: {e}")
        link = f"https://t.me/{chat.username}" if chat.username else ""
        if not link:
            try:
                link = (await m.bot.create_chat_invite_link(chat.id)).invite_link
            except Exception:
                link = ""
        if one("select 1 from chans where token=? and kind=? and chat=?", (token, kind, str(chat.id))):
            await state.clear()
            return await m.answer("Bu kanal allaqachon qoʻshilgan.", reply_markup=back_kb())
        sql("insert into chans(token,kind,chat,title,link) values(?,?,?,?,?)",
            (token, kind, str(chat.id), chat.title or "", link))
        await state.clear()
        await m.answer(f"✅ Kanal qoʻshildi: {chat.title}", reply_markup=back_kb())

    @dp.callback_query(F.data.startswith("cd:"), A)
    async def cd(c: CallbackQuery):
        sql("delete from chans where id=? and token=?", (int(c.data[3:]), token))
        await c.answer("🗑 Oʻchirildi")
        await c.message.answer("Kanal oʻchirildi.", reply_markup=back_kb())

    # ---------- dizayn va maxsus tugmalar
    async def sec_design(c: CallbackQuery, state):
        kb = InlineKeyboardBuilder()
        for k, label in design_labels(C.tpl).items():
            kb.button(text=label, callback_data=f"dk:{k}")
        kb.button(text="➕ Maxsus tugma qoʻshish", callback_data="cu:add")
        for i, x in enumerate(cjson(token, "custom", [])):
            kb.button(text=f"🗑 Maxsus: {x['t']}", callback_data=f"cu:del:{i}")
        kb.button(text="⬅️ Panel", callback_data="ad:home")
        kb.adjust(1)
        await show(c, "🎨 Matnlar va tugmalar. Nimani oʻzgartiramiz?", kb.as_markup())

    @dp.callback_query(F.data.startswith("dk:"), A)
    async def dk(c: CallbackQuery, state: FSMContext):
        key = c.data[3:]
        if key not in design_labels(C.tpl):
            return await c.answer()
        await state.set_state(DesignE.val)
        await state.update_data(key=key)
        await c.message.answer(f"Hozirgi:\n{C.D().get(key, '—')}\n\nYangi matnni yuboring (emoji mumkin):")
        await c.answer()

    @dp.message(DesignE.val, A, F.text)
    async def dk_save(m: Message, state: FSMContext):
        key = (await state.get_data())["key"]
        d = C.D()
        d[key] = m.text
        save_design(token, d)
        await state.clear()
        await m.answer("✅ Saqlandi. Foydalanuvchilar /start bosganda yangi menyu chiqadi.", reply_markup=back_kb())

    @dp.callback_query(F.data == "cu:add", A)
    async def cu_add(c: CallbackQuery, state: FSMContext):
        await state.set_state(CustomAdd.text)
        await c.message.answer("➕ Yangi tugma nomini yuboring (masalan: 📜 Qoidalar):")
        await c.answer()

    @dp.message(CustomAdd.text, A, F.text)
    async def cu_text(m: Message, state: FSMContext):
        await state.update_data(t=m.text.strip()[:40])
        await state.set_state(CustomAdd.content)
        await m.answer("Tugma bosilganda nima chiqsin?\n• Oddiy matn yuboring, yoki\n• havola yuboring (https://...) — tugma havola ochadi.")

    @dp.message(CustomAdd.content, A, F.text)
    async def cu_content(m: Message, state: FSMContext):
        t = (await state.get_data())["t"]
        items = cjson(token, "custom", [])
        x = {"t": t}
        if m.text.strip().startswith(("http://", "https://")):
            x["u"] = m.text.strip()
            x["r"] = "👇 Havolani oching:"
        else:
            x["r"] = m.text
        items.append(x)
        cset(token, "custom", json.dumps(items[:12], ensure_ascii=False))
        await state.clear()
        await m.answer("✅ Tugma qoʻshildi. Menyu yangilanishi uchun /start bosing.", reply_markup=back_kb())

    @dp.callback_query(F.data.startswith("cu:del:"), A)
    async def cu_del(c: CallbackQuery):
        items = cjson(token, "custom", [])
        i = int(c.data.split(":")[2])
        if 0 <= i < len(items):
            items.pop(i)
            cset(token, "custom", json.dumps(items, ensure_ascii=False))
        await c.answer("🗑 Oʻchirildi")
        await c.message.answer("Tugma oʻchirildi. /start bosing.", reply_markup=back_kb())

    # ---------- foydalanuvchilar (ban)
    async def sec_users(c: CallbackQuery, state: FSMContext):
        rs = many("select * from cusers where token=? order by ts desc limit 10", (token,))
        t = "👥 Soʻnggi foydalanuvchilar:\n" + "\n".join(
            f"{'🚫' if r['banned'] else '•'} {r['name'] or '—'} — {r['uid']}" for r in rs)
        await state.set_state(UserBan.uid)
        await show(c, t + "\n\nBan/unban qilish uchun foydalanuvchi ID raqamini yuboring (qayta yuborsangiz — ban olinadi):",
                   back_kb())

    @dp.message(UserBan.uid, A, F.text)
    async def ban_do(m: Message, state: FSMContext):
        if not m.text.strip().isdigit():
            return await m.answer("Faqat ID raqam yuboring.")
        uid = int(m.text)
        r = one("select banned from cusers where token=? and uid=?", (token, uid))
        if not r:
            return await m.answer("Bunday foydalanuvchi topilmadi.")
        nb = 0 if r["banned"] else 1
        sql("update cusers set banned=? where token=? and uid=?", (nb, token, uid))
        await state.clear()
        await m.answer("🚫 Banlandi." if nb else "✅ Ban olindi.", reply_markup=back_kb())

    # ---------- adminlar (faqat bot egasi)
    async def sec_adm(c: CallbackQuery, state: FSMContext):
        if c.from_user.id != C.owner:
            return await c.answer("Faqat bot egasi uchun", show_alert=True)
        kb = InlineKeyboardBuilder()
        for r in many("select uid from cadmins where token=?", (token,)):
            kb.button(text=f"🗑 {r['uid']}", callback_data=f"ar:{r['uid']}")
        kb.button(text="➕ Admin qoʻshish (ID)", callback_data="aa")
        kb.button(text="⬅️ Panel", callback_data="ad:home")
        kb.adjust(1)
        await show(c, f"👤 Adminlar. Bot egasi: {C.owner}\nQoʻshimcha adminlar (🗑 — olib tashlash):", kb.as_markup())

    @dp.callback_query(F.data == "aa", A)
    async def aa(c: CallbackQuery, state: FSMContext):
        if c.from_user.id != C.owner:
            return await c.answer("Faqat bot egasi", show_alert=True)
        await state.set_state(AdmAdd.uid)
        await c.message.answer("Yangi admin Telegram ID raqamini yuboring (u botga /start bosgan boʻlishi kerak):")
        await c.answer()

    @dp.message(AdmAdd.uid, A, F.text)
    async def aa_save(m: Message, state: FSMContext):
        if not m.text.strip().isdigit():
            return await m.answer("Faqat ID raqam yuboring.")
        uid = int(m.text)
        sql("insert or ignore into cadmins values(?,?)", (token, uid))
        await state.clear()
        try:
            await m.bot.send_message(uid, "✅ Siz bu botning admini etib tayinlandingiz. /start bosing.")
            note = ""
        except Exception:
            note = "\n⚠️ Unga xabar yetmadi — botga /start bosishini ayting."
        await m.answer(f"✅ Admin qoʻshildi: {uid}{note}", reply_markup=back_kb())

    @dp.callback_query(F.data.startswith("ar:"), A)
    async def ar(c: CallbackQuery):
        if c.from_user.id != C.owner:
            return await c.answer("Faqat bot egasi", show_alert=True)
        sql("delete from cadmins where token=? and uid=?", (token, int(c.data[3:])))
        await c.answer("🗑 Olib tashlandi")
        await c.message.answer("Admin olib tashlandi.", reply_markup=back_kb())

    # ---------- sozlamalar (shablonga xos)
    async def sec_cfg(c: CallbackQuery, state):
        kb = InlineKeyboardBuilder()
        for key, label, default, _ in C.settings:
            v = cget(token, key, default)
            kb.button(text=f"{label}: {v[:20]}", callback_data=f"cf:{key}")
        kb.button(text="⬅️ Panel", callback_data="ad:home")
        kb.adjust(1)
        await show(c, "⚙️ Sozlamalar:", kb.as_markup())

    @dp.callback_query(F.data.startswith("cf:"), A)
    async def cf(c: CallbackQuery, state: FSMContext):
        key = c.data[3:]
        st = next((s for s in C.settings if s[0] == key), None)
        if not st:
            return await c.answer()
        await state.set_state(SetVal.val)
        await state.update_data(key=key)
        await c.message.answer(f"{st[1]}\nHozirgi: {cget(token, key, st[2])}\n\nYangi qiymatni yuboring:")
        await c.answer()

    @dp.message(SetVal.val, A, F.text)
    async def cf_save(m: Message, state: FSMContext):
        key = (await state.get_data())["key"]
        st = next((s for s in C.settings if s[0] == key), None)
        if st and st[3] == "int" and not m.text.strip().isdigit():
            return await m.answer("Faqat raqam yuboring.")
        cset(token, key, m.text.strip())
        await state.clear()
        await m.answer("✅ Saqlandi.", reply_markup=back_kb())

    # ---------- bo'limlarni ro'yxatga olish (shablon boʻlimlaridan keyin)
    C.add_section("fc", "📢 Majburiy kanallar", chan_section("force", "📢 Majburiy obuna kanallari",
                  "Foydalanuvchi shu kanallarga obuna boʻlmaguncha botdan foydalana olmaydi."))
    C.sec["pc"] = chan_section("post", "📮 Post kanallari", "Anime/kino postlari shu kanallarga joylanadi.")
    if C.tpl in ("kino", "anime"):
        C.sections.append(("pc", "📮 Post kanallar"))
    if C.settings:
        C.add_section("cf", "⚙️ Sozlamalar", sec_cfg)
    C.add_section("ds", "🎨 Matn va tugmalar", sec_design)
    C.add_section("us", "👥 Foydalanuvchilar", sec_users)
    C.add_section("am", "👤 Adminlar", sec_adm)
    C.add_section("bc", "📣 Xabar yuborish", sec_bc)
    C.add_section("st", "📊 Statistika", sec_stat)

    @dp.callback_query(F.data.startswith("ad:"), A)
    async def ad_cb(c: CallbackQuery, state: FSMContext):
        await state.clear()
        key = c.data[3:]
        if key == "home":
            await show(c, f"👑 Admin panel — @{C.username}", panel_kb(C))
        elif key in C.sec:
            await C.sec[key](c, state)
        try:
            await c.answer()
        except Exception:
            pass


# ============================================================ SAVDO (SMM / Stars / Doʻkon / Video / AI paketlari)
KSPEC = {
    "cat": {"title": "Kategoriya", "price": False},
    "service": {"title": "Xizmat", "price": True, "price_q": "💰 1000 ta uchun narx (soʻm, raqam):",
                "extra": "🔢 Minimal-maksimal miqdor (masalan: 100-50000):", "extra_default": "100-100000",
                "extra_label": "Min-max"},
    "stars": {"title": "Stars paketi", "price": True},
    "premium": {"title": "Premium paketi", "price": True},
    "gift": {"title": "Sovgʻa", "price": True},
    "game": {"title": "Oʻyin", "price": False,
             "extra": "Foydalanuvchidan nimani soʻraymiz? (masalan: PUBG ID raqamingizni yuboring):",
             "extra_label": "Soʻrov matni"},
    "pack": {"title": "Donat paketi", "price": True},
    "product": {"title": "Mahsulot", "price": True, "extra": "📝 Tavsif ('-' — yoʻq):", "extra_default": "",
                "extra_label": "Tavsif", "photo": True},
    "vpack": {"title": "Video paketi", "price": True, "extra": "🎞 Nechta video beradi? (raqam):",
              "extra_label": "Videolar soni", "digit": True},
}
CHILD_OF = {"game": "pack"}


def child_kind(tpl, pkind):
    return CHILD_OF.get(pkind) or {"smm": "service", "shop": "product"}.get(tpl, "service")


def item_label(r):
    if r["kind"] == "service":
        return f"{r['name']} — {money(r['price'])}/1000"
    return f"{r['name']} — {money(r['price'])} soʻm"


def minmax(extra):
    m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", extra or "")
    return (int(m[1]), int(m[2])) if m else (100, 100000)


def reg_commerce(dp, C: Ctx, A):
    token, tpl = C.token, C.tpl

    # ---------------- foydalanuvchi tomoni ----------------
    async def show_items(m: Message, kind, title, cat=None):
        q, a = "select * from items where token=? and kind=?", [token, kind]
        if cat is not None:
            q += " and cat=?"
            a.append(cat)
        rs = many(q + " order by id", a)
        if not rs:
            return await m.answer("Hozircha boʻsh.")
        kb = InlineKeyboardBuilder()
        for r in rs:
            kb.button(text=item_label(r), callback_data=f"buy:{r['id']}")
        kb.adjust(1)
        await m.answer(title, reply_markup=kb.as_markup())

    async def show_parents(m: Message, pkind, title):
        rs = many("select * from items where token=? and kind=? order by id", (token, pkind))
        if tpl in ("smm", "shop") and one("select 1 from items where token=? and kind=? and cat=0",
                                          (token, child_kind(tpl, pkind))):
            rs = list(rs) + [{"id": 0, "name": "📦 Boshqa"}]
        if not rs:
            return await m.answer("Hozircha boʻsh.")
        kb = InlineKeyboardBuilder()
        for r in rs:
            kb.button(text=r["name"], callback_data=f"pt:{r['id']}")
        kb.adjust(2)
        await m.answer(title, reply_markup=kb.as_markup())

    @dp.callback_query(F.data.startswith("pt:"))
    async def pt(c: CallbackQuery):
        pid = int(c.data[3:])
        if pid == 0:
            kind, name = child_kind(tpl, "cat"), "📦 Boshqa"
        else:
            p = one("select * from items where id=? and token=?", (pid, token))
            if not p:
                return await c.answer("Topilmadi", show_alert=True)
            kind, name = child_kind(tpl, p["kind"]), p["name"]
        await show_items(c.message, kind, f"{name}:", pid)
        await c.answer()

    async def a_serv(m, s): await show_parents(m, "cat", "📈 Kategoriyani tanlang:")
    async def a_shop(m, s): await show_parents(m, "cat", "🛍 Kategoriyani tanlang:")
    async def a_stars(m, s): await show_items(m, "stars", "⭐ Stars paketlari:")
    async def a_prem(m, s): await show_items(m, "premium", "💎 Premium obuna:")
    async def a_gift(m, s): await show_items(m, "gift", "🎁 Sovgʻani tanlang:")
    async def a_game(m, s): await show_parents(m, "game", "🎮 Oʻyinni tanlang:")

    async def a_buy(m, s):
        kind = "vpack"
        from core import quota
        f, cr = quota(token, m.from_user.id, "2")
        await m.answer(f"💳 Hisobingiz:\n🆓 Bugungi bepul: {f} ta\n💰 Sotib olingan: {cr} ta")
        await show_items(m, kind, "📦 Paketni tanlang:")

    async def a_prices(m, s):
        lines = []
        for kind, title in (("stars", "⭐ Stars"), ("premium", "💎 Premium"), ("gift", "🎁 Sovgʻalar")):
            rs = many("select * from items where token=? and kind=? order by id", (token, kind))
            if rs:
                lines.append(title + ":\n" + "\n".join(f"  • {r['name']} — {money(r['price'])} soʻm" for r in rs))
        for g in many("select * from items where token=? and kind='game' order by id", (token,)):
            ps = many("select * from items where token=? and kind='pack' and cat=? order by id", (token, g["id"]))
            if ps:
                lines.append(f"🎮 {g['name']}:\n" + "\n".join(f"  • {r['name']} — {money(r['price'])} soʻm" for r in ps))
        await m.answer("\n\n".join(lines) or "Narxlar hali kiritilmagan.")

    async def a_orders(m, s):
        rs = many("select * from orders where token=? and uid=? order by id desc limit 10", (token, m.from_user.id))
        icon = {"pending": "⏳", "done": "✅", "rejected": "❌"}
        await m.answer("\n".join(f"{icon.get(r['status'], '•')} #{r['id']} {r['item']} — {money(r['total'])} soʻm"
                                 for r in rs) or "Buyurtmalar yoʻq.")

    async def a_pay(m, s):
        pm = many("select * from paym where token=?", (token,))
        t = "\n\n".join(f"💳 {p['name']}\n{p['info']}" for p in pm) or C.D()["card"]
        await m.answer("Toʻlov usullari:\n\n" + t)

    reg = {"smm": {"b_serv": a_serv}, "shop": {"b_shop": a_shop},
           "stars": {"b_stars": a_stars, "b_prem": a_prem, "b_gift": a_gift, "b_game": a_game, "b_prices": a_prices},
           "video": {"b_buy": a_buy}}
    C.actions.update(reg.get(tpl, {}))
    if tpl in ("smm", "stars", "shop"):
        C.actions.update({"b_orders": a_orders, "b_pay": a_pay})
    if tpl == "shop":
        C.settings.append(("shop_ask", "📍 Mijozdan soʻraladigan maʼlumot", "📍 Yetkazib berish manzili va telefon raqamingizni yuboring:", "text"))

    # ---------------- buyurtma jarayoni ----------------
    @dp.callback_query(F.data.startswith("buy:"))
    async def buy(c: CallbackQuery, state: FSMContext):
        r = one("select * from items where id=? and token=?", (int(c.data[4:]), token))
        if not r:
            return await c.answer("Topilmadi", show_alert=True)
        await state.clear()
        await state.update_data(item=r["name"], item_id=r["id"], kind=r["kind"], price=r["price"],
                                extra=r["extra"] or "", info="-")
        await c.answer()
        if r["kind"] == "vpack":
            return await ask_payment(c.message, state, r["price"])
        k = r["kind"]
        if k == "service":
            lo, hi = minmax(r["extra"])
            prompt = f"🔗 Havola (link) yuboring:\n(Miqdor: {lo} – {hi})"
        elif k in ("stars", "premium", "gift"):
            prompt = "👤 Qabul qiluvchi Telegram @username yuboring:"
        elif k == "pack":
            g = one("select * from items where id=?", (r["cat"],))
            prompt = (g["extra"] if g and g["extra"] else "🎮 Oʻyin ID raqamingizni yuboring:")
        else:
            prompt = cget(token, "shop_ask", "📍 Yetkazib berish manzili va telefon raqamingizni yuboring:")
            if k == "product":
                cap = f"🛍 {r['name']}\n💵 {money(r['price'])} soʻm" + (f"\n\n{r['extra']}" if r["extra"] else "")
                if r["photo"]:
                    await c.message.answer_photo(r["photo"], caption=cap)
                else:
                    await c.message.answer(cap)
        await state.set_state(Order.info)
        await c.message.answer(prompt)

    async def ask_payment(msg: Message, state: FSMContext, total: int):
        await state.update_data(total=total)
        pm = many("select * from paym where token=?", (token,))
        if len(pm) > 1:
            await state.set_state(Order.pay)
            kb = InlineKeyboardBuilder()
            for p in pm:
                kb.button(text=f"💳 {p['name']}", callback_data=f"pm:{p['id']}")
            kb.adjust(1)
            return await msg.answer(f"💵 Toʻlov summasi: {money(total)} soʻm\nToʻlov usulini tanlang:", reply_markup=kb.as_markup())
        req = f"💳 {pm[0]['name']}\n{pm[0]['info']}" if pm else C.D()["card"]
        await state.set_state(Order.receipt)
        await msg.answer(f"💵 Toʻlov summasi: {money(total)} soʻm\n\n{req}\n\nToʻlovni qilib, chekni (rasm) yuboring 👇")

    @dp.callback_query(F.data.startswith("pm:"), Order.pay)
    async def pm_pick(c: CallbackQuery, state: FSMContext):
        p = one("select * from paym where id=? and token=?", (int(c.data[3:]), token))
        if not p:
            return await c.answer("Topilmadi", show_alert=True)
        total = (await state.get_data())["total"]
        await state.set_state(Order.receipt)
        await c.message.answer(f"💵 Toʻlov summasi: {money(total)} soʻm\n\n💳 {p['name']}\n{p['info']}\n\n"
                               "Toʻlovni qilib, chekni (rasm) yuboring 👇")
        await c.answer()

    @dp.message(Order.info, F.text)
    async def got_info(m: Message, state: FSMContext):
        s = await state.get_data()
        txt = m.text.strip()
        if s["kind"] in ("stars", "premium", "gift") and not valid_username(txt):
            return await m.answer("❌ @username notoʻgʻri. Masalan: @ali_123")
        await state.update_data(info=txt)
        if s["kind"] == "service":
            await state.set_state(Order.qty)
            lo, hi = minmax(s["extra"])
            return await m.answer(f"🔢 Miqdorni yuboring ({lo} – {hi}):")
        await ask_payment(m, state, s["price"])

    @dp.message(Order.qty, F.text)
    async def got_qty(m: Message, state: FSMContext):
        s = await state.get_data()
        lo, hi = minmax(s["extra"])
        if not m.text.strip().isdigit() or not lo <= int(m.text) <= hi:
            return await m.answer(f"{lo} dan {hi} gacha raqam yozing.")
        q = int(m.text)
        await state.update_data(info=f"{s['info']} | {q} ta")
        await ask_payment(m, state, max(s["price"] * q // 1000, 1))

    @dp.message(Order.receipt, F.photo)
    async def receipt(m: Message, state: FSMContext):
        s = await state.get_data()
        fid = m.photo[-1].file_id
        oid = sql("insert into orders(token,uid,item,info,total,status,kind,extra,receipt,ts) "
                  "values(?,?,?,?,?,'pending',?,?,?,?)",
                  (token, m.from_user.id, s["item"], s["info"], s["total"], s["kind"], s["extra"], fid,
                   int(time.time()))).lastrowid
        kb = InlineKeyboardBuilder()
        kb.button(text="✅ Bajarildi", callback_data=f"ok:{oid}")
        kb.button(text="❌ Rad etish", callback_data=f"no:{oid}")
        await C.notify_photo(m.bot, fid, order_text(oid, m.from_user, s), kb.as_markup())
        await state.clear()
        await m.answer("✅ Chek yuborildi. Admin tekshirgach xabar beradi.")

    @dp.message(Order.receipt)
    async def receipt_bad(m: Message):
        await m.answer("Iltimos, chekni rasm sifatida yuboring (yoki /start).")

    def order_text(oid, user, s):
        return (f"🆕 Buyurtma #{oid}\n👤 {user.full_name} ({user.id})\n📦 {s['item']}\n"
                f"ℹ️ {s['info']}\n💵 {money(s['total'])} soʻm")

    @dp.callback_query(F.data.regexp(r"^(ok|no):\d+$"), A)
    async def decide(c: CallbackQuery):
        act, oid = c.data.split(":")
        o = one("select * from orders where id=? and token=?", (int(oid), token))
        if not o or o["status"] != "pending":
            return await c.answer("Allaqachon koʻrilgan", show_alert=True)
        st = "done" if act == "ok" else "rejected"
        sql("update orders set status=? where id=?", (st, o["id"]))
        if act == "ok":
            if o["kind"] == "vpack":
                n = int(o["extra"] or 0)
                sql("update cusers set credits=credits+? where token=? and uid=?", (n, token, o["uid"]))
                txt = f"✅ Hisobingizga +{n} ta qoʻshildi!"
            else:
                txt = C.D()["done"]
        else:
            txt = "❌ Buyurtma rad etildi. Admin bilan bogʻlaning."
        try:
            await c.bot.send_message(o["uid"], f"#{o['id']} — {txt}")
        except Exception:
            pass
        mark = "\n\n✅ BAJARILDI" if act == "ok" else "\n\n❌ RAD ETILDI"
        try:
            if c.message.photo:
                await c.message.edit_caption(caption=(c.message.caption or "") + mark)
            else:
                await c.message.edit_text((c.message.text or "") + mark)
        except Exception:
            pass
        await c.answer()

    # ---------------- admin: buyurtmalar ----------------
    async def sec_orders(c: CallbackQuery, state):
        rs = many("select * from orders where token=? and status='pending' order by id desc limit 15", (token,))
        kb = InlineKeyboardBuilder()
        for r in rs:
            kb.button(text=f"#{r['id']} {r['item'][:22]} — {money(r['total'])}", callback_data=f"ov:{r['id']}")
        kb.button(text="📜 Oxirgi buyurtmalar", callback_data="ol")
        kb.button(text="⬅️ Panel", callback_data="ad:home")
        kb.adjust(1)
        await show(c, f"📦 Kutilayotgan buyurtmalar: {len(rs)} ta", kb.as_markup())

    @dp.callback_query(F.data.startswith("ov:"), A)
    async def ov(c: CallbackQuery):
        o = one("select * from orders where id=? and token=?", (int(c.data[3:]), token))
        if not o:
            return await c.answer("Topilmadi", show_alert=True)
        u = one("select name from cusers where token=? and uid=?", (token, o["uid"]))
        cap = (f"📦 Buyurtma #{o['id']} — {o['status']}\n👤 {u['name'] if u else ''} ({o['uid']})\n"
               f"🧾 {o['item']}\nℹ️ {o['info']}\n💵 {money(o['total'])} soʻm\n🕒 {fmt(o['ts']) if o['ts'] else '—'}")
        kb = InlineKeyboardBuilder()
        if o["status"] == "pending":
            kb.button(text="✅ Bajarildi", callback_data=f"ok:{o['id']}")
            kb.button(text="❌ Rad etish", callback_data=f"no:{o['id']}")
        kb.button(text="⬅️ Orqaga", callback_data="ad:orders")
        kb.adjust(2, 1)
        if o["receipt"]:
            await c.message.answer_photo(o["receipt"], caption=cap, reply_markup=kb.as_markup())
        else:
            await c.message.answer(cap, reply_markup=kb.as_markup())
        await c.answer()

    @dp.callback_query(F.data == "ol", A)
    async def ol(c: CallbackQuery):
        rs = many("select * from orders where token=? order by id desc limit 15", (token,))
        icon = {"pending": "⏳", "done": "✅", "rejected": "❌"}
        await show(c, "📜 Oxirgi buyurtmalar:\n\n" + ("\n".join(
            f"{icon.get(r['status'], '•')} #{r['id']} {r['item']} — {money(r['total'])} ({r['uid']})" for r in rs) or "Yoʻq"),
            back_kb([("📦 Buyurtmalar", "ad:orders")]))
        await c.answer()

    # ---------------- admin: toʻlov usullari ----------------
    async def sec_pm(c: CallbackQuery, state):
        rs = many("select * from paym where token=?", (token,))
        kb = InlineKeyboardBuilder()
        for r in rs:
            kb.button(text=f"🗑 {r['name']}", callback_data=f"pd:{r['id']}")
        kb.button(text="➕ Toʻlov usuli qoʻshish", callback_data="pa")
        kb.button(text="⬅️ Panel", callback_data="ad:home")
        kb.adjust(1)
        t = "\n\n".join(f"💳 {r['name']}\n{r['info']}" for r in rs) or "Hozircha yoʻq (standart: dizayndagi rekvizit)."
        await show(c, "💳 Toʻlov usullari (qoʻlda, chek orqali):\n\n" + t, kb.as_markup())

    @dp.callback_query(F.data == "pa", A)
    async def pa(c: CallbackQuery, state: FSMContext):
        await state.set_state(PmAdd.name)
        await c.message.answer("Toʻlov usuli nomi (masalan: Humo, Uzcard, Click):")
        await c.answer()

    @dp.message(PmAdd.name, A, F.text)
    async def pa_name(m: Message, state: FSMContext):
        await state.update_data(name=m.text.strip()[:30])
        await state.set_state(PmAdd.info)
        await m.answer("Rekvizitlarni yuboring (karta raqami, ism-familiya va h.k.):")

    @dp.message(PmAdd.info, A, F.text)
    async def pa_info(m: Message, state: FSMContext):
        n = (await state.get_data())["name"]
        sql("insert into paym(token,name,info) values(?,?,?)", (token, n, m.text.strip()))
        await state.clear()
        await m.answer("✅ Toʻlov usuli qoʻshildi.", reply_markup=back_kb([("💳 Toʻlov usullari", "ad:pm")]))

    @dp.callback_query(F.data.startswith("pd:"), A)
    async def pd(c: CallbackQuery):
        sql("delete from paym where id=? and token=?", (int(c.data[3:]), token))
        await c.answer("🗑 Oʻchirildi")
        await c.message.answer("Oʻchirildi.", reply_markup=back_kb([("💳 Toʻlov usullari", "ad:pm")]))

    # ---------------- admin: katalog (narx/xizmat qoʻshish) ----------------
    def flat_section(kind, title):
        async def sec(c: CallbackQuery, state):
            rs = many("select * from items where token=? and kind=? order by id", (token, kind))
            kb = InlineKeyboardBuilder()
            for r in rs:
                kb.button(text=item_label(r), callback_data=f"ie:{r['id']}")
            kb.button(text="➕ Qoʻshish", callback_data=f"ia:{kind}:0")
            kb.button(text="⬅️ Panel", callback_data="ad:home")
            kb.adjust(1)
            await show(c, f"{title}\nTahrirlash uchun bosing:", kb.as_markup())
        return sec

    def tree_section(pkind, title):
        async def sec(c: CallbackQuery, state):
            rs = many("select * from items where token=? and kind=? order by id", (token, pkind))
            kb = InlineKeyboardBuilder()
            for r in rs:
                kb.button(text=r["name"], callback_data=f"tp:{r['id']}")
            kb.button(text=f"➕ {KSPEC[pkind]['title']} qoʻshish", callback_data=f"ia:{pkind}:0")
            kb.button(text="⬅️ Panel", callback_data="ad:home")
            kb.adjust(2)
            await show(c, f"{title}\nBoʻlimni tanlang:", kb.as_markup())
        return sec

    @dp.callback_query(F.data.startswith("tp:"), A)
    async def tp(c: CallbackQuery):
        p = one("select * from items where id=? and token=?", (int(c.data[3:]), token))
        if not p or p["kind"] not in ("cat", "game"):
            return await c.answer("Topilmadi", show_alert=True)
        ck = child_kind(tpl, p["kind"])
        rs = many("select * from items where token=? and kind=? and cat=? order by id", (token, ck, p["id"]))
        kb = InlineKeyboardBuilder()
        for r in rs:
            kb.button(text=item_label(r), callback_data=f"ie:{r['id']}")
        kb.button(text=f"➕ {KSPEC[ck]['title']} qoʻshish", callback_data=f"ia:{ck}:{p['id']}")
        kb.button(text="✏️ Nomi / sozlamasi", callback_data=f"ie:{p['id']}")
        kb.button(text="⬅️ Orqaga", callback_data=f"ad:{'games' if p['kind'] == 'game' else 'cats'}")
        kb.adjust(1)
        await show(c, f"📂 {p['name']} — {len(rs)} ta", kb.as_markup())
        await c.answer()

    def item_info(r):
        sp = KSPEC.get(r["kind"], {})
        t = f"{sp.get('title', r['kind'])}: {r['name']}"
        if sp.get("price"):
            t += f"\n💰 Narx: {money(r['price'])} soʻm" + (" (1000 ta uchun)" if r["kind"] == "service" else "")
        if sp.get("extra_label"):
            t += f"\n⚙️ {sp['extra_label']}: {r['extra'] or '—'}"
        return t

    def back_cb(r):
        if r["cat"]:
            return f"tp:{r['cat']}"
        if r["kind"] in ("cat",):
            return "ad:cats"
        if r["kind"] == "game":
            return "ad:games"
        return {"stars": "ad:fl_stars", "premium": "ad:fl_premium", "gift": "ad:fl_gift",
                "vpack": "ad:packs"}.get(r["kind"], "ad:home")

    @dp.callback_query(F.data.startswith("ie:"), A)
    async def ie(c: CallbackQuery):
        r = one("select * from items where id=? and token=?", (int(c.data[3:]), token))
        if not r:
            return await c.answer("Topilmadi", show_alert=True)
        sp = KSPEC.get(r["kind"], {})
        kb = InlineKeyboardBuilder()
        kb.button(text="✏️ Nomi", callback_data=f"ed:{r['id']}:name")
        if sp.get("price"):
            kb.button(text="💰 Narxi", callback_data=f"ed:{r['id']}:price")
        if sp.get("extra_label"):
            kb.button(text=f"⚙️ {sp['extra_label']}", callback_data=f"ed:{r['id']}:extra")
        if sp.get("photo"):
            kb.button(text="🖼 Rasmi", callback_data=f"ed:{r['id']}:photo")
        kb.button(text="🗑 Oʻchirish", callback_data=f"rm:{r['id']}")
        kb.button(text="⬅️ Orqaga", callback_data=back_cb(r))
        kb.adjust(2)
        await show(c, item_info(r), kb.as_markup())
        await c.answer()

    @dp.callback_query(F.data.startswith("rm:"), A)
    async def rm(c: CallbackQuery):
        r = one("select * from items where id=? and token=?", (int(c.data[3:]), token))
        if r:
            sql("delete from items where token=? and (id=? or (cat=? and ?>0))", (token, r["id"], r["id"], r["id"]))
            await c.answer("🗑 Oʻchirildi")
            await c.message.answer("🗑 Oʻchirildi.", reply_markup=back_kb([("⬅️ Orqaga", back_cb(r))]))
        else:
            await c.answer()

    @dp.callback_query(F.data.startswith("ed:"), A)
    async def ed(c: CallbackQuery, state: FSMContext):
        _, iid, field = c.data.split(":")
        r = one("select * from items where id=? and token=?", (int(iid), token))
        if not r:
            return await c.answer("Topilmadi", show_alert=True)
        await state.set_state(EditItem.val)
        await state.update_data(iid=r["id"], field=field)
        q = {"name": "Yangi nomni yuboring:", "price": "Yangi narxni yuboring (raqam):",
             "extra": KSPEC[r["kind"]].get("extra", "Yangi qiymat:"), "photo": "Yangi rasmni yuboring:"}[field]
        await c.message.answer(q)
        await c.answer()

    @dp.message(EditItem.val, A)
    async def ed_save(m: Message, state: FSMContext):
        s = await state.get_data()
        r = one("select * from items where id=? and token=?", (s["iid"], token))
        if not r:
            await state.clear()
            return
        f, txt = s["field"], (m.text or "").strip()
        if f == "photo":
            if not m.photo:
                return await m.answer("Rasm yuboring.")
            val = m.photo[-1].file_id
        elif f == "price":
            if not txt.isdigit():
                return await m.answer("Faqat raqam.")
            val = int(txt)
        else:
            if not txt:
                return await m.answer("Matn yuboring.")
            val = txt
            err = validate_extra(r["kind"], txt) if f == "extra" else None
            if err:
                return await m.answer(err)
        col = {"name": "name", "price": "price", "extra": "extra", "photo": "photo"}[f]
        sql(f"update items set {col}=? where id=?", (val, r["id"]))
        await state.clear()
        await m.answer("✅ Saqlandi.", reply_markup=back_kb([("⬅️ Orqaga", back_cb(r))]))

    def validate_extra(kind, txt):
        if kind == "service" and not re.fullmatch(r"\d+\s*-\s*\d+", txt):
            return "Format: 100-50000"
        if KSPEC[kind].get("digit") and not txt.isdigit():
            return "Faqat raqam yuboring."
        return None

    @dp.callback_query(F.data.startswith("ia:"), A)
    async def ia(c: CallbackQuery, state: FSMContext):
        _, kind, cat = c.data.split(":")
        sp = KSPEC[kind]
        steps = ["name"] + (["price"] if sp.get("price") else []) + (["extra"] if sp.get("extra") else []) \
            + (["photo"] if sp.get("photo") else [])
        await state.set_state(AddItem.val)
        await state.update_data(kind=kind, cat=int(cat), steps=steps, vals={})
        await c.message.answer(f"➕ {sp['title']} qoʻshish\n\n📝 Nomini yuboring:\n(Bekor qilish: /start)")
        await c.answer()

    @dp.message(AddItem.val, A)
    async def ia_val(m: Message, state: FSMContext):
        s = await state.get_data()
        kind, cur, vals = s["kind"], s["steps"][0], s["vals"]
        sp = KSPEC[kind]
        txt = (m.text or "").strip()
        if cur == "photo":
            if m.photo:
                vals["photo"] = m.photo[-1].file_id
            elif txt == "-":
                vals["photo"] = ""
            else:
                return await m.answer("Rasm yuboring yoki '-' deb yozing.")
        else:
            if not txt:
                return await m.answer("Matn yuboring.")
            if cur == "price":
                if not txt.isdigit():
                    return await m.answer("Faqat raqam yuboring.")
                vals["price"] = int(txt)
            elif cur == "extra":
                if txt == "-" and kind == "product":
                    txt = ""
                elif (err := validate_extra(kind, txt)):
                    return await m.answer(err)
                vals["extra"] = txt
            else:
                vals["name"] = txt[:60]
        steps = s["steps"][1:]
        await state.update_data(steps=steps, vals=vals)
        if steps:
            nxt = steps[0]
            q = {"price": sp.get("price_q", "💰 Narxini yuboring (soʻm, raqam):"), "extra": sp.get("extra", ""),
                 "photo": "🖼 Rasm yuboring yoki '-' deb yozing:"}[nxt]
            return await m.answer(q)
        sql("insert into items(token,kind,name,price,cat,extra,photo) values(?,?,?,?,?,?,?)",
            (token, kind, vals["name"], vals.get("price", 0), s["cat"],
             vals.get("extra", sp.get("extra_default", "")), vals.get("photo", "")))
        await state.clear()
        kb = InlineKeyboardBuilder()
        kb.button(text="➕ Yana qoʻshish", callback_data=f"ia:{kind}:{s['cat']}")
        kb.button(text="⬅️ Orqaga", callback_data=f"tp:{s['cat']}" if s["cat"] else "ad:home")
        kb.adjust(1)
        await m.answer(f"✅ {sp['title']} qoʻshildi: {vals['name']}", reply_markup=kb.as_markup())

    # ---------------- admin boʻlimlarini roʻyxatga olish ----------------
    C.add_section("orders", "📦 Buyurtmalar", sec_orders)
    if tpl == "smm":
        C.add_section("cats", "📈 Xizmatlar", tree_section("cat", "📈 Kategoriyalar va xizmatlar"))
    elif tpl == "shop":
        C.add_section("cats", "🛍 Katalog", tree_section("cat", "🛍 Kategoriyalar va mahsulotlar"))
    elif tpl == "stars":
        C.add_section("fl_stars", "⭐ Stars narxlari", flat_section("stars", "⭐ Stars paketlari"))
        C.add_section("fl_premium", "💎 Premium narxlari", flat_section("premium", "💎 Premium paketlari"))
        C.add_section("fl_gift", "🎁 Sovgʻalar", flat_section("gift", "🎁 Sovgʻalar (gift)"))
        C.add_section("games", "🎮 Oʻyin donat", tree_section("game", "🎮 Oʻyinlar va donat paketlari"))
    elif tpl == "video":
        C.add_section("packs", "📦 Paketlar", flat_section("vpack", "📦 Sotiladigan paketlar"))
    C.add_section("pm", "💳 Toʻlov usullari", sec_pm)
