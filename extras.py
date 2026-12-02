"""
extras.py — Mock test va Video yaratuvchi botlari.
"""
import asyncio
import json
import os
import random
import re
import shutil
import tempfile
import time

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup,
                           Message)

from core import Ctx, cget, fmt, many, one, quota, show, spend, sql

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
except ImportError:  # Pillow oʻrnatilmagan boʻlsa faqat video shablon ishlamaydi
    Image = None


def B(text, cb=None, url=None):
    return InlineKeyboardButton(text=text, callback_data=cb, url=url)


def M(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ============================================================ MOCK TEST
LET = "ABCDEF"


def parse_questions(text: str):
    """Savollar matnini tahlil qiladi. -> (savollar[(q, opts, ans_idx)], xatolar[str])"""
    out, errs = [], []
    for n, block in enumerate(re.split(r"\n\s*\n", text.strip()), 1):
        lines = [x.strip() for x in block.strip().splitlines() if x.strip()]
        if len(lines) < 3:
            errs.append(f"{n}-blok: savol va kamida 2 ta variant kerak")
            continue
        q = re.sub(r"^\d+[\.\)]\s*", "", lines[0])
        opts, ans = [], []
        for ln in lines[1:]:
            m = re.match(r"^\(?([A-Fa-f1-6])[\)\.\:]\s*(.+)$", ln)
            if not m:
                errs.append(f"{n}-blok: «{ln[:25]}» variant formatida emas")
                break
            o = m.group(2).strip()
            if o.endswith(("*", "+")) or o.startswith("✅"):
                ans.append(len(opts))
                o = o.strip("*+✅ ").strip()
            opts.append(o)
        else:
            if not 2 <= len(opts) <= 6:
                errs.append(f"{n}-blok: variantlar 2 dan 6 gacha boʻlishi kerak")
            elif len(ans) != 1:
                errs.append(f"{n}-blok: toʻgʻri javobni bitta variantga * qoʻying")
            else:
                out.append((q, opts, ans[0]))
    return out, errs


class TAdd(StatesGroup):
    cname = State()
    cmin = State()
    qs = State()
    cmin_edit = State()


def reg_test(dp, C: Ctx, A):
    token = C.token
    C.settings.append(("test_pass", "✅ Oʻtish foizi", "60", "int"))

    # ---------------- foydalanuvchi ----------------
    async def a_start(m: Message, state: FSMContext):
        cats = many("select c.*, (select count(*) from quiz_q q where q.cat=c.id) n from quiz_cat c where c.token=?", (token,))
        cats = [c for c in cats if c["n"] > 0]
        if not cats:
            return await m.answer("Hozircha testlar yoʻq.")
        await m.answer("📚 Fanni tanlang:", reply_markup=M(
            [[B(f"{c['name']} ({c['n']} ta savol{', ' + str(c['minutes']) + ' daq' if c['minutes'] else ''})", f"tc:{c['id']}")]
             for c in cats]))

    @dp.callback_query(F.data.startswith("tc:"))
    async def tc(c: CallbackQuery):
        cid = int(c.data[3:])
        n = one("select count(*) c from quiz_q where cat=? and token=?", (cid, token))["c"]
        opts = sorted({x for x in (5, 10, 20, 40) if x < n} | {n})
        await show(c, "Nechta savol?", M([[B(f"{x} ta" + (" (hammasi)" if x == n else ""), f"tn:{cid}:{x}") for x in opts]]))
        await c.answer()

    @dp.callback_query(F.data.startswith("tn:"))
    async def tn(c: CallbackQuery):
        _, cid, n = c.data.split(":")
        await show(c, "Rejimni tanlang:", M([[B("📖 Mashq (har savoldan keyin javob)", f"tg:{cid}:{n}:p")],
                                             [B("🎓 Imtihon (natija oxirida)", f"tg:{cid}:{n}:e")]]))
        await c.answer()

    @dp.callback_query(F.data.startswith("tg:"))
    async def tg(c: CallbackQuery, state: FSMContext):
        _, cid, n, mode = c.data.split(":")
        cat = one("select * from quiz_cat where id=? and token=?", (int(cid), token))
        qs = many("select id, opts from quiz_q where cat=? and token=?", (int(cid), token))
        if not cat or not qs:
            return await c.answer("Savollar topilmadi", show_alert=True)
        qs = random.sample(list(qs), min(int(n), len(qs)))
        sess = []
        for q in qs:
            perm = list(range(len(json.loads(q["opts"]))))
            random.shuffle(perm)
            sess.append([q["id"], perm])
        await state.clear()
        await state.update_data(t_qs=sess, t_i=0, t_score=0, t_wrong=[], t_start=int(time.time()), t_cat=int(cid),
                                t_mode=mode, t_min=cat["minutes"], t_done=False)
        await c.answer()
        await render(c, state)

    async def qtext(s, i, mark=None):
        qid, perm = s["t_qs"][i]
        q = one("select * from quiz_q where id=?", (qid,))
        opts = json.loads(q["opts"])
        head = f"❓ {i + 1}/{len(s['t_qs'])}"
        if s["t_min"]:
            left = max(s["t_start"] + s["t_min"] * 60 - int(time.time()), 0)
            head += f"   ⏱ {left // 60}:{left % 60:02d} qoldi (boshida)"
        lines = [head, "", q["q"], ""]
        for k, p in enumerate(perm):
            pre = ""
            if mark:
                pre = "✅ " if k == mark["right"] else ("❌ " if k == mark["pick"] else "▫️ ")
            lines.append(f"{pre}{LET[k]}) {opts[p]}")
        return "\n".join(lines), len(perm)

    async def render(c: CallbackQuery, state: FSMContext):
        s = await state.get_data()
        i = s["t_i"]
        txt, n = await qtext(s, i)
        kb = M([[B(LET[k], f"ta:{i}:{k}") for k in range(n)]])
        await show(c, txt, kb)

    @dp.callback_query(F.data.startswith("ta:"))
    async def ta(c: CallbackQuery, state: FSMContext):
        s = await state.get_data()
        if "t_qs" not in s:
            return await c.answer("Test yakunlangan. Yangisini boshlang.", show_alert=True)
        _, i, k = c.data.split(":")
        i, k = int(i), int(k)
        if i != s["t_i"] or s["t_done"]:
            return await c.answer("Bu savolga javob berilgan.")
        if s["t_min"] and time.time() - s["t_start"] > s["t_min"] * 60 + 5:
            await c.answer("⏱ Vaqt tugadi!", show_alert=True)
            return await finish(c, state, timeout=True)
        qid, perm = s["t_qs"][i]
        q = one("select * from quiz_q where id=?", (qid,))
        right = perm.index(q["ans"])
        ok = k == right
        score = s["t_score"] + (1 if ok else 0)
        wrong = s["t_wrong"] + ([[i, qid, perm[k]]] if not ok else [])
        last = i + 1 >= len(s["t_qs"])
        if s["t_mode"] == "p":
            await state.update_data(t_score=score, t_wrong=wrong, t_done=True)
            txt, _ = await qtext(s, i, {"right": right, "pick": k})
            txt += "\n\n" + ("✅ Toʻgʻri!" if ok else "❌ Notoʻgʻri.")
            await show(c, txt, M([[B("🏁 Natijani koʻrish" if last else "➡️ Keyingisi", f"tx:{i}")]]))
            return await c.answer()
        await state.update_data(t_score=score, t_wrong=wrong, t_i=i + 1)
        await c.answer()
        if last:
            return await finish(c, state)
        await render(c, state)

    @dp.callback_query(F.data.startswith("tx:"))
    async def tx(c: CallbackQuery, state: FSMContext):
        s = await state.get_data()
        if "t_qs" not in s or int(c.data[3:]) != s["t_i"] or not s["t_done"]:
            return await c.answer()
        await state.update_data(t_i=s["t_i"] + 1, t_done=False)
        await c.answer()
        if s["t_i"] + 1 >= len(s["t_qs"]):
            return await finish(c, state)
        await render(c, state)

    async def finish(c: CallbackQuery, state: FSMContext, timeout=False):
        s = await state.get_data()
        total, score = len(s["t_qs"]), s["t_score"]
        pct = round(score * 100 / total)
        need = int(cget(token, "test_pass", "60") or 60)
        cat = one("select name from quiz_cat where id=?", (s["t_cat"],))
        sql("insert into quiz_res(token,uid,name,cat,score,total,ts) values(?,?,?,?,?,?,?)",
            (token, c.from_user.id, c.from_user.full_name, s["t_cat"], score, total, int(time.time())))
        lines = [("⏱ Vaqt tugadi!\n\n" if timeout else "") + f"🏁 Test yakunlandi — {cat['name'] if cat else ''}",
                 f"✅ Toʻgʻri: {score}/{total}  ({pct}%)",
                 "🎉 Oʻtdingiz!" if pct >= need else f"😕 Oʻtish uchun {need}% kerak edi."]
        if s["t_wrong"]:
            lines.append("\n❌ Xatolar:")
            for i, qid, pick in s["t_wrong"][:10]:
                q = one("select * from quiz_q where id=?", (qid,))
                o = json.loads(q["opts"])
                lines.append(f"{i + 1}) {q['q'][:60]}\n   Toʻgʻri: {o[q['ans']]}")
        await state.clear()
        await show(c, "\n".join(lines))

    async def a_top(m: Message, state):
        rs = many("select name, sum(score) s, count(*) n, round(avg(score*100.0/total)) p from quiz_res "
                  "where token=? group by uid order by s desc limit 10", (token,))
        medals = ["🥇", "🥈", "🥉"]
        await m.answer("🏆 Reyting (jami toʻgʻri javoblar):\n\n" + ("\n".join(
            f"{medals[i] if i < 3 else str(i + 1) + '.'} {r['name']} — {r['s']} ({r['n']} ta test, oʻrtacha {int(r['p'])}%)"
            for i, r in enumerate(rs)) or "Hali natijalar yoʻq."))

    async def a_my(m: Message, state):
        rs = many("select r.*, c.name cn from quiz_res r left join quiz_cat c on c.id=r.cat where r.token=? and r.uid=? "
                  "order by r.id desc limit 10", (token, m.from_user.id))
        await m.answer("📊 Soʻnggi natijalaringiz:\n\n" + ("\n".join(
            f"{fmt(r['ts'])} — {r['cn'] or ''}: {r['score']}/{r['total']} ({round(r['score'] * 100 / r['total'])}%)"
            for r in rs) or "Hali test topshirmagansiz."))

    C.actions.update({"b_start": a_start, "b_top": a_top, "b_my": a_my})

    def stats():
        q = one("select count(*) c from quiz_q where token=?", (token,))["c"]
        r = one("select count(*) c, coalesce(round(avg(score*100.0/total)),0) p from quiz_res where token=?", (token,))
        return f"❓ Savollar: {q}\n📝 Topshirilgan testlar: {r['c']}\n📈 Oʻrtacha natija: {int(r['p'])}%"

    C.stats_extra = stats

    # ---------------- admin: fanlar ----------------
    async def sec_cats(c: CallbackQuery, state):
        cats = many("select c.*, (select count(*) from quiz_q q where q.cat=c.id) n from quiz_cat c where c.token=?", (token,))
        rows = [[B(f"{x['name']} — {x['n']} ta", f"qcv:{x['id']}")] for x in cats]
        rows += [[B("➕ Fan qoʻshish", "qca")], [B("⬅️ Panel", "ad:home")]]
        await show(c, "📂 Fanlar (kategoriyalar):", M(rows))

    @dp.callback_query(F.data == "qca", A)
    async def qca(c: CallbackQuery, state: FSMContext):
        await state.set_state(TAdd.cname)
        await c.message.answer("📝 Fan nomini yuboring (masalan: Ingliz tili — A2):")
        await c.answer()

    @dp.message(TAdd.cname, A, F.text)
    async def qca_name(m: Message, state: FSMContext):
        await state.update_data(name=m.text.strip()[:60])
        await state.set_state(TAdd.cmin)
        await m.answer("⏱ Test vaqti necha daqiqa? (0 — cheklovsiz)")

    @dp.message(TAdd.cmin, A, F.text)
    async def qca_min(m: Message, state: FSMContext):
        if not m.text.strip().isdigit():
            return await m.answer("Faqat raqam yuboring.")
        name = (await state.get_data())["name"]
        cid = sql("insert into quiz_cat(token,name,minutes) values(?,?,?)", (token, name, int(m.text))).lastrowid
        await state.clear()
        await m.answer("✅ Fan qoʻshildi. Endi savollarni qoʻshing.", reply_markup=M([[B("➕ Savol qoʻshish", f"qa:{cid}")],
                                                                                      [B("⬅️ Panel", "ad:home")]]))

    @dp.callback_query(F.data.startswith("qcv:"), A)
    async def qcv(c: CallbackQuery):
        cid = int(c.data[4:])
        x = one("select * from quiz_cat where id=? and token=?", (cid, token))
        if not x:
            return await c.answer("Topilmadi", show_alert=True)
        n = one("select count(*) c from quiz_q where cat=?", (cid,))["c"]
        await show(c, f"📂 {x['name']}\n❓ Savollar: {n}\n⏱ Vaqt: {x['minutes'] or 'cheklovsiz'} daq",
                   M([[B("➕ Savol qoʻshish", f"qa:{cid}"), B("📋 Savollar", f"ql:{cid}:0")],
                      [B("⏱ Vaqtni oʻzgartirish", f"qct:{cid}"), B("🗑 Fanni oʻchirish", f"qcd:{cid}")],
                      [B("⬅️ Orqaga", "ad:tcat")]]))
        await c.answer()

    @dp.callback_query(F.data.startswith("qct:"), A)
    async def qct(c: CallbackQuery, state: FSMContext):
        await state.set_state(TAdd.cmin_edit)
        await state.update_data(cid=int(c.data[4:]))
        await c.message.answer("Yangi vaqt (daqiqada, 0 — cheklovsiz):")
        await c.answer()

    @dp.message(TAdd.cmin_edit, A, F.text)
    async def qct_save(m: Message, state: FSMContext):
        if not m.text.strip().isdigit():
            return await m.answer("Faqat raqam.")
        cid = (await state.get_data())["cid"]
        sql("update quiz_cat set minutes=? where id=? and token=?", (int(m.text), cid, token))
        await state.clear()
        await m.answer("✅ Saqlandi.", reply_markup=M([[B("⬅️ Orqaga", f"qcv:{cid}")]]))

    @dp.callback_query(F.data.startswith("qcd:"), A)
    async def qcd(c: CallbackQuery):
        cid = int(c.data[4:])
        sql("delete from quiz_q where cat=? and token=?", (cid, token))
        sql("delete from quiz_cat where id=? and token=?", (cid, token))
        await c.answer("🗑 Oʻchirildi")
        await show(c, "🗑 Fan va uning savollari oʻchirildi.", M([[B("⬅️ Fanlar", "ad:tcat")]]))

    # ---------------- admin: savol qoʻshish ----------------
    FORMAT_HELP = ("Savollarni shu formatda yuboring (bir nechtasini boʻsh qator bilan ajrating):\n\n"
                   "2 + 2 = ?\nA) 3\nB) 4*\nC) 5\nD) 6\n\n"
                   "✳️ Toʻgʻri javob oxiriga * qoʻyiladi.\n"
                   "Yoki Telegramning «Viktorina» (Quiz) soʻrovnomasini yuboring — u ham qabul qilinadi.\n\n"
                   "Tugatgach ✅ tugmasini bosing.")

    async def sec_addq(c: CallbackQuery, state):
        cats = many("select * from quiz_cat where token=?", (token,))
        if not cats:
            return await show(c, "Avval fan qoʻshing.", M([[B("➕ Fan qoʻshish", "qca")], [B("⬅️ Panel", "ad:home")]]))
        await show(c, "Qaysi fanga savol qoʻshamiz?", M([[B(x["name"], f"qa:{x['id']}")] for x in cats] + [[B("⬅️ Panel", "ad:home")]]))

    @dp.callback_query(F.data.startswith("qa:"), A)
    async def qa(c: CallbackQuery, state: FSMContext):
        await state.set_state(TAdd.qs)
        await state.update_data(cid=int(c.data[3:]), added=0)
        await c.message.answer(FORMAT_HELP, reply_markup=M([[B("✅ Tugatish", "qdone")]]))
        await c.answer()

    @dp.message(TAdd.qs, A)
    async def qa_msg(m: Message, state: FSMContext):
        s = await state.get_data()
        found, errs = [], []
        if m.poll:
            if m.poll.type == "quiz" and m.poll.correct_option_id is not None:
                found = [(m.poll.question, [o.text for o in m.poll.options], m.poll.correct_option_id)]
            else:
                errs = ["Faqat «Viktorina» (Quiz) turidagi soʻrovnoma qabul qilinadi."]
        elif m.text:
            found, errs = parse_questions(m.text)
        else:
            return await m.answer("Matn yoki viktorina yuboring.")
        for q, opts, ans in found:
            sql("insert into quiz_q(token,cat,q,opts,ans) values(?,?,?,?,?)",
                (token, s["cid"], q[:500], json.dumps(opts, ensure_ascii=False), ans))
        added = s["added"] + len(found)
        await state.update_data(added=added)
        t = f"✅ {len(found)} ta savol qoʻshildi (jami shu seansda: {added})."
        if errs:
            t += "\n\n⚠️ Qoʻshilmadi:\n" + "\n".join(errs[:6])
        await m.answer(t, reply_markup=M([[B("✅ Tugatish", "qdone")]]))

    @dp.callback_query(F.data == "qdone", TAdd.qs, A)
    async def qdone(c: CallbackQuery, state: FSMContext):
        s = await state.get_data()
        await state.clear()
        await c.message.answer(f"✅ Tayyor. Qoʻshilgan savollar: {s['added']}", reply_markup=M([[B("⬅️ Panel", "ad:home")]]))
        await c.answer()

    async def render_ql(c: CallbackQuery, cid: int, page: int):
        total = one("select count(*) c from quiz_q where cat=? and token=?", (cid, token))["c"]
        rs = many("select * from quiz_q where cat=? and token=? order by id desc limit 8 offset ?", (cid, token, page * 8))
        rows = [[B(f"🗑 {r['q'][:40]}", f"qd:{r['id']}:{cid}")] for r in rs]
        nav = []
        if page > 0:
            nav.append(B("⬅️", f"ql:{cid}:{page - 1}"))
        if (page + 1) * 8 < total:
            nav.append(B("➡️", f"ql:{cid}:{page + 1}"))
        if nav:
            rows.append(nav)
        rows.append([B("⬅️ Orqaga", f"qcv:{cid}")])
        await show(c, f"📋 Savollar ({total} ta). 🗑 — oʻchirish:", M(rows))

    @dp.callback_query(F.data.startswith("ql:"), A)
    async def ql(c: CallbackQuery):
        _, cid, page = c.data.split(":")
        await render_ql(c, int(cid), int(page))
        await c.answer()

    @dp.callback_query(F.data.startswith("qd:"), A)
    async def qd(c: CallbackQuery):
        _, qid, cid = c.data.split(":")
        sql("delete from quiz_q where id=? and token=?", (int(qid), token))
        await c.answer("🗑 Oʻchirildi")
        await render_ql(c, int(cid), 0)

    C.add_section("tcat", "📂 Fanlar", sec_cats)
    C.add_section("tadd", "➕ Savol qoʻshish", sec_addq)


# ============================================================ VIDEO YARATUVCHI
SIZES = {"9x16": (576, 1024), "1x1": (720, 720), "16x9": (1024, 576)}
GRADS = [((255, 94, 98), (255, 195, 113)), ((67, 206, 162), (24, 90, 157)), ((142, 45, 226), (74, 0, 224)),
         ((255, 175, 189), (255, 195, 160)), ((17, 153, 142), (56, 239, 125)), ((252, 74, 26), (247, 183, 51)),
         ((44, 62, 80), (76, 161, 175)), ((237, 33, 58), (147, 41, 30))]
XFADES = ["fade", "slideleft", "circleopen", "wipeleft", "smoothleft", "fadeblack", "slideup", "radial"]
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
         "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"]
