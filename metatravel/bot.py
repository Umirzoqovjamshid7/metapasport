"""Meta Travel pasport boti: Telegram topik -> Google Sheets."""
import asyncio
import json
import logging
import re
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command as Cmd
from aiogram.types import Message, ReactionTypeEmoji

from . import config
from .parser import Money, fill_fields, parse_caption, parse_command, pick_targets, split_money
from .passport import BadFile, Reader
from .sheets import Book, Stale, explain
from .store import Store

log = logging.getLogger("metatravel")
RETRY = [10, 60, 300, 900, 3600]  # soniya
PENDING_WAIT = 600  # pasportlar o'qilayotganda kelgan buyruq shuncha soniyagacha kutadi
FIELDS = ("days", "price", "operator", "date")
STALE = ("⚠️ Edit qilingan summa yozilmadi: bu odamning puli keyin \"tuzat\" bilan yoki jadvalda qo'lda "
         "o'zgartirilgan. Pasportga reply qilib to'g'ri summani yozing, masalan: tuzat 1050")
dp = Dispatcher()


def msg_link(chat: int, mid: int) -> str:
    s = str(chat)
    return f"https://t.me/c/{s[4:]}/{mid}" if s.startswith("-100") and mid else ""


async def notify(bot, text: str, chat: int = 0, mid: int = 0):
    """Adminlarga shaxsiy xabar. Guruhga hech qachon yozilmaydi."""
    if link := msg_link(chat, mid):
        text += f"\n{link}"
    if not config.ADMIN_IDS:
        log.info("Xabar (ADMIN_IDS yo'q): %s", text)
        return
    for uid in config.ADMIN_IDS:
        try:
            await bot.send_message(uid, text[:4000], disable_web_page_preview=True)
        except Exception as e:
            log.warning("Adminga (%s) yozilmadi: %s. U botga shaxsiy chatda /start bosganmi?", uid, e)


async def hide(m: Message):
    """Guruhdagi buyruq xabarini o'chiradi, iz qolmasin (bot admin bo'lishi kerak)."""
    if m.chat.type != "private":
        try:
            await m.delete()
        except Exception:
            pass


