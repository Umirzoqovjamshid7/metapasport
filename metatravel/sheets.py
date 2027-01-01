"""Google Sheets. Ustunlar sarlavha nomi bo'yicha topiladi, tartibi muhim emas."""
import gspread
from gspread.utils import ValueInputOption, ValueRenderOption, rowcol_to_a1

from .parser import Money, add_to_cell, norm, sub_from_cell

# maydon: (yaratiladigan sarlavha, jadvalda uchrashi mumkin bo'lgan boshqa nomlar)
COLUMNS = {
    "day": ("Sana", ["sana", "tashlangan sana", "data"]),
    "name": ("Ism familiya", ["ism familiya", "ism", "familiya ism", "fio", "f.i.o", "ismi", "mijoz", "imya"]),
    "days": ("Necha kunlik", ["necha kunlik", "kunlik", "kun", "paket", "tarif"]),
    "price": ("Narxi", ["narxi", "narx", "summa", "tsena"]),
    "operator": ("Operator", ["operator", "operator ismi", "menejer"]),
    "date": ("Uchish sanasi", ["uchish sanasi", "uchish", "reys", "reys sanasi"]),
    "status": ("Holat", ["holat", "holati", "status"]),
    "paid": ("Pul tashladi", ["pul tashladi", "pul tashlagan", "tolov", "toladi", "tolagan", "tolangan"]),
    "note": ("Izoh", ["izoh", "kommentariy"]),
    "id": ("BOT_ID", ["bot_id"]),
}
REFUSED, PAID = "Otkaz", "Pul tashladi"
RED = {"red": 0.96, "green": 0.45, "blue": 0.45}
HEAD = {"red": 0.81, "green": 0.89, "blue": 0.95}  # sarlavha foni (och ko'k)


class Stale(Exception):
    """Summani odam qo'lda (yoki `tuzat` bilan) o'zgartirgan: edit uni jimgina bosib ketmasin."""


def explain(e: Exception) -> str:
    """Google xatosini oddiy tilda tushuntiradi."""
    text = str(e)
    code = getattr(getattr(e, "response", None), "status_code", None)
    if isinstance(e, FileNotFoundError):
        return ("credentials.json topilmadi. Google Cloud'dan yuklangan JSON kalitni shu nom bilan "
                "bot papkasiga qo'ying (QOLLANMA.md, 3-bo'lim).")
    if isinstance(e, (ValueError, KeyError)) and ("client_email" in text or "private_key" in text):
        return "credentials.json noto'g'ri: bu Service Account kaliti emas. Keys > Add key > JSON orqali qayta yuklang."
    if isinstance(e, gspread.WorksheetNotFound):
        return f"Jadvalda '{text}' nomli varaq yo'q. .env dagi SHEET_NAME ni tekshiring yoki bo'sh qoldiring."
    if code == 404 or isinstance(e, gspread.SpreadsheetNotFound):
        return "Jadval topilmadi. SPREADSHEET_ID noto'g'ri yoki jadval botga ulashilmagan (Share)."
    if code == 403 and ("has not been used" in text or "disabled" in text):
        return "Google Sheets API yoqilmagan. console.cloud.google.com > APIs & Services > Library > Google Sheets API > Enable."
    if code == 403:
        return "Botga ruxsat yo'q. Jadvalda Share bosib, credentials.json dagi client_email ga Editor huquqi bering."
    return f"Google Sheets xatosi: {type(e).__name__}: {text[:300]}"


MONTHS = ["Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul", "Avgust",
          "Sentabr", "Oktabr", "Noyabr", "Dekabr"]


def tab_name(day: str, by: str = "day") -> str:
    """'26.12.2026' -> varaq nomi: kunlik '26.12.2026', oylik 'Dekabr 2026'."""
    if by == "month":
        _, m, y = day.split(".")
        return f"{MONTHS[int(m) - 1]} {y}"
    return day


class Book:
    """Bitta umumiy jadval fayli. Har sana (yoki oy) uchun alohida varaq, yo'q bo'lsa pastga yangisi ochiladi."""

    def __init__(self, credentials: str, spreadsheet_id: str, sheet_name: str = "", header_row: int = 1,
                 by: str = "day"):
        gc = gspread.service_account(credentials, http_client=gspread.BackOffHTTPClient)
        self.book = gc.open_by_key(spreadsheet_id)
        self.fixed, self.header_row, self.by, self.tabs = sheet_name, header_row, by, {}

    def name(self, day: str) -> str:
        return self.fixed or tab_name(day, self.by)

    def tab(self, day: str) -> "Sheet":
        name = self.name(day)
        if name not in self.tabs:
            try:
                ws = self.book.worksheet(name)
            except gspread.WorksheetNotFound:
                if self.fixed:
                    raise
                ws = self.book.add_worksheet(name, rows=200, cols=len(COLUMNS))
            self.tabs[name] = Sheet(ws, self.header_row)
        return self.tabs[name]

    def forget(self, day: str):
        """Xatodan keyin varaq qayta qidiriladi (uni kimdir o'chirgan yoki nomini o'zgartirgan bo'lishi mumkin)."""
        self.tabs.pop(self.name(day), None)


