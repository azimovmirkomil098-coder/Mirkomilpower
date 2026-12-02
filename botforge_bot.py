"""
BotForge — pulli bot-konstruktor (aiogram 3)

Shablonlar : SMM, Kino, Anime, Premium/Stars (+donat), Doʻkon, Mock test, Video
Mijoz      : bot yaratadi (pullik), oʻz ID sini admin qiladi, bot ichidagi admin paneldan boshqaradi
Admin      : narxlar, rekvizit, statistika, broadcast, balans, botlar

Ishga tushirish:
    export BOT_TOKEN="asosiy_bot_tokeni"
    export ADMIN_IDS="123456789"
    python botforge_bot.py
"""
import asyncio
import json
import logging
import os
import re
import sqlite3
import tempfile
import time

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import media
from child import build_child
from core import (ADMINS, MAIN_TOKEN, RUNNING, TEMPLATES, balance, db,
                  design_labels, ensure_user, fmt, get_design, init_db, log, many, money, one, price,
                  save_design, seed, setting, sql, default_design)


# ============================================================ BOLA BOTLARNI ISHGA TUSHIRISH
tasks: dict[str, asyncio.Task] = {}


async def run_child(token: str):
    bot = Bot(token)
    RUNNING[token] = bot
    try:
        await build_child(token).start_polling(bot, handle_signals=False, close_bot_session=False)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logging.error("Bola bot toʻxtadi: %s", e)
    finally:
        if RUNNING.get(token) is bot:
            RUNNING.pop(token, None)
        try:
            await bot.session.close()
        except Exception:
            pass


def launch(token: str):
    tasks[token] = asyncio.create_task(run_child(token))


def stop_bot(token: str):
    t = tasks.pop(token, None)
    if t:
        t.cancel()


def start_bot(token: str):
    t = tasks.get(token)
    if not t or t.done():
        launch(token)


def toggle_bot(b, uid, name) -> str:
    if b["active"]:
        stop_bot(b["token"])
        sql("update bots set active=0 where id=?", (b["id"],))
        log(uid, name, b["username"], b["template"], "⏹ toʻxtatildi")
        return "⏹ Bot toʻxtatildi."
    if b["expires"] <= time.time():
        return "⚠️ Hosting muddati tugagan. Avval hostingni uzaytiring."
    sql("update bots set active=1 where id=?", (b["id"],))
    start_bot(b["token"])
    log(uid, name, b["username"], b["template"], "▶️ ishga tushirildi")
    return "▶️ Bot ishga tushirildi."


def delete_bot_full(b):
    stop_bot(b["token"])
    for t in ("cusers", "items", "orders", "cadmins", "chans", "titles", "episodes", "favs", "sched", "paym",
              "cfg", "usage", "quiz_cat", "quiz_q", "quiz_res"):
        sql(f"delete from {t} where token=?", (b["token"],))
    sql("delete from bots where id=?", (b["id"],))


# ============================================================ ASOSIY BOT
class CreateBot(StatesGroup):
    token = State()
    admin = State()


class Topup(StatesGroup):
    amount = State()
    receipt = State()


class Contact(StatesGroup):
    msg = State()


class AdminReply(StatesGroup):
    text = State()


class AdminEdit(StatesGroup):
    value = State()


class AdminBC(StatesGroup):
    text = State()


class AdminBal(StatesGroup):
    data = State()


class DesignEdit(StatesGroup):
    value = State()


class MyAdm(StatesGroup):
    uid = State()


dp = Dispatcher()