class App:
    def __init__(self, bot, store, sheet, reader):
        self.bot, self.store, self.sheet, self.reader = bot, store, sheet, reader
        self.lock = asyncio.Lock()  # jadvalga navbat bilan yoziladi
        self.ocr = asyncio.Semaphore(4)
        self.money = asyncio.Lock()  # to'lov va uning hisobi birga yoziladi
        self.locks = defaultdict(asyncio.Lock)  # bitta albom: o'qish, reply va edit navbat bilan
        self.edited = {}  # (chat, xabar) -> eng oxirgi matni

    async def sheet_call(self, chat, grp, method, *a):
        """Pasport tashlangan sanadagi varaqda ishlaydi (varaq yo'q bo'lsa ochiladi)."""
        day = self.store.day_of(chat, grp) or now_day()

        def run():
            try:
                return getattr(self.sheet.tab(day), method)(*a)
            except Exception:
                self.sheet.forget(day)
                raise
        async with self.lock:
            return await asyncio.to_thread(run)

    async def say(self, chat, reply_to, grp, text):
        """Guruhga hech narsa yozilmaydi (bot bilinmasin): xabar faqat adminlarga shaxsiy chatda boradi."""
        await notify(self.bot, text, chat, reply_to)

    async def react(self, chat, mid, ok: bool):
        """Guruhdagi xabarga reaksiya: jadvalga yozildi (OK_REACTION) yoki yozilmadi (FAIL_REACTION)."""
        emoji = config.OK_REACTION if ok else config.FAIL_REACTION
        if not emoji:
            return
        try:
            await self.bot.set_message_reaction(chat, mid, [ReactionTypeEmoji(emoji=emoji)])
        except Exception as e:
            log.warning("Reaksiya qo'yilmadi %s/%s (%s): %s", chat, mid, emoji, e)

    # ---------------- pasportlar
    async def worker(self):
        while True:
            try:
                due = self.store.due()
                if due:
                    await asyncio.gather(*(self.process(c, g, ms) for (c, g), ms in due.items()))
            except Exception:
                log.exception("Navbatda xato")
            await asyncio.sleep(1)

    async def read_one(self, m):
        """O'qilgan qatorlar yoki None (keyinroq qayta uriniladi / fayl yaroqsiz)."""
        if m["result"]:
            return json.loads(m["result"])
        try:
            async with self.ocr:
                buf = await self.bot.download(m["file_id"])
                rows = await self.reader.read(buf.read(), bool(m["is_pdf"]))
        except (BadFile, TelegramBadRequest) as e:
            log.warning("Fayl yaroqsiz %s/%s: %s", m["chat"], m["msg"], e)
            self.store.finish(m["chat"], m["msg"], "bad")
            await self.react(m["chat"], m["msg"], False)
            await self.say(m["chat"], m["msg"], m["grp"],
                           "⚠️ Bu faylni o'qib bo'lmadi. Aniqroq rasm qilib qayta tashlang.")
            return None
        except Exception as e:
            await self.failed(m, e)
            return None
        self.store.set_result(m["chat"], m["msg"], rows)
        return rows

    async def failed(self, m, e):
        log.error("Xato %s/%s: %s: %s", m["chat"], m["msg"], type(e).__name__, e)
        if not self.store.retry(m["chat"], m["msg"], RETRY):
            await self.react(m["chat"], m["msg"], False)
            await self.say(m["chat"], m["msg"], m["grp"],
                           "❌ Bu pasport jadvalga yozilmadi. Muammo tuzatilgach /qayta deb yozing.")

    async def pay(self, chat, grp, mid, idx, keys, split, explicit, fix):
        """To'lovni yozadi. Shu xabar oldin yozgan bo'lsa (edit, qayta urinish), eskisi ayirilib o'rniga yoziladi."""
        async with self.money:
            old = self.store.payments(chat, mid, idx)
            if any(r["void"] for r in old) and not fix:
                raise Stale()
            undo = {}
            for r in old:
                if not r["void"]:
                    undo.setdefault(r["key"], []).append(Money(r["amount"], r["cur"]))
            # "tuzat 900" -> "tuzat 950": keyin qo'shilgan to'lovlar yo'qolmasin
            same = old and all(r["fix"] and not r["void"] for r in old) and set(undo) == set(keys)
            over = fix and not same
            last = self.store.last_paid({*keys, *undo})
            res = await self.sheet_call(chat, grp, "pay", keys, split, explicit, over, undo, last)
            self.store.record_pay(chat, mid, idx, res, over, fix)
            return [(k, new) for k, new, m, _ in res if m]

    async def process(self, chat, grp, msgs):
        async with self.locks[chat, grp]:
            await self._process(chat, grp, msgs)

    def values(self, chat, grp, msg) -> dict:
        """Pasport maydonlari izohdan: rasmning o'z izohi, bo'lmasa albomning umumiy izohi."""
        own = parse_caption(self.store.message(chat, msg)["caption"], config.OPERATORS)
        all_ = parse_caption("\n".join(self.store.captions(chat, grp)), config.OPERATORS)
        return {f: getattr(own, f) or getattr(all_, f) for f in FIELDS}

    async def _process(self, chat, grp, msgs):
        if msgs[0]["kind"] == "pay":
            return await self.process_pay(chat, grp, msgs)
        results = await asyncio.gather(*(self.read_one(m) for m in msgs))
        ready = [(m, r) for m, r in zip(msgs, results) if r is not None]
        if not ready:
            return
        common = "\n".join(self.store.captions(chat, grp))
        rows, new = [], []
        for m, people in ready:
            # Albomda izoh odatda bitta rasmda turadi va hammasiga tegishli
            fields = self.values(chat, grp, m["msg"])  # o'qish paytida edit qilingan bo'lsa, yangisi
            for i, p in enumerate(people):
                key = f"{chat}:{m['msg']}:{i:02d}"
                rows.append({"id": key, "day": m["day"], "name": p["name"],
                             **fields,
                             "note": "" if p["ok"] else "Ismni tekshiring"})
                new.append((key, m["msg"], p["name"]))
        if rows:
            try:
                await self.sheet_call(chat, grp, "append", rows)
            except Exception as e:
                for m, _ in ready:
                    await self.failed(m, e)
                return
        for key, msg, name in new:
            self.store.add_passport(key, chat, grp, msg, name)
        for m, _ in ready:
            self.store.finish(chat, m["msg"])
        has_caption = bool(parse_caption(common, config.OPERATORS).days)
        for m, people in ready:
            if people:
                await self.react(chat, m["msg"], True)
            elif has_caption:  # izohli albomdagi rasm, lekin pasport o'qilmadi
                await self.react(chat, m["msg"], False)
        if rows:
            text = self.report(chat, grp, rows)
            if missed := sum(1 for _, people in ready if not people):
                text += f"\n⚠️ Yana {missed} ta rasmda pasport o'qilmadi. Aniqroq rasm qilib qayta tashlang."
            await self.say(chat, msgs[0]["msg"], grp, text)
        elif has_caption:
            await self.say(chat, msgs[0]["msg"], grp, "⚠️ Bu rasmda pasport topilmadi, jadvalga yozilmadi.")

    async def process_pay(self, chat, grp, msgs):
        """Zaklad topigi: qayta tashlangan pasportdan ismni o'qib, jadvaldagi o'sha odamga to'lov yoziladi."""
        results = await asyncio.gather(*(self.read_one(m) for m in msgs))
        ready = [(m, r) for m, r in zip(msgs, results) if r is not None]
        if not ready:
            return
        cmd = parse_command("\n".join(self.store.captions(chat, grp)))
        if not cmd or cmd.kind != "pay" or not cmd.money:
            return await self.unpay_group(chat, grp, ready, cmd)
        known = self.store.all_passports(chat)

        def payee(msg, i, name):  # edit: oldin kimga yozilgan bo'lsa, o'sha odam
            old = self.store.payments(chat, msg, i)
            return self.store.passport(old[0]["key"]) if old else match_name(name, known)
        # Summa butun albom bo'yicha bo'linadi: qayta urinishda ham har kimga o'z ulushi tushadi
        everyone = [(r["msg"], i) for r in self.store.group_results(chat, grp)
                    for i, p in enumerate(json.loads(r["result"])) if payee(r["msg"], i, p["name"])]
        n = len(everyone)
        parts = [cmd.money] * n if cmd.each or cmd.fix else split_money(cmd.money, n) if n else []
        share = dict(zip(everyone, parts))
        found, lost = [], []  # found: (xabar, rasmdagi tartibi, pasport qatori, summa)
        for m, people in ready:
            if not people:
                lost.append((m, "pasport o'qilmadi"))
            for i, p in enumerate(people):
                row = payee(m["msg"], i, p["name"])
                (found.append((m, i, row, share[(m["msg"], i)])) if row
                 else lost.append((m, f"{p['name']} jadvalda topilmadi")))
        out, paid, errors = [], set(), {}
        for m, i, row, part in found:
            try:
                res = await self.pay(chat, row["grp"], m["msg"], i, [row["key"]], lambda _n, x=part: [x],
                                     True, cmd.fix)
            except Stale:
                lost.append((m, f"{row['name']} puli keyin tuzat bilan yoki qo'lda o'zgartirilgan, tegilmadi"))
                continue
            except Exception as e:
                errors[m["msg"]] = (m, e)
                continue
            if res:
                out.append(f"{escape(row['name'])}: {escape(str(res[0][1]))}")
                paid.add(m["msg"])
            else:
                lost.append((m, f"{row['name']} qatori jadvaldan o'chirilgan"))
        for m, e in errors.values():
            await self.failed(m, e)  # Sheets xatosi: keyinroq qayta uriniladi
        bad = {m["msg"] for m, _ in lost}
        for m, _ in ready:
            if m["msg"] not in errors:
                self.store.finish(chat, m["msg"])
                await self.react(chat, m["msg"], m["msg"] in paid and m["msg"] not in bad)
        text = ("💰 Zaklad yozildi" + (f" (summa {n} kishiga teng bo'lindi)" if n > 1 and not cmd.each
                                      and not cmd.fix else "") + "\n" + "\n".join(out)) if out else ""
        if lost:
            text += ("\n" if text else "") + "⚠️ Zaklad yozilmadi: " + "; ".join(escape(t, quote=False) for _, t in lost)
        if text:
            await self.say(chat, msgs[0]["msg"], grp, text)

    async def unpay_group(self, chat, grp, ready, cmd):
        """Zaklad izohida summa yo'q. Edit qilib olib tashlangan bo'lsa, oldin yozilgani ham bekor qilinadi."""
        undone, text = 0, "⚠️ Zaklad: izohda summa topilmadi (masalan: 1100 tashladi)."
        for m, _ in ready:
            try:
                if not cmd or cmd.kind != "ask":
                    for r in self.store.payments(chat, m["msg"]):
                        if row := self.store.passport(r["key"]):
                            await self.pay(chat, row["grp"], m["msg"], r["idx"], [], lambda _n: [], True, False)
                            undone += 1
            except Stale:
                text = STALE
            except Exception as e:
                await self.failed(m, e)
                continue
            self.store.finish(chat, m["msg"])
            await self.react(chat, m["msg"], False)
        if undone:
            text = f"↩️ Zaklad izohidan summa olib tashlandi: {undone} ta to'lov bekor qilindi."
        await self.say(chat, ready[0][0]["msg"], grp, text)

    def report(self, chat, grp, rows):
        nums = {p["key"]: i for i, p in enumerate(self.store.passports(chat, grp), 1)}
        tab = self.sheet.name(self.store.day_of(chat, grp) or now_day())
        out = [f"✅ Jadvalga yozildi: {len(rows)} ta (varaq: {escape(tab)})"]
        for r in rows:
            out.append(f"№{nums[r['id']]} {escape(r['name'])}" + (" ⚠️ ismni tekshiring" if r["note"] else ""))
        r = rows[0]
        info = [f"{r['days']} kunlik" if r["days"] else "", str(r["price"]), r["operator"], r["date"]]
        out.append("\n" + escape(" | ".join(x for x in info if x)))
        lack = [t for f, t in (("days", "necha kunlik"), ("price", "narxi"), ("operator", "operator ismi"))
                if any(not x[f] for x in rows)]
        if lack:
            out.append(f"⚠️ Izohda yo'q: {', '.join(lack)}. Shu xabarga reply qilib yozing, "
                       "masalan: 7 kunlik 1100 Ziyoda")
        return "\n".join(out).replace("\n\n\n", "\n\n")

    # ---------------- reply
    def is_action(self, m, grp, text) -> bool:
        if parse_command(text):
            return True
        # Rasm/fayl hech qachon "keyin to'ldirish" emas: reply qilib tashlangan yangi pasport yutilib ketmasin
        media = getattr(m, "photo", None) or getattr(m, "document", None)
        return not media and bool(self.fill_fields(m.chat.id, grp, text))

    async def wait_read(self, chat, mid, grp, text) -> bool:
        """Guruhga "kuting" deb yozib bo'lmaydi: pasportlar o'qilib bo'lguncha jim kutamiz."""
        for _ in range(PENDING_WAIT):
            if not self.store.is_pending(chat, grp):
                return True
            await asyncio.sleep(1)
        await self.react(chat, mid, False)
        await self.say(chat, mid, grp, "⏳ Pasportlar o'qilmay qoldi, bu buyruq bajarilmadi: " + escape(text))
        return False

    async def reply(self, m: Message, grp: str, text: str) -> bool:
        """True = bu buyruq edi (bajarildi yoki javob berildi)."""
        chat, mid = m.chat.id, m.message_id
        if not self.is_action(m, grp, text):
            return False
        if self.store.is_done(chat, mid) or not await self.wait_read(chat, mid, grp, text):
            return True
        async with self.locks[chat, grp]:
            # Kutayotganda edit qilingan yoki bajarilgan bo'lsa, eski matn yozilmaydi
            if self.store.is_done(chat, mid) or self.edited.get((chat, mid), text) != text:
                return True
            return await self.apply(m, grp, text)

    @staticmethod
    def unclear(cmd, people) -> bool:
        return bool(cmd and cmd.kind == "ask" and not (len(people) == 1 and "otkaz" in cmd.ask))

    async def reply_edited(self, m: Message, text: str):
        """Reply edit qilindi: oldin yozgani bekor qilinib, yangi matn bo'yicha yoziladi."""
        chat, mid = m.chat.id, m.message_id
        self.edited[chat, mid] = text
        act = self.store.action(chat, mid)
        to = m.reply_to_message
        grp = act["grp"] if act else self.store.group_of(chat, to.message_id) if to else None
        if not grp or not (act or self.is_action(m, grp, text)) or not await self.wait_read(chat, mid, grp, text):
            return
        async with self.locks[chat, grp]:
            if self.edited[chat, mid] != text:
                return  # yana edit qilindi
            act = self.store.action(chat, mid)
            if act is None:
                if self.is_action(m, grp, text) and not self.store.is_done(chat, mid):
                    await self.apply(m, grp, text)
                return
            if act["text"] == text:
                return
            cmd, people = parse_command(text), self.store.passports(chat, grp)
            # Yangi matn tushunarsiz bo'lsa eskisi o'z joyida qoladi, apply sababini adminga aytadi
            bad = self.unclear(cmd, people) or (cmd and pick_targets(text, [p["name"] for p in people],
                                                                     config.OPERATORS).error)
            if not bad and not (act["kind"] == "pay" and cmd and cmd.kind == "pay"):
                try:
                    await self.undo(chat, mid, grp, act, people)
                except Exception as e:
                    log.exception("Edit bajarilmadi")
                    await self.react(chat, mid, False)
                    await self.say(chat, mid, grp, STALE if isinstance(e, Stale) else
                                   "❌ Edit jadvalga yozilmadi. Xabarni yana bir marta edit qiling.")
                    return
                self.store.forget_action(chat, mid)
                if not self.is_action(m, grp, text):
                    await self.say(chat, mid, grp, "↩️ Xabar edit qilindi, oldingisi bekor bo'ldi: " + escape(act["text"]))
                    return
            await self.apply(m, grp, text, edited=True)

    async def undo(self, chat, mid, grp, act, people):
        data = json.loads(act["data"])
        if act["kind"] == "pay":
            await self.pay(chat, grp, mid, 0, [], lambda _n: [], True, False)
        elif act["kind"] == "refuse":
            await self.sheet_call(chat, grp, "restore", data)
        elif act["kind"] == "fill":
            now = self.store.filled(chat, grp)
            back = {f: prev for f, (new, prev) in data.items() if now.get(f) == new}  # keyin almashtirilganiga tegmaymiz
            if back:
                await self.sheet_call(chat, grp, "update", {
                    p["key"]: {f: self.values(chat, grp, p["msg"])[f] if v is None else v for f, v in back.items()}
                    for p in people})
            for f, v in back.items():
                self.store.unfill(chat, grp, f) if v is None else self.store.set_filled(chat, grp, {f: v})

    async def apply(self, m, grp, text, edited=False) -> bool:
        chat, mid = m.chat.id, m.message_id
        cmd = parse_command(text)
        details = cmd is None
        people = self.store.passports(chat, grp)
        if not people:
            return False
        if self.unclear(cmd, people):
            await self.react(chat, mid, False)
            await self.say(chat, mid, grp, cmd.ask)
            return True
        keys = [p["key"] for p in people]
        names = {p["key"]: p["name"] for p in people}
        nums = {k: i for i, k in enumerate(keys, 1)}
        try:
            if details:
                fields = self.fill_fields(chat, grp, text)  # pasportlar endi o'qilgan: qayta hisoblaymiz
                if not fields:
                    return False
                prev = self.store.filled(chat, grp)
                await self.fill(chat, mid, grp, people, fields)
                self.store.set_action(chat, mid, grp, text, "fill", {f: [v, prev.get(f)] for f, v in fields.items()})
                await self.react(chat, mid, True)
                return True
            t = pick_targets(text, [p["name"] for p in people], config.OPERATORS)
            if t.error:
                await self.react(chat, mid, False)
                await self.say(chat, mid, grp, t.error)
                return True
            keys = [keys[i] for i in t.idx]
            if cmd.kind == "pay":
                split = (lambda n: [cmd.money] * n) if cmd.each or cmd.fix else (lambda n: split_money(cmd.money, n))
                res = await self.pay(chat, grp, mid, 0, keys, split, t.explicit, cmd.fix)
                head, lines = "💰 To'lov yozildi", [(k, f": {v}") for k, v in res]
                if len(res) > 1 and not cmd.each and not cmd.fix:
                    head += f" (summa {len(res)} kishiga teng bo'lindi)"
            elif cmd.kind == "restore":
                head, lines = "↩️ Otkaz bekor qilindi", [(k, "") for k in
                                                        await self.sheet_call(chat, grp, "restore", keys)]
            else:
                head, lines = "🔴 Otkaz belgilandi", [(k, "") for k in
                                                     await self.sheet_call(chat, grp, "refuse", keys)]
        except Stale:
            await self.react(chat, mid, False)
            await self.say(chat, mid, grp, STALE)
            return True
        except Exception:
            log.exception("Reply bajarilmadi")
            await self.react(chat, mid, False)
            await self.say(chat, mid, grp, "❌ Edit jadvalga yozilmadi. Xabarni yana bir marta edit qiling." if edited
                           else "❌ Jadvalga yozib bo'lmadi. Jadvalni tekshirib, qayta yozing.")
            return True
        kind = cmd.kind if cmd.kind in ("pay", "restore") else "refuse"
        self.store.set_action(chat, mid, grp, text, kind, [k for k, _ in lines])
        await self.react(chat, mid, bool(lines))
        if not lines:
            await self.say(chat, mid, grp, "⚠️ Bu pasportlar jadvalda topilmadi (qator o'chirilgan bo'lishi mumkin).")
        else:
            await self.say(chat, mid, grp, head + "\n" + "\n".join(
                f"№{nums[k]} {escape(names[k])}{escape(s)}" for k, s in lines))
        return True

    def known(self, chat, grp) -> dict:
        """Shu pasportlar haqida ma'lum narsalar: izohdan + keyin reply bilan to'ldirilganlar."""
        cap = parse_caption("\n".join(self.store.captions(chat, grp)), config.OPERATORS)
        have = {f: getattr(cap, f) for f in ("days", "price", "operator", "date") if getattr(cap, f) != ""}
        return {**have, **self.store.filled(chat, grp)}

    def fill_fields(self, chat, grp, text) -> dict:
        names = [p["name"] for p in self.store.passports(chat, grp)]
        return fill_fields(text, config.OPERATORS, self.known(chat, grp), names)

    async def fill(self, chat, mid, grp, people, fields):
        """Operator keyin to'ldirdi: jadvalga yozamiz va eslab qolamiz (keyingi reply'lar uchun)."""
        n = await self.sheet_call(chat, grp, "update", {p["key"]: fields for p in people})
        self.store.set_filled(chat, grp, fields)
        await self.say(chat, mid, grp, f"✏️ {n} ta qator to'ldirildi: " +
                       escape(" | ".join(str(v) for v in fields.values())))

    async def caption_edited(self, chat, mid, text):
        row = self.store.message(chat, mid)
        if not row:
            return
        grp = row["grp"]
        async with self.locks[chat, grp]:  # hozir o'qilayotgan bo'lsa, yozib bo'lishini kutadi
            if row["kind"] == "pay":
                if self.store.set_caption(chat, mid, text):
                    self.store.reopen(chat, grp)
                return
            people = self.store.passports(chat, grp)
            was = self.store.message(chat, mid)["caption"]
            before = {p["key"]: self.values(chat, grp, p["msg"]) for p in people}
            if not self.store.set_caption(chat, mid, text):
                return
            filled, changes = self.store.filled(chat, grp), {}
            for p in people:
                new = self.values(chat, grp, p["msg"])
                # Faqat o'zgargan maydon: reply bilan to'ldirilgan boshqa maydonlar bosilib ketmaydi
                diff = {f: new[f] if new[f] != "" else filled.get(f, "")
                        for f in FIELDS if new[f] != before[p["key"]][f]}
                if diff:
                    changes[p["key"]] = diff
            if not changes:
                return
            try:
                n = await self.sheet_call(chat, grp, "update", changes)
            except Exception:
                log.exception("Izoh yangilanmadi")
                self.store.set_caption(chat, mid, was)  # keyingi edit farqni to'g'ri topsin
                await self.react(chat, mid, False)
                await self.say(chat, mid, grp, "❌ Yangi izoh jadvalga yozilmadi. Izohni yana bir marta edit qiling.")
                return
            for f in {f for d in changes.values() for f, v in d.items() if v != filled.get(f)}:
                self.store.unfill(chat, grp, f)
            await self.react(chat, mid, True)
            await self.say(chat, mid, grp, f"✏️ Izoh o'zgardi, {n} ta qator yangilandi.")