class Sheet:
    """Bitta varaq."""

    def __init__(self, ws, header_row: int = 1):
        self.ws, self.header_row = ws, header_row

    # -- ichki
    def _load(self):
        """(ustunlar, barcha qiymatlar). Yetishmagan sarlavhalarni o'ng tomonga qo'shadi."""
        vals = self.ws.get_values(value_render_option=ValueRenderOption.unformatted)
        head = [norm(x).strip() for x in vals[self.header_row - 1]] if len(vals) >= self.header_row else []
        fresh = not any(head)  # bo'sh jadval: sarlavhani o'zimiz chiroyli qilib yaratamiz
        cols = {}
        for f, (_, aliases) in COLUMNS.items():
            for a in aliases:
                if a in head:
                    cols[f] = head.index(a)
                    break
        new = [f for f in COLUMNS if f not in cols]
        if new:
            width = max((len(v) for v in vals), default=0)
            if width + len(new) > self.ws.col_count:
                self.ws.resize(cols=width + len(new))
            if self.header_row > self.ws.row_count:
                self.ws.resize(rows=self.header_row)
            for i, f in enumerate(new):
                cols[f] = width + i
            a1 = rowcol_to_a1(self.header_row, width + 1)
            self.ws.batch_update([{"range": a1, "values": [[COLUMNS[f][0] for f in new]]}],
                                 value_input_option=ValueInputOption.raw)
            if "id" in new:
                self._hide(cols["id"])
            if fresh:
                self._style_header(width + len(new))
        return cols, vals

    def _style_header(self, ncols):
        """Qalin, rangli, qotirilgan sarlavha va ustun kengliklari. Faqat bo'sh jadvalda: tayyor jadval buzilmaydi."""
        sid, r = self.ws.id, self.header_row - 1
        self.ws.spreadsheet.batch_update({"requests": [
            {"repeatCell": {
                "range": {"sheetId": sid, "startRowIndex": r, "endRowIndex": r + 1,
                          "startColumnIndex": 0, "endColumnIndex": ncols},
                "cell": {"userEnteredFormat": {"textFormat": {"bold": True}, "backgroundColor": HEAD,
                                               "horizontalAlignment": "CENTER"}},
                "fields": "userEnteredFormat(textFormat,backgroundColor,horizontalAlignment)"}},
            {"updateSheetProperties": {
                "properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": self.header_row}},
                "fields": "gridProperties.frozenRowCount"}},
            *({"updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                "properties": {"pixelSize": w}, "fields": "pixelSize"}}
              for i, w in enumerate([90, 230, 100, 80, 140, 110, 100, 120, 160][:ncols])),
        ]})

    def _hide(self, col):
        self.ws.spreadsheet.batch_update({"requests": [{"updateDimensionProperties": {
            "range": {"sheetId": self.ws.id, "dimension": "COLUMNS", "startIndex": col, "endIndex": col + 1},
            "properties": {"hiddenByUser": True}, "fields": "hiddenByUser"}}]})

    @staticmethod
    def _cell(vals, r, c):
        return vals[r][c] if r < len(vals) and c < len(vals[r]) else ""

    def _index(self, cols, vals) -> dict[str, int]:
        return {str(self._cell(vals, r, cols["id"])): r
                for r in range(self.header_row, len(vals)) if self._cell(vals, r, cols["id"])}

    def _write(self, cols, changes: list[tuple[int, dict]]):
        data = [{"range": rowcol_to_a1(r + 1, cols[f] + 1), "values": [[v]]}
                for r, fields in changes for f, v in fields.items()]
        if data:  # RAW: "=..." bilan boshlangan matn formula bo'lib ketmaydi
            self.ws.batch_update(data, value_input_option=ValueInputOption.raw)

    def _paint(self, cols, rows: list[int], red: bool):
        cell = {"userEnteredFormat": {"backgroundColor": RED}} if red else {}
        self.ws.spreadsheet.batch_update({"requests": [{"repeatCell": {
            "range": {"sheetId": self.ws.id, "startRowIndex": r, "endRowIndex": r + 1,
                      "startColumnIndex": 0, "endColumnIndex": max(cols.values()) + 1},
            "cell": cell, "fields": "userEnteredFormat.backgroundColor"}} for r in rows]})

    # -- tashqi. keys: BOT_ID qiymatlari
    def append(self, rows: list[dict]):
        """Yangi pasportlar. Oldin yozilgan ID qayta yozilmaydi (qayta urinish xavfsiz)."""
        cols, vals = self._load()
        have = self._index(cols, vals)
        rows = [r for r in rows if r["id"] not in have]
        if not rows:
            return
        last = self.header_row - 1
        for r in range(self.header_row, len(vals)):
            if any(self._cell(vals, r, c) != "" for c in cols.values()):
                last = r
        if last + 1 + len(rows) > self.ws.row_count:
            self.ws.resize(rows=last + 1 + len(rows) + 200)
        self._write(cols, [(last + 1 + i, {k: v for k, v in r.items() if v != ""}) for i, r in enumerate(rows)])

    def update(self, changes: dict[str, dict]) -> int:
        cols, vals = self._load()
        idx = self._index(cols, vals)
        found = [(idx[k], f) for k, f in changes.items() if k in idx]
        self._write(cols, found)
        return len(found)

    def refuse(self, keys: list[str]) -> list[str]:
        cols, vals = self._load()
        idx = self._index(cols, vals)
        keys = [k for k in keys if k in idx]
        if keys:
            self._write(cols, [(idx[k], {"status": REFUSED}) for k in keys])
            self._paint(cols, [idx[k] for k in keys], True)
        return keys

    def restore(self, keys: list[str]) -> list[str]:
        cols, vals = self._load()
        idx = self._index(cols, vals)
        keys = [k for k in keys if k in idx]
        if keys:
            self._write(cols, [(idx[k], {"status": PAID if self._cell(vals, idx[k], cols["paid"]) != "" else ""})
                               for k in keys])
            self._paint(cols, [idx[k] for k in keys], False)
        return keys

    def pay(self, keys: list[str], split, explicit: bool, fix: bool, undo: dict | None = None,
            last: dict | None = None) -> list[tuple]:
        """split(n) -> n ta Money. Ism aytilmagan bo'lsa otkaz bo'lganlar hisobga olinmaydi.

        undo: {key: [Money]} shu xabar oldin yozgan summalar (edit): ular ayirilib, o'rniga yangisi yoziladi.
        last: {key: bot oxirgi yozgan qiymat}. Katak undan farq qilsa, uni odam o'zgartirgan: Stale.
        Qaytadi: [(key, yangi qiymat, Money yoki None (faqat ayirilgan), eski qiymat)]"""
        undo, last = undo or {}, last or {}
        cols, vals = self._load()
        idx = self._index(cols, vals)
        paid = lambda k: self._cell(vals, idx[k], cols["paid"])
        refused = lambda k: self._cell(vals, idx[k], cols["status"]) == REFUSED
        keys = [k for k in keys if k in idx]
        if not explicit:
            keys = [k for k in keys if not refused(k) or k in undo] or keys
        base = {}
        for k in undo:
            if k not in idx or (fix and k in keys):
                continue
            if paid(k) != last.get(k):
                raise Stale(k)
            try:
                base[k] = sub_from_cell(paid(k), undo[k])
            except ValueError as e:
                raise Stale(k) from e
        out, changes, was_red = [], [], []
        parts: list[Money] = split(len(keys)) if keys else []
        for k, m in zip(keys, parts):
            new = add_to_cell(base.get(k, paid(k)), m, fix)
            out.append((k, new, m, paid(k)))
            if refused(k) and k in undo:  # to'lovdan keyin otkaz bo'lgan: summa tuzatiladi, otkaz qoladi
                changes.append((idx[k], {"paid": new}))
                continue
            changes.append((idx[k], {"paid": new, "status": PAID}))
            if refused(k):
                was_red.append(idx[k])
        for k, new in base.items():
            if k not in keys:
                out.append((k, new, None, paid(k)))
                changes.append((idx[k], {"paid": new} if new != "" or refused(k) else {"paid": new, "status": ""}))
        # Rang oldin: summa yozilgach xato chiqsa, qayta yuborish pulni ikki marta qo'shib qo'yardi
        if was_red:
            self._paint(cols, was_red, False)
        self._write(cols, changes)
        return out