def main_menu(uid):
    rows = [[KeyboardButton(text="🤖 Bot yaratish"), KeyboardButton(text="📂 Botlarim")],
            [KeyboardButton(text="💰 Balans"), KeyboardButton(text="💵 Narxlar")],
            [KeyboardButton(text="💬 Admin bilan bogʻlanish"), KeyboardButton(text="⭐ Premium hosting")]]
    if uid in ADMINS:
        rows.append([KeyboardButton(text="👑 Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


async def notify_admins(bot: Bot, text: str, **kw):
    for a in ADMINS:
        try:
            await bot.send_message(a, text, **kw)
        except Exception:
            pass


@dp.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    names = ", ".join(t["name"] for t in TEMPLATES.values())
    await m.answer(f"👋 BotForge'ga xush kelibsiz!\nBu yerda tayyor botlarni yaratib, oʻzingiz boshqarishingiz mumkin:\n{names}",
                   reply_markup=main_menu(m.from_user.id))


@dp.message(F.text == "💵 Narxlar")
async def prices(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("💵 Bot yaratish narxlari:\n\n" + "\n".join(
        f"{t['name']} — {money(price(k))} soʻm" for k, t in TEMPLATES.items())
        + f"\n\n🌐 Hosting: dastlabki {setting('hosting_days')} kun narxga kiritilgan.\n"
          f"Uzaytirish: {money(setting('price_hosting'))} soʻm / {setting('hosting_days')} kun")


@dp.message(F.text == "🤖 Bot yaratish")
async def create(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    kb = InlineKeyboardBuilder()
    for k, t in TEMPLATES.items():
        kb.button(text=f"{t['name']} — {money(price(k))} soʻm", callback_data=f"new:{k}")
    kb.adjust(1)
    await m.answer(f"Qaysi botni yaratamiz?\n💰 Balansingiz: {money(balance(m.from_user.id))} soʻm",
                   reply_markup=kb.as_markup())


@dp.callback_query(F.data.startswith("new:"))
async def new_cb(c: CallbackQuery, state: FSMContext):
    tpl = c.data[4:]
    if tpl not in TEMPLATES:
        return await c.answer()
    if balance(c.from_user.id) < price(tpl):
        await c.message.answer(f"❌ Balans yetarli emas. Narx: {money(price(tpl))} soʻm.\n"
                               "«💰 Balans» boʻlimidan hisobni toʻldiring.")
        return await c.answer()
    await state.set_state(CreateBot.token)
    await state.update_data(tpl=tpl)
    await c.message.answer("1) @BotFather → /newbot\n2) Nom va username bering\n"
                           "3) Olingan TOKENni shu yerga yuboring 👇")
    await c.answer()


@dp.message(CreateBot.token, F.text)
async def got_token(m: Message, state: FSMContext):
    token = m.text.strip()
    if not re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{30,}", token):
        return await m.answer("❌ Token formati notoʻgʻri. BotFather bergan tokenni toʻliq yuboring yoki /start.")
    if one("select 1 from bots where token=?", (token,)):
        return await m.answer("Bu bot allaqachon ulangan.")
    tb = Bot(token)
    try:
        me = await tb.get_me()
    except Exception:
        return await m.answer("❌ Token notoʻgʻri. Qayta yuboring yoki /start.")
    finally:
        await tb.session.close()
    try:
        await m.delete()  # tokenni chatdan oʻchirish
    except Exception:
        pass
    await state.update_data(token=token, username=me.username)
    await state.set_state(CreateBot.admin)
    kb = InlineKeyboardBuilder()
    kb.button(text=f"👤 Men oʻzim ({m.from_user.id})", callback_data="adm_self")
    await m.answer(f"✅ @{me.username} topildi.\n\n👤 Bu botga ADMIN boʻladigan odamning Telegram ID raqamini yuboring "
                   "(ID ni @userinfobot dan bilish mumkin). Oʻzingiz boʻlsangiz tugmani bosing.\n"
                   "⚠️ Admin botga bir marta /start bosgan boʻlishi kerak.", reply_markup=kb.as_markup())


@dp.callback_query(F.data == "adm_self", CreateBot.admin)
async def adm_self(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await finish_create(c.message, c.from_user, state, c.from_user.id)


@dp.message(CreateBot.admin, F.text)
async def adm_id(m: Message, state: FSMContext):
    if not m.text.strip().isdigit():
        return await m.answer("ID faqat raqamlardan iborat. Qayta yuboring yoki /start.")
    await finish_create(m, m.from_user, state, int(m.text.strip()))


async def finish_create(msg: Message, user, state: FSMContext, admin_id: int):
    s = await state.get_data()
    tpl, token, username = s["tpl"], s["token"], s["username"]
    uid = user.id
    if balance(uid) < price(tpl):
        await state.clear()
        return await msg.answer("❌ Balans yetarli emas.")
    if one("select 1 from bots where token=?", (token,)):
        await state.clear()
        return await msg.answer("Bu bot allaqachon ulangan.")
    sql("update users set balance=balance-? where id=?", (price(tpl), uid))
    design = {**default_design(tpl), "contact": "@" + (user.username or "admin")}
    expires = int(time.time()) + int(setting("hosting_days")) * 86400
    sql("insert into bots(token,owner,username,template,design,expires) values(?,?,?,?,?,?)",
        (token, uid, username, tpl, json.dumps(design, ensure_ascii=False), expires))
    if admin_id != uid:
        sql("insert or ignore into cadmins values(?,?)", (token, admin_id))
    seed(token, tpl)
    log(uid, user.full_name, username, tpl, "🆕 yaratildi", price(tpl))
    launch(token)
    await state.clear()
    # yangi adminni xabardor qilish
    note = ""
    try:
        cb = Bot(token)
        await cb.send_message(admin_id, "✅ Siz bu botning admini etib tayinlandingiz.\n/start bosing, soʻng «👑 Admin panel».")
        await cb.session.close()
    except Exception:
        note = f"\n⚠️ {admin_id} ga xabar yetmadi — u @{username} ga kirib /start bosishi kerak."
    await msg.answer(f"🎉 @{username} tayyor va ishlayapti!\n\n"
                     f"👤 Admin ID: {admin_id}{note}\n"
                     f"1) Botga kirib /start bosing — «👑 Admin panel» tugmasi chiqadi.\n"
                     f"2) Matn/tugmalarni shu yerda: «📂 Botlarim» → «🎨 Dizayn».\n"
                     f"3) 🌐 Hosting {fmt(expires)} gacha.",
                     reply_markup=main_menu(uid))
    await notify_admins(msg.bot, f"🆕 Yangi bot: @{username} ({tpl}) — {user.full_name}, +{money(price(tpl))} soʻm")


# ---------- Botlarim / Dizayn / Adminlar
@dp.message(F.text == "📂 Botlarim")
async def mybots(m: Message, state: FSMContext):
    await state.clear()
    rs = many("select * from bots where owner=?", (m.from_user.id,))
    if not rs:
        return await m.answer("Sizda hali bot yoʻq. «🤖 Bot yaratish» ni bosing.")
    kb = InlineKeyboardBuilder()
    for r in rs:
        on = r["active"] and r["expires"] > time.time()
        kb.button(text=f"{'🟢' if on else '🔴'} {TEMPLATES[r['template']]['name']} @{r['username']}",
                  callback_data=f"my:{r['id']}")
    kb.adjust(1)
    await m.answer("Botni tanlang:", reply_markup=kb.as_markup())


def bot_card(b) -> str:
    on = b["active"] and b["expires"] > time.time()
    return (f"🤖 @{b['username']} ({TEMPLATES[b['template']]['name']})\n{'🟢 Ishlayapti' if on else '🔴 Toʻxtagan'}\n"
            f"🌐 Hosting: {fmt(b['expires'])} gacha")


def my_bot(c: CallbackQuery, bid: int):
    return one("select * from bots where id=? and owner=?", (bid, c.from_user.id))


@dp.callback_query(F.data.startswith("my:"))
async def my_menu(c: CallbackQuery):
    b = my_bot(c, int(c.data[3:]))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    kb = InlineKeyboardBuilder()
    kb.button(text="🎨 Dizayn", callback_data=f"des:{b['id']}")
    kb.button(text="👤 Adminlar", callback_data=f"ma:{b['id']}")
    kb.button(text="⏹ Toʻxtatish" if b["active"] else "▶️ Ishga tushirish", callback_data=f"tg:{b['id']}")
    kb.button(text=f"🔁 Hosting +{setting('hosting_days')} kun — {money(setting('price_hosting'))} soʻm",
              callback_data=f"rn:{b['id']}")
    kb.button(text="⭐ Premium hosting", callback_data="prem")
    kb.adjust(2, 1, 1, 1)
    await c.message.answer(bot_card(b), reply_markup=kb.as_markup())
    await c.answer()


@dp.callback_query(F.data.startswith("tg:"))
async def my_toggle(c: CallbackQuery):
    b = my_bot(c, int(c.data[3:]))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    await c.message.answer(toggle_bot(b, c.from_user.id, c.from_user.full_name))
    await c.answer()


@dp.callback_query(F.data.startswith("rn:"))
async def my_renew(c: CallbackQuery):
    b = my_bot(c, int(c.data[3:]))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    p, days = int(setting("price_hosting")), int(setting("hosting_days"))
    if balance(c.from_user.id) < p:
        return await c.answer(f"Balans yetarli emas. Kerak: {money(p)} soʻm", show_alert=True)
    sql("update users set balance=balance-? where id=?", (p, c.from_user.id))
    new = max(b["expires"], int(time.time())) + days * 86400
    sql("update bots set expires=?, active=1, warned=0 where id=?", (new, b["id"]))
    start_bot(b["token"])
    log(c.from_user.id, c.from_user.full_name, b["username"], b["template"], "🔁 hosting uzaytirildi", p)
    await c.message.answer(f"✅ Hosting {fmt(new)} gacha uzaytirildi. Bot ishlayapti.")
    await c.answer()


@dp.callback_query(F.data.startswith("des:"))
async def des_menu(c: CallbackQuery):
    b = my_bot(c, int(c.data[4:]))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    kb = InlineKeyboardBuilder()
    for k, label in design_labels(b["template"]).items():
        kb.button(text=label, callback_data=f"dk:{b['id']}:{k}")
    kb.adjust(1)
    await c.message.answer(f"🎨 @{b['username']} dizayni. Nimani oʻzgartiramiz?", reply_markup=kb.as_markup())
    await c.answer()


@dp.callback_query(F.data.startswith("dk:"))
async def des_key(c: CallbackQuery, state: FSMContext):
    _, bid, key = c.data.split(":")
    b = my_bot(c, int(bid))
    if not b or key not in design_labels(b["template"]):
        return await c.answer("Topilmadi", show_alert=True)
    await state.set_state(DesignEdit.value)
    await state.update_data(token=b["token"], key=key)
    await c.message.answer(f"Hozirgi:\n{get_design(b['token']).get(key, '—')}\n\nYangi matnni yuboring (emoji mumkin):")
    await c.answer()


@dp.message(DesignEdit.value, F.text)
async def des_save(m: Message, state: FSMContext):
    s = await state.get_data()
    d = get_design(s["token"])
    d[s["key"]] = m.text
    save_design(s["token"], d)
    bb = one("select * from bots where token=?", (s["token"],))
    log(m.from_user.id, m.from_user.full_name, bb["username"], bb["template"],
        "🎨 dizayn: " + design_labels(bb["template"])[s["key"]])
    await state.clear()
    await m.answer("✅ Saqlandi! Bot darhol yangi dizaynda ishlaydi (botda /start bosib koʻring).")


@dp.callback_query(F.data.startswith("ma:"))
async def my_admins(c: CallbackQuery):
    b = my_bot(c, int(c.data[3:]))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    kb = InlineKeyboardBuilder()
    for r in many("select uid from cadmins where token=?", (b["token"],)):
        kb.button(text=f"🗑 {r['uid']}", callback_data=f"mad:{b['id']}:{r['uid']}")
    kb.button(text="➕ Admin qoʻshish (ID)", callback_data=f"maa:{b['id']}")
    kb.adjust(1)
    await c.message.answer(f"👤 @{b['username']} adminlari.\nEgasi: {b['owner']}\nQoʻshimcha adminlar (🗑 — olib tashlash):",
                           reply_markup=kb.as_markup())
    await c.answer()


@dp.callback_query(F.data.startswith("maa:"))
async def my_admin_add(c: CallbackQuery, state: FSMContext):
    b = my_bot(c, int(c.data[4:]))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    await state.set_state(MyAdm.uid)
    await state.update_data(bid=b["id"])
    await c.message.answer("Yangi admin Telegram ID raqamini yuboring:")
    await c.answer()


@dp.message(MyAdm.uid, F.text)
async def my_admin_save(m: Message, state: FSMContext):
    if not m.text.strip().isdigit():
        return await m.answer("Faqat ID raqam yuboring.")
    bid = (await state.get_data())["bid"]
    b = one("select * from bots where id=? and owner=?", (bid, m.from_user.id))
    await state.clear()
    if not b:
        return
    uid = int(m.text)
    sql("insert or ignore into cadmins values(?,?)", (b["token"], uid))
    note = ""
    try:
        cb = Bot(b["token"])
        await cb.send_message(uid, "✅ Siz bu botning admini etib tayinlandingiz. /start bosing.")
        await cb.session.close()
    except Exception:
        note = "\n⚠️ Unga xabar yetmadi — botga /start bosishini ayting."
    await m.answer(f"✅ Admin qoʻshildi: {uid}{note}")


@dp.callback_query(F.data.startswith("mad:"))
async def my_admin_del(c: CallbackQuery):
    _, bid, uid = c.data.split(":")
    b = my_bot(c, int(bid))
    if b:
        sql("delete from cadmins where token=? and uid=?", (b["token"], int(uid)))
        await c.message.answer("🗑 Admin olib tashlandi.")
    await c.answer()


# ---------- Balans / toʻldirish
@dp.message(F.text == "💰 Balans")
async def bal(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Balansni toʻldirish", callback_data="topup")
    await m.answer(f"💰 Balansingiz: {money(balance(m.from_user.id))} soʻm", reply_markup=kb.as_markup())


@dp.callback_query(F.data == "topup")
async def topup(c: CallbackQuery, state: FSMContext):
    await state.set_state(Topup.amount)
    await c.message.answer("Qancha summa toʻldirmoqchisiz? (soʻmda, raqam bilan)")
    await c.answer()


@dp.message(Topup.amount, F.text)
async def topup_amount(m: Message, state: FSMContext):
    if not m.text.strip().isdigit() or int(m.text) < 1000:
        return await m.answer("Summani raqam bilan yozing (kamida 1000).")
    await state.update_data(amount=int(m.text))
    await state.set_state(Topup.receipt)
    await m.answer(f"{setting('card')}\n\nSumma: {money(m.text)} soʻm\nToʻlov chekini (rasm) yuboring 👇")


@dp.message(Topup.receipt, F.photo)
async def topup_receipt(m: Message, state: FSMContext):
    amount = (await state.get_data())["amount"]
    pid = sql("insert into payments(uid,amount,status) values(?,?,'pending')", (m.from_user.id, amount)).lastrowid
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Tasdiqlash", callback_data=f"pay:ok:{pid}")
    kb.button(text="❌ Rad etish", callback_data=f"pay:no:{pid}")
    for a in ADMINS:
        try:
            await m.bot.send_photo(a, m.photo[-1].file_id, reply_markup=kb.as_markup(),
                                   caption=f"💰 Toʻlov #{pid}\n👤 {m.from_user.full_name} ({m.from_user.id})\n"
                                           f"💵 {money(amount)} soʻm")
        except Exception:
            pass
    await state.clear()
    await m.answer("✅ Chek yuborildi. Admin tasdiqlagach balans toʻldiriladi.")


@dp.message(Topup.receipt)
async def topup_receipt_bad(m: Message):
    await m.answer("Iltimos, chekni rasm sifatida yuboring (yoki /start).")


@dp.callback_query(F.data.startswith("pay:"))
async def pay_decide(c: CallbackQuery):
    if c.from_user.id not in ADMINS:
        return await c.answer("Ruxsat yoʻq", show_alert=True)
    _, act, pid = c.data.split(":")
    p = one("select * from payments where id=?", (int(pid),))
    if not p or p["status"] != "pending":
        return await c.answer("Allaqachon koʻrilgan")
    if act == "ok":
        sql("update payments set status='ok' where id=?", (p["id"],))
        sql("update users set balance=balance+? where id=?", (p["amount"], p["uid"]))
        msg = f"✅ Balansingiz {money(p['amount'])} soʻmga toʻldirildi."
    else:
        sql("update payments set status='no' where id=?", (p["id"],))
        msg = "❌ Toʻlov rad etildi. Admin bilan bogʻlaning."
    try:
        await c.bot.send_message(p["uid"], msg)
    except Exception:
        pass
    await c.message.edit_caption(caption=c.message.caption + ("\n\n✅ TASDIQLANDI" if act == "ok" else "\n\n❌ RAD ETILDI"))
    await c.answer()


# ---------- Premium hosting
def premium_view():
    kb = InlineKeyboardBuilder()
    kb.button(text="💬 Adminga murojaat qilish", callback_data="prem_contact")
    ac = setting("admin_contact").strip()
    if re.fullmatch(r"@[A-Za-z0-9_]{4,32}", ac):
        kb.button(text=f"📞 {ac}", url=f"https://t.me/{ac[1:]}")
    kb.adjust(1)
    return setting("premium_text"), kb.as_markup()


@dp.message(F.text == "⭐ Premium hosting")
async def premium_msg(m: Message, state: FSMContext):
    await state.clear()
    text, kb = premium_view()
    await m.answer(text, reply_markup=kb)


@dp.callback_query(F.data == "prem")
async def premium_cb(c: CallbackQuery):
    text, kb = premium_view()
    await c.message.answer(text, reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data == "prem_contact")
async def premium_contact(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(Contact.msg)
    await state.update_data(topic="⭐ Premium hosting soʻrovi")
    await c.message.answer("✍️ Premium hosting boʻyicha xabaringizni yozing, adminga yetkazaman.")
    await c.answer()


# ---------- Adminga murojaat
@dp.message(F.text == "💬 Admin bilan bogʻlanish")
async def contact(m: Message, state: FSMContext):
    await state.clear()
    await state.set_state(Contact.msg)
    await m.answer(f"✍️ Xabaringizni yozing, adminga yetkazaman.\n(Toʻgʻridan-toʻgʻri: {setting('admin_contact')})")


@dp.message(Contact.msg)
async def contact_send(m: Message, state: FSMContext):
    topic = (await state.get_data()).get("topic", "📩 Xabar")
    kb = InlineKeyboardBuilder()
    kb.button(text="↩️ Javob berish", callback_data=f"rp:{m.from_user.id}")
    for a in ADMINS:
        try:
            await m.bot.send_message(a, f"{topic}\n👤 {m.from_user.full_name} (@{m.from_user.username}, {m.from_user.id}):")
            await m.copy_to(a, reply_markup=kb.as_markup())
        except Exception:
            pass
    await state.clear()
    await m.answer("✅ Xabaringiz adminga yuborildi.")


@dp.callback_query(F.data.startswith("rp:"))
async def reply_cb(c: CallbackQuery, state: FSMContext):
    if c.from_user.id not in ADMINS:
        return await c.answer()
    await state.set_state(AdminReply.text)
    await state.update_data(uid=int(c.data[3:]))
    await c.message.answer("Javob matnini yozing:")
    await c.answer()


@dp.message(AdminReply.text)
async def reply_send(m: Message, state: FSMContext):
    uid = (await state.get_data())["uid"]
    await state.clear()
    try:
        await m.bot.send_message(uid, "💬 Admin javobi:")
        await m.copy_to(uid)
        await m.answer("✅ Yuborildi.")
    except Exception:
        await m.answer("❌ Yuborib boʻlmadi.")


# ============================================================ ADMIN PANEL
def admin_kb():
    kb = InlineKeyboardBuilder()
    for text, cb in [("💵 Bot narxlari", "adm:prices"), ("💳 Rekvizit (karta)", "adm:card"),
                     ("📞 Admin aloqa", "adm:contact"), ("📊 Statistika", "adm:stat"),
                     ("📢 Xabar yuborish", "adm:bc"), ("➕ Balans qoʻshish", "adm:bal"),
                     ("🤖 Botlar roʻyxati", "adm:bots"),
                     ("📜 Loyihalar tarixi", "adm:hist"), ("⭐ Premium matni", "adm:premium")]:
        kb.button(text=text, callback_data=cb)
    kb.adjust(2)
    return kb.as_markup()


@dp.message(F.text == "👑 Admin panel")
async def admin_panel(m: Message, state: FSMContext):
    await state.clear()
    if m.from_user.id in ADMINS:
        await m.answer("👑 Admin panel", reply_markup=admin_kb())


@dp.callback_query(F.data.startswith("adm:"))
async def adm(c: CallbackQuery, state: FSMContext):
    if c.from_user.id not in ADMINS:
        return await c.answer("Ruxsat yoʻq", show_alert=True)
    act = c.data[4:]
    if act == "prices":
        kb = InlineKeyboardBuilder()
        for k, t in TEMPLATES.items():
            kb.button(text=f"{t['name']}: {money(price(k))}", callback_data=f"ae:price_{k}")
        kb.button(text=f"🌐 Hosting narxi: {money(setting('price_hosting'))}", callback_data="ae:price_hosting")
        kb.button(text=f"🗓 Hosting muddati: {setting('hosting_days')} kun", callback_data="ae:hosting_days")
        kb.adjust(1)
        await c.message.answer("Qaysi narxni oʻzgartiramiz?", reply_markup=kb.as_markup())
    elif act in ("card", "contact", "premium"):
        key = {"card": "card", "contact": "admin_contact", "premium": "premium_text"}[act]
        await state.set_state(AdminEdit.value)
        await state.update_data(key=key)
        await c.message.answer(f"Hozirgi: {setting(key)}\n\nYangi qiymatni yuboring:")
    elif act == "stat":
        u = one("select count(*) c from users")["c"]
        b = one("select count(*) c from bots")["c"]
        act_b = one("select count(*) c from bots where active=1 and expires>?", (int(time.time()),))["c"]
        inc = one("select coalesce(sum(amount),0) s from payments where status='ok'")["s"]
        await c.message.answer(f"👥 Foydalanuvchilar: {u}\n🤖 Botlar: {b} (faol: {act_b})\n"
                               f"💰 Tasdiqlangan toʻlovlar: {money(inc)} soʻm")
    elif act == "bc":
        await state.set_state(AdminBC.text)
        await c.message.answer("Barcha foydalanuvchilarga yuboriladigan xabarni yozing:")
    elif act == "bal":
        await state.set_state(AdminBal.data)
        await c.message.answer("Format: user_id summa  (masalan: 123456 50000; ayirish uchun minus)")
    elif act == "bots":
        rs = many("select * from bots order by id desc limit 40")
        kb = InlineKeyboardBuilder()
        now = time.time()
        for r in rs:
            on = r["active"] and r["expires"] > now
            kb.button(text=f"{'🟢' if on else '🔴'} @{r['username']} ({r['template']})", callback_data=f"ab:{r['id']}")
        kb.adjust(1)
        await c.message.answer("Botni tanlang:" if rs else "Botlar yoʻq.", reply_markup=kb.as_markup())
    elif act == "hist":
        text, kb = hist_page(0)
        await c.message.answer(text, reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data.startswith("ae:"))
async def admin_edit_price(c: CallbackQuery, state: FSMContext):
    if c.from_user.id not in ADMINS:
        return await c.answer()
    key = c.data[3:]
    await state.set_state(AdminEdit.value)
    await state.update_data(key=key)
    unit = "kun" if key == "hosting_days" else "soʻm"
    await c.message.answer(f"Hozirgi: {money(setting(key))} {unit}\nYangi qiymatni yuboring (raqam):")
    await c.answer()


@dp.message(AdminEdit.value, F.text)
async def admin_edit_save(m: Message, state: FSMContext):
    if m.from_user.id not in ADMINS:
        return
    key = (await state.get_data())["key"]
    if (key.startswith("price_") or key == "hosting_days") and not m.text.strip().isdigit():
        return await m.answer("Faqat raqam yuboring.")
    sql("insert or replace into setting values(?,?)", (key, m.text.strip() if key.startswith("price_") or key == "hosting_days" else m.text))
    await state.clear()
    await m.answer("✅ Saqlandi.", reply_markup=admin_kb())


@dp.message(AdminBC.text)
async def admin_bc(m: Message, state: FSMContext):
    if m.from_user.id not in ADMINS:
        return
    await state.clear()
    n = 0
    for r in many("select id from users"):
        try:
            await m.copy_to(r["id"])
            n += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await m.answer(f"📢 {n} ta foydalanuvchiga yuborildi.")


@dp.message(AdminBal.data, F.text)
async def admin_bal(m: Message, state: FSMContext):
    if m.from_user.id not in ADMINS:
        return
    try:
        uid, amount = m.text.split()
        if not one("select 1 from users where id=?", (int(uid),)):
            return await m.answer("Bunday foydalanuvchi topilmadi (u botga /start bosishi kerak).")
        sql("update users set balance=balance+? where id=?", (int(amount), int(uid)))
        await state.clear()
        await m.answer(f"✅ Yangi balans: {money(balance(int(uid)))} soʻm")
    except Exception:
        await m.answer("Format: user_id summa")


@dp.callback_query(F.data.startswith("adel:"))
async def admin_del_bot(c: CallbackQuery):
    if c.from_user.id not in ADMINS:
        return await c.answer()
    b = one("select * from bots where id=?", (int(c.data[5:]),))
    if b:
        delete_bot_full(b)
        log(c.from_user.id, "ADMIN", b["username"], b["template"], "🗑 admin oʻchirdi")
        await c.message.answer(f"🗑 @{b['username']} oʻchirildi.")
    await c.answer()


def hist_page(page: int):
    per = 8
    total = one("select count(*) c from history")["c"]
    rs = many("select * from history order by id desc limit ? offset ?", (per, page * per))
    if not rs:
        return "📜 Tarix hozircha boʻsh.", None
    lines = []
    for r in rs:
        line = f"{fmt(r['ts'])}\n{r['event']} — @{r['bot']} ({r['tpl']})\n👤 {r['uname'] or r['uid']}"
        if r["amount"]:
            line += f" • {money(r['amount'])} soʻm"
        lines.append(line)
    pages = (total + per - 1) // per
    kb = InlineKeyboardBuilder()
    if page > 0:
        kb.button(text="⬅️ Yangiroq", callback_data=f"hp:{page - 1}")
    if page + 1 < pages:
        kb.button(text="Eskiroq ➡️", callback_data=f"hp:{page + 1}")
    return f"📜 Loyihalar tarixi ({page + 1}/{pages})\n\n" + "\n\n".join(lines), kb.as_markup()


@dp.callback_query(F.data.startswith("hp:"))
async def hist_cb(c: CallbackQuery):
    if c.from_user.id not in ADMINS:
        return await c.answer("Ruxsat yoʻq", show_alert=True)
    text, kb = hist_page(int(c.data[3:]))
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data.startswith("ab:"))
async def admin_bot(c: CallbackQuery):
    if c.from_user.id not in ADMINS:
        return await c.answer("Ruxsat yoʻq", show_alert=True)
    b = one("select * from bots where id=?", (int(c.data[3:]),))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    kb = InlineKeyboardBuilder()
    kb.button(text="⏯ Toʻxtatish / yoqish", callback_data=f"atg:{b['id']}")
    kb.button(text=f"🎁 +{setting('hosting_days')} kun (bepul)", callback_data=f"aex:{b['id']}")
    kb.button(text="🗑 Oʻchirish", callback_data=f"adel:{b['id']}")
    kb.adjust(1)
    adms = [str(r["uid"]) for r in many("select uid from cadmins where token=?", (b["token"],))]
    await c.message.answer(bot_card(b) + f"\n👤 Egasi ID: {b['owner']}\n🛡 Adminlar: {', '.join(adms) or '—'}",
                           reply_markup=kb.as_markup())
    await c.answer()


@dp.callback_query(F.data.startswith("atg:"))
async def admin_toggle(c: CallbackQuery):
    if c.from_user.id not in ADMINS:
        return await c.answer("Ruxsat yoʻq", show_alert=True)
    b = one("select * from bots where id=?", (int(c.data[4:]),))
    if b:
        await c.message.answer(toggle_bot(b, c.from_user.id, "ADMIN"))
    await c.answer()


@dp.callback_query(F.data.startswith("aex:"))
async def admin_extend(c: CallbackQuery):
    if c.from_user.id not in ADMINS:
        return await c.answer("Ruxsat yoʻq", show_alert=True)
    b = one("select * from bots where id=?", (int(c.data[4:]),))
    if not b:
        return await c.answer("Topilmadi", show_alert=True)
    new = max(b["expires"], int(time.time())) + int(setting("hosting_days")) * 86400
    sql("update bots set expires=?, active=1, warned=0 where id=?", (new, b["id"]))
    start_bot(b["token"])
    log(c.from_user.id, "ADMIN", b["username"], b["template"], "🎁 admin hostingni uzaytirdi")
    await c.message.answer(f"✅ @{b['username']} hosting: {fmt(new)} gacha.")
    await c.answer()


# ============================================================ FON VAZIFALARI
async def watchdog(bot: Bot):
    """Hosting muddati tugagan botlarni toʻxtatadi, tugashiga 1 kun qolganda ogohlantiradi."""
    while True:
        try:
            now = int(time.time())
            for b in many("select * from bots where active=1"):
                left = b["expires"] - now
                if left <= 0:
                    stop_bot(b["token"])
                    sql("update bots set active=0 where id=?", (b["id"],))
                    log(b["owner"], "", b["username"], b["template"], "⌛ hosting muddati tugadi")
                    msg = (f"⌛ @{b['username']} hosting muddati tugadi, bot toʻxtatildi.\n"
                           "«📂 Botlarim» → botni tanlang → «🔁 Hosting uzaytirish».")
                elif left < 86400 and not b["warned"]:
                    sql("update bots set warned=1 where id=?", (b["id"],))
                    msg = f"⚠️ @{b['username']} hosting muddati 24 soatdan kam qoldi. Uzaytirishni unutmang."
                else:
                    continue
                try:
                    await bot.send_message(b["owner"], msg)
                except Exception:
                    pass
        except Exception as e:
            logging.error("watchdog xatosi: %s", e)
        await asyncio.sleep(600)


BACKUP_EVERY = 1800


def make_backup_bytes() -> bytes:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "botforge.db")
        dst = sqlite3.connect(path)
        db.backup(dst)
        dst.close()
        with open(path, "rb") as f:
            return f.read()


async def backup_loop(bot: Bot):
    """Baza oʻzgargan boʻlsa, har 30 daqiqada adminga zaxira faylini yuboradi."""
    last = db.total_changes
    while True:
        await asyncio.sleep(BACKUP_EVERY)
        try:
            if db.total_changes == last:
                continue
            data = make_backup_bytes()
            last = db.total_changes
            u = one("select count(*) c from users")["c"]
            b = one("select count(*) c from bots")["c"]
            for a in ADMINS:
                await bot.send_document(
                    a, BufferedInputFile(data, filename="botforge-backup.db"),
                    caption=f"💾 Zaxira {fmt(time.time())}\n👥 {u} ta foydalanuvchi, 🤖 {b} ta bot\n"
                            "⚠️ Faylda bot tokenlari bor — begonalarga bermang.\n"
                            "Tiklash: shu faylni botga «/restore» izohi bilan yuboring.")
        except Exception as e:
            logging.error("backup xatosi: %s", e)


@dp.message(F.document)
async def restore_db(m: Message):
    """Admin: zaxira faylini «/restore» izohi bilan yuborsa, baza tiklanadi."""
    if m.from_user.id not in ADMINS or not (m.caption or "").startswith("/restore"):
        return
    if (m.document.file_size or 0) > 20 * 1024 * 1024:
        return await m.answer("❌ Fayl juda katta.")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "in.db")
        await m.bot.download(m.document, destination=path)
        try:
            src = sqlite3.connect(path)
            src.execute("select count(*) from bots").fetchone()
            for t in list(tasks):
                stop_bot(t)
            src.backup(db)
            src.close()
            init_db()  # eski zaxira boʻlsa — yangi ustunlar/jadvallarni qoʻshish
        except Exception as e:
            return await m.answer(f"❌ Fayl yaroqsiz: {e}")
    for r in many("select token from bots where active=1 and expires>?", (int(time.time()),)):
        start_bot(r["token"])
    await m.answer("✅ Baza tiklandi, faol botlar qayta ishga tushirildi.")


async def keepalive_loop():
    """Render bepul tarifida uxlab qolmasligi uchun oʻz sahifasiga ping."""
    url = os.getenv("RENDER_EXTERNAL_URL")
    if not url:
        return
    import aiohttp
    while True:
        await asyncio.sleep(600)
        try:
            async with aiohttp.ClientSession() as ses:
                await ses.get(url, timeout=aiohttp.ClientTimeout(total=20))
        except Exception:
            pass


async def health_server():
    """Render 'Web Service' port kutadi: kichik HTTP server."""
    from aiohttp import web

    async def root(r):
        return web.Response(text="BotForge ishlayapti ✅")

    app = web.Application()
    app.router.add_get("/", root)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "10000"))).start()


async def main():
    logging.basicConfig(level=logging.INFO)
    if not MAIN_TOKEN or not ADMINS:
        raise SystemExit("BOT_TOKEN va ADMIN_IDS muhit oʻzgaruvchilarini kiriting!")
    if os.getenv("PORT"):
        await health_server()
    now = int(time.time())
    for r in many("select token from bots where active=1 and expires>?", (now,)):
        launch(r["token"])
    main_bot = Bot(MAIN_TOKEN)
    bg = [asyncio.create_task(watchdog(main_bot)), asyncio.create_task(backup_loop(main_bot)),
          asyncio.create_task(keepalive_loop()), asyncio.create_task(media.scheduler_loop())]
    await dp.start_polling(main_bot)


if __name__ == "__main__":
    asyncio.run(main())