def _key(name: str) -> str:
    return " ".join(sorted(re.sub(r"[^A-Z ]", " ", name.upper()).split()))


def match_name(name: str, rows):
    """Pasportdan o'qilgan ismga mos yozilgan pasport. OCR bir-ikki harfni adashtirishi mumkin.
    Bir xil ism bir necha marta bo'lsa, eng oxirgi tashlangani olinadi."""
    want, best, score = _key(name), None, 0.0
    if not want:
        return None
    for r in rows:
        have = _key(r["name"])
        a, b = set(want.split()), set(have.split())
        # ikkinchi ism tushib qolgan bo'lsa ham (KARIMOV ANVAR = KARIMOV ANVAR BEK)
        s = (1.0 if want == have else 0.95 if min(len(a), len(b)) >= 2 and (a <= b or b <= a)
             else SequenceMatcher(None, want, have).ratio())
        if s >= score:
            best, score = r, s
    return best if score >= 0.88 else None


def now_day() -> str:
    return datetime.now(config.TZ).strftime("%d.%m.%Y")


def topic_of(m: Message) -> int:
    return (m.message_thread_id if m.is_topic_message else None) or 1  # 1 = General


def allowed(m: Message) -> bool:
    return m.chat.id in config.CHAT_IDS and (not config.TOPIC_IDS or topic_of(m) in config.TOPIC_IDS
                                              or topic_of(m) in config.PAY_TOPIC_IDS)