VID_SEM = asyncio.Semaphore(1)  # bir vaqtda bitta video (bepul server himoyasi)


def _font(size):
    for p in FONTS:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap(draw, text, font, maxw):
    lines = []
    for para in text.split("\n"):
        cur = ""
        for w in para.split():
            t = (cur + " " + w).strip()
            if draw.textlength(t, font=font) <= maxw:
                cur = t
            else:
                if cur:
                    lines.append(cur)
                cur = w
        lines.append(cur)
    return [x for x in lines if x] or [""]


def frame_text(text, size, idx):
    w, h = size
    (c1, c2) = GRADS[idx % len(GRADS)]
    img = ImageOps.colorize(Image.linear_gradient("L").resize((w, h)), c1, c2).convert("RGB")
    d = ImageDraw.Draw(img)
    for fs in range(w // 8, 21, -3):
        f = _font(fs)
        lines = _wrap(d, text, f, w * 0.84)
        if len(lines) * fs * 1.3 <= h * 0.7 and max(d.textlength(x, font=f) for x in lines) <= w * 0.9:
            break
    y = h / 2 - (len(lines) - 1) * fs * 1.3 / 2
    for ln in lines:
        d.text((w / 2, y), ln, font=f, fill="white", anchor="mm", stroke_width=max(fs // 18, 1),
               stroke_fill=(0, 0, 0))
        y += fs * 1.3
    return img


def frame_photo(path, size, caption):
    w, h = size
    src = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    bg = ImageOps.fit(src, (w, h)).filter(ImageFilter.GaussianBlur(24))
    fg = ImageOps.contain(src, (w, h))
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    if caption:
        d0 = ImageDraw.Draw(bg)
        fs = max(w // 16, 20)
        f = _font(fs)
        lines = _wrap(d0, caption, f, w * 0.88)[:4]
        bh = int(len(lines) * fs * 1.3 + fs)
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.rectangle([0, h - bh - fs, w, h - fs // 2], fill=(0, 0, 0, 150))
        bg = Image.alpha_composite(bg.convert("RGBA"), ov).convert("RGB")
        d = ImageDraw.Draw(bg)
        y = h - bh - fs + fs * 0.9
        for ln in lines:
            d.text((w / 2, y), ln, font=f, fill="white", anchor="mm")
            y += fs * 1.3
    return bg


def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg") or "ffmpeg"


def build_cmd(exe, frames, sec, audio, out, fade=0.5):
    n = len(frames)
    cmd = [exe, "-y", "-loglevel", "error"]
    for f in frames:
        t = sec + (fade if n > 1 else 0)
        cmd += ["-loop", "1", "-framerate", "25", "-t", f"{t:.2f}", "-i", f]
    if audio:
        cmd += ["-i", audio]
    parts = [f"[{i}:v]format=yuv420p,setsar=1,fps=25[v{i}]" for i in range(n)]
    if n == 1:
        last = "v0"
    else:
        prev = "v0"
        for i in range(1, n):
            off = i * sec
            parts.append(f"[{prev}][v{i}]xfade=transition={XFADES[(i - 1) % len(XFADES)]}:duration={fade}:offset={off:.2f}[x{i}]")
            prev = f"x{i}"
        last = prev
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{last}]"]
    if audio:
        cmd += ["-map", f"{n}:a:0"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += ["-movflags", "+faststart", out]
    return cmd


def render_job(tmp, mode, fmt_key, sec, items, caption):
    """Sinxron: kadrlarni chizadi. items — matnlar (text) yoki rasm fayl yoʻllari (photo)."""
    size = SIZES[fmt_key]
    frames = []
    for i, it in enumerate(items):
        img = frame_text(it, size, i) if mode == "t" else frame_photo(it, size, caption)
        p = os.path.join(tmp, f"f_{i:03d}.png")
        img.save(p)
        frames.append(p)
    return frames


async def run_ffmpeg(cmd, timeout=240):
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("Video tayyorlash vaqti tugadi")
    if proc.returncode != 0:
        raise RuntimeError(err.decode(errors="ignore")[-300:])


class VidP(StatesGroup):
    photos = State()


class VidT(StatesGroup):
    lines = State()


class VidX(StatesGroup):
    fmt = State()
    cap = State()
    music = State()


def reg_video(dp, C: Ctx, A):
    token = C.token
    C.settings += [("free_daily", "🆓 Kuniga bepul videolar", "2", "int"),
                   ("photo_sec", "⏱ Har kadr necha soniya", "3", "int")]

    def can_make(uid):
        f, c = quota(token, uid, "2")
        return f + c > 0

    async def no_quota(m: Message):
        await m.answer("😕 Bugungi bepul limit tugadi. «💳 Hisob / Paketlar» orqali video paketini sotib oling.")

    async def a_make(m: Message, state: FSMContext):
        if Image is None:
            return await m.answer("⚠️ Server Pillow kutubxonasi oʻrnatilmagan.")
        if not can_make(m.from_user.id):
            return await no_quota(m)
        await state.set_state(VidP.photos)
        await state.update_data(photos=[], mode="p")
        await m.answer("🖼 1 tadan 10 tagacha rasm yuboring. Tugagach «✅ Tayyor»ni bosing.",
                       reply_markup=M([[B("✅ Tayyor", "vp:done"), B("❌ Bekor", "vp:cancel")]]))

    async def a_text(m: Message, state: FSMContext):
        if Image is None:
            return await m.answer("⚠️ Server Pillow kutubxonasi oʻrnatilmagan.")
        if not can_make(m.from_user.id):
            return await no_quota(m)
        await state.set_state(VidT.lines)
        await m.answer("📝 Matnni yuboring. Har bir qator — alohida kadr (2–10 qator).\nMasalan:\n"
                       "Yangi yil bilan!\nSizga baxt tilayman\nOmad doim yor boʻlsin\n\nBekor qilish: /start")

    C.actions.update({"b_make": a_make, "b_text": a_text})

    @dp.message(VidP.photos, F.photo)
    async def got_photo(m: Message, state: FSMContext):
        ph = (await state.get_data())["photos"]
        if len(ph) >= 10:
            return await m.answer("Maksimum 10 ta rasm. «✅ Tayyor»ni bosing.")
        ph.append(m.photo[-1].file_id)
        await state.update_data(photos=ph)
        await m.answer(f"✅ {len(ph)}/10", reply_markup=M([[B("✅ Tayyor", "vp:done"), B("❌ Bekor", "vp:cancel")]]))

    @dp.message(VidP.photos)
    async def photo_hint(m: Message):
        await m.answer("🖼 Rasm yuboring yoki «✅ Tayyor»ni bosing (bekor qilish: /start).")

    @dp.callback_query(F.data == "vp:cancel", VidP.photos)
    async def vp_cancel(c: CallbackQuery, state: FSMContext):
        await state.clear()
        await c.message.answer("Bekor qilindi.")
        await c.answer()

    @dp.callback_query(F.data == "vp:done", VidP.photos)
    async def vp_done(c: CallbackQuery, state: FSMContext):
        if not (await state.get_data())["photos"]:
            return await c.answer("Avval kamida 1 ta rasm yuboring", show_alert=True)
        await ask_fmt(c.message, state)
        await c.answer()

    @dp.message(VidT.lines, F.text)
    async def got_lines(m: Message, state: FSMContext):
        lines = [x.strip()[:140] for x in m.text.split("\n") if x.strip()][:10]
        if not lines:
            return await m.answer("Matn yuboring.")
        await state.update_data(texts=lines, mode="t")
        await ask_fmt(m, state)

    @dp.message(VidT.lines)
    async def lines_hint(m: Message):
        await m.answer("📝 Matn yuboring (har qator — alohida kadr).")

    async def ask_fmt(msg: Message, state: FSMContext):
        await state.set_state(VidX.fmt)
        await msg.answer("📐 Video formatini tanlang:", reply_markup=M([[B("📱 9:16 (Reels/TikTok)", "vf:9x16")],
                                                                        [B("⬛ 1:1 (Instagram)", "vf:1x1")],
                                                                        [B("🖥 16:9 (YouTube)", "vf:16x9")]]))

    @dp.callback_query(F.data.startswith("vf:"), VidX.fmt)
    async def vf(c: CallbackQuery, state: FSMContext):
        await state.update_data(fmt=c.data[3:])
        s = await state.get_data()
        await c.answer()
        if s["mode"] == "p":
            await state.set_state(VidX.cap)
            return await c.message.answer("✍️ Rasmlar ustiga yoziladigan matn ('-' — matnsiz):")
        await ask_music(c.message, state)

    @dp.message(VidX.cap, F.text)
    async def got_cap(m: Message, state: FSMContext):
        await state.update_data(cap="" if m.text.strip() == "-" else m.text.strip()[:200])
        await ask_music(m, state)

    async def ask_music(msg: Message, state: FSMContext):
        await state.set_state(VidX.music)
        await msg.answer("🎵 Fon musiqasi (audio/mp3/ovozli xabar) yuboring yoki oʻtkazib yuboring:",
                         reply_markup=M([[B("⏭ Musiqasiz", "vm:skip")]]))

    @dp.callback_query(F.data == "vm:skip", VidX.music)
    async def vm_skip(c: CallbackQuery, state: FSMContext):
        await c.answer()
        await generate(c.message, state, c.from_user.id, None)

    @dp.message(VidX.music)
    async def got_music(m: Message, state: FSMContext):
        fid = None
        if m.audio:
            fid = m.audio.file_id
        elif m.voice:
            fid = m.voice.file_id
        elif m.document and (m.document.mime_type or "").startswith("audio/"):
            fid = m.document.file_id
        if not fid:
            return await m.answer("Audio yuboring yoki «⏭ Musiqasiz»ni bosing.",
                                  reply_markup=M([[B("⏭ Musiqasiz", "vm:skip")]]))
        await generate(m, state, m.from_user.id, fid)

    async def generate(msg: Message, state: FSMContext, uid: int, audio_id):
        s = await state.get_data()
        await state.clear()
        if not can_make(uid):
            return await no_quota(msg)
        status = await msg.answer("⏳ Video tayyorlanmoqda... (bir necha soniya–daqiqa)")
        tmp = tempfile.mkdtemp(prefix="vid_")
        try:
            async with VID_SEM:
                sec = max(1, min(int(cget(token, "photo_sec", "3") or 3), 8))
                if s["mode"] == "p":
                    items = []
                    for i, fid in enumerate(s["photos"]):
                        p = os.path.join(tmp, f"src_{i}.jpg")
                        await msg.bot.download(fid, destination=p)
                        items.append(p)
                else:
                    items = s["texts"]
                audio = None
                if audio_id:
                    audio = os.path.join(tmp, "music.bin")
                    await msg.bot.download(audio_id, destination=audio)
                frames = await asyncio.to_thread(render_job, tmp, s["mode"], s["fmt"], sec, items, s.get("cap", ""))
                out = os.path.join(tmp, "out.mp4")
                await run_ffmpeg(build_cmd(ffmpeg_exe(), frames, sec, audio, out))
                w, h = SIZES[s["fmt"]]
                await msg.answer_video(FSInputFile(out), width=w, height=h, supports_streaming=True,
                                       caption="🎞 Videongiz tayyor!")
            spend(token, uid, "2")
            f, c = quota(token, uid, "2")
            await msg.answer(f"✅ Tayyor! Qolgan: 🆓 {f} ta bepul, 💰 {c} ta sotib olingan.")
        except Exception as e:
            await msg.answer(f"❌ Video yaratib boʻlmadi: {str(e)[:200]}\nQayta urinib koʻring (limit yechilmadi).")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                await status.delete()
            except Exception:
                pass

    def stats():
        return "🎞 Video bot: foydalanuvchilar bepul/pullik paketlar orqali video yaratadi."

    C.stats_extra = stats