def is_pay_topic(m: Message) -> bool:
    return topic_of(m) in config.PAY_TOPIC_IDS


@dp.message(Cmd("start"), F.chat.type == "private")
async def cmd_start(m: Message):
    await m.answer(f"Sizning raqamingiz: <code>{m.from_user.id}</code>\n"
                   f".env ga yozing: <code>ADMIN_IDS={m.from_user.id}</code>")


@dp.message(Cmd("id"))
async def cmd_id(m: Message, bot: Bot):
    """Javob guruhga emas, yozgan odamning shaxsiy chatiga boradi; buyruq guruhdan o'chiriladi."""
    t = topic_of(m)
    text = (f"CHAT_IDS={m.chat.id}\nTOPIC_IDS={t}\n\n"
            f"Bu Zaklad topigi bo'lsa, TOPIC_IDS o'rniga shuni yozing:\nPAY_TOPIC_IDS={t}")
    await hide(m)
    try:
        await bot.send_message(m.from_user.id, text)
    except Exception:
        log.warning("/id javobi (shaxsiy chatga yuborilmadi, botga /start bosing):\n%s", text)


@dp.message(Cmd("qayta"), allowed)
async def cmd_retry(m: Message, app: App | None, bot: Bot):
    await hide(m)
    if app:
        await notify(bot, f"Qayta navbatga qo'yildi: {app.store.requeue_failed(m.chat.id)} ta")


@dp.message(allowed, F.photo | F.document | F.text)
async def on_message(m: Message, app: App | None):
    if app is None:
        return
    text = m.text or m.caption or ""
    pay = is_pay_topic(m)
    if m.reply_to_message and not pay:
        grp = app.store.group_of(m.chat.id, m.reply_to_message.message_id)
        # Chek rasmi + "1100 tashladi" ham reply hisoblanadi
        if grp and text and await app.reply(m, grp, text):
            return
    if m.photo:
        file_id, is_pdf = m.photo[-1].file_id, False
    elif m.document:
        mime, name = m.document.mime_type or "", (m.document.file_name or "").lower()
        is_pdf = mime == "application/pdf" or name.endswith(".pdf")
        if not is_pdf and not mime.startswith("image/") and not name.endswith((".heic", ".jpg", ".jpeg", ".png")):
            return
        file_id = m.document.file_id
        if (m.document.file_size or 0) > 20 * 1024 * 1024:
            await app.react(m.chat.id, m.message_id, False)
            await notify(app.bot, "⚠️ Fayl 20 MB dan katta, bot ololmadi.", m.chat.id, m.message_id)
            return
    else:
        return
    grp = f"a{m.media_group_id}" if m.media_group_id else f"m{m.message_id}"
    app.store.enqueue(m.chat.id, m.message_id, grp, topic_of(m), file_id, is_pdf, text,
                      m.date.astimezone(config.TZ).strftime("%d.%m.%Y"), kind="pay" if pay else "passport")


@dp.edited_message(allowed, F.photo | F.document | F.text)
async def on_edit(m: Message, app: App | None):
    if app is None:
        return
    text = m.text or m.caption or ""
    if app.store.message(m.chat.id, m.message_id):
        await app.caption_edited(m.chat.id, m.message_id, text)
    elif not is_pay_topic(m):
        await app.reply_edited(m, text)


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.BOT_TOKEN:
        raise SystemExit(".env faylida BOT_TOKEN yo'q")
    bot = Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    app = task = None
    if lack := config.missing():
        log.warning("Sozlanmagan: %s. Hozircha faqat /id buyrug'i ishlaydi.", ", ".join(lack))
    else:
        try:
            sheet = await asyncio.to_thread(Book, config.GOOGLE_CREDENTIALS, config.SPREADSHEET_ID,
                                            config.SHEET_NAME, config.HEADER_ROW, config.SHEET_BY)
            if config.SHEET_NAME:  # ruxsat va sarlavhalarni darhol tekshiradi
                await asyncio.to_thread(lambda: sheet.tab("")._load())
        except Exception as e:
            await bot.session.close()
            raise SystemExit("❌ " + explain(e) + "\nTekshirish uchun: python tekshir.py")
        app = App(bot, Store(config.DB_PATH), sheet, Reader())
        task = asyncio.create_task(app.worker())
        log.info("Bot ishga tushdi")
    await dp.start_polling(bot, app=app, allowed_updates=["message", "edited_message"])
    if task:
        task.cancel()
