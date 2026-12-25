"""Pasport rasmi/PDF dan ism-familiyani bepul, oflayn o'qish.

Tesseract OCR pasport pastidagi mashina o'qiydigan zonani (MRZ) o'qiydi:
    P<UZBKARIMOV<<ANVAR<<<<<<<<<<<<<<<<<<<<<<<<<
    AA12345674UZB9001015M3001014<<<<<<<<<<<<<<06
Ikkinchi qatordagi nazorat raqamlari to'g'ri chiqsa, o'qish ishonchli hisoblanadi.
Pul to'lanmaydi, rasm internetga yuborilmaydi.
"""
import asyncio
import io
import re
from pathlib import Path

import pypdfium2 as pdfium
import pytesseract
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from . import config
from .parser import norm

register_heif_opener()

_WIN_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
pytesseract.pytesseract.tesseract_cmd = (
    config.TESSERACT_CMD or (str(_WIN_TESSERACT) if _WIN_TESSERACT.is_file() else "tesseract"))

_OCR = "--oem 1 --psm {} -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<"
# Pasport shrifti (OCR-B) uchun o'rgatilgan model: https://github.com/Shreeshrii/tessdata_ocrb
_TESSDATA = Path(__file__).with_name("tessdata")
# pytesseract Windowsda qo'shtirnoqni tushunmaydi, shuning uchun bo'sh joyli yo'lda model ishlatilmaydi
_OCRB = (_TESSDATA / "ocrb.traineddata").is_file() and " " not in str(_TESSDATA)
_TO_DIGIT = str.maketrans("OQDILZSBGT", "0001125867")
_TO_LETTER = str.maketrans("012586", "OIZSBG")
MAX_PDF_PAGES = 10


class BadFile(Exception):
    """Qayta urinish foyda bermaydigan fayl."""


def _letters(s: str) -> str:
    return re.sub(r"[^a-z]", "", norm(s))


def mrz_agrees(surname: str, given: str, mrz: str) -> bool:
    """Ko'rinadigan ism MRZ qatoriga mosmi. MRZ bo'lmasa tekshirib bo'lmaydi -> True."""
    mrz = mrz.upper().replace(" ", "")
    if "<<" not in mrz:
        return True
    want = _letters(surname) + _letters(given)
    got = _letters(re.sub(r"^[PIA][A-Z<][A-Z]{3}(?=.*<<)", "", mrz))
    return bool(got) and (want.startswith(got) or got.startswith(want))


def to_rows(data: dict) -> list[dict]:
    rows = []
    for p in data["passports"]:
        sur, giv = p["surname"].strip(), p["given_names"].strip()
        name = f"{sur} {giv}".strip().upper()
        ok = bool(sur and giv and p["readable"] and mrz_agrees(sur, giv, p["mrz_name"]))
        rows.append({"name": name or "O'QILMADI", "ok": ok})
    return rows


# ---------------- MRZ matnini tahlil qilish (OCR'siz ham test qilinadi)

def check_digit(s: str) -> str:
    total = 0
    for i, c in enumerate(s):
        v = int(c) if c.isdigit() else ord(c) - 55 if "A" <= c <= "Z" else 0
        total += v * (7, 3, 1)[i % 3]
    return str(total % 10)


def _digits(s: str) -> str:
    return s.translate(_TO_DIGIT)


def _names(field: str) -> tuple[str, str]:
    """'KARIMOV<<ANVAR<BEK<<<<' -> ('KARIMOV', 'ANVAR BEK')."""
    field = field.translate(_TO_LETTER)
    field = re.sub(r"<[<K]*$", "", field)  # oxiridagi to'ldiruvchilar (OCR '<' ni K deb o'qishi mumkin)
    sur, _, giv = field.partition("<<")
    clean = lambda s: " ".join(x for x in re.sub(r"[^A-Z]", "<", s).split("<") if x)
    return clean(sur), clean(giv)


def _fixed(line: str, n: int) -> str | None:
    if abs(len(line) - n) > 1:
        return None
    return (line + "<")[:n]


def _td3(l1: str, l2: str) -> dict | None:
    """Pasport: 2 qator x 44 belgi."""
    if not l1.startswith("P") or "<<" not in l1[5:]:
        return None
    sur, giv = _names(l1[5:])
    if not sur:
        return None
    ok = False
    l2 = _fixed(l2, 44)
    if l2:
        doc, dob, exp = l2[0:9], _digits(l2[13:19]), _digits(l2[21:27])
        cds = _digits(l2[9] + l2[19] + l2[27] + l2[43])
        ok = (check_digit(doc) == cds[0] and check_digit(dob) == cds[1] and check_digit(exp) == cds[2]
              and check_digit(l2[0:10] + dob + cds[1] + exp + cds[2] + l2[28:43]) == cds[3])
    return {"surname": sur, "given_names": giv, "mrz_name": "", "readable": ok and bool(giv)}


def _td1(l1: str, l2: str, l3: str) -> dict | None:
    """ID karta: 3 qator x 30 belgi, ism uchinchi qatorda."""
    if l1[:1] not in ("I", "A", "C") or "<<" not in l3:
        return None
    sur, giv = _names(l3)
    if not sur:
        return None
    ok = False
    l1, l2 = _fixed(l1, 30), _fixed(l2, 30)
    if l1 and l2:
        dob, exp = _digits(l2[0:6]), _digits(l2[8:14])
        cds = _digits(l1[14] + l2[6] + l2[14] + l2[29])
        ok = (check_digit(l1[5:14]) == cds[0] and check_digit(dob) == cds[1] and check_digit(exp) == cds[2]
              and check_digit(l1[5:14] + cds[0] + l1[15:30] + dob + cds[1] + exp + cds[2] + l2[18:29]) == cds[3])
    return {"surname": sur, "given_names": giv, "mrz_name": "", "readable": ok and bool(giv)}


def parse_mrz(text: str) -> list[dict]:
    """OCR matnidan barcha pasport/ID karta yozuvlarini topadi."""
    lines = [re.sub(r"[^A-Z0-9<]", "", ln.upper()) for ln in text.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 25]
    found, i = [], 0
    while i < len(lines):
        ln = lines[i]
        p = None
        if 38 <= len(ln) <= 48 and i + 1 < len(lines):
            p = _td3(ln, lines[i + 1])
            step = 2
        if p is None and 26 <= len(ln) <= 34 and i + 2 < len(lines):
            p = _td1(ln, lines[i + 1], lines[i + 2])
            step = 3
        if p:
            found.append(p)
            i += step
        else:
            i += 1
    return found


# ---------------- Rasm bilan ishlash

def _prepare(img: Image.Image) -> Image.Image:
    img = ImageOps.autocontrast(img.convert("L"))
    scale = 2000 / max(img.size)
    if scale < 1 or scale > 1.3:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    return img


def _score(ps: list[dict]) -> tuple[int, int]:
    return sum(p["readable"] for p in ps), len(ps)


def _confirm(main: list[dict], other: list[dict]) -> list[dict]:
    """Ismda nazorat raqami yo'q: ikkinchi o'qishda ham aynan shunday chiqmasa, ishonchsiz deb belgilanadi."""
    seen = {(p["surname"], p["given_names"]) for p in other}
    return [dict(p, readable=p["readable"] and (p["surname"], p["given_names"]) in seen) for p in main]


def _ocr(img: Image.Image, lang: str, psm: int) -> list[dict]:
    extra = f"--tessdata-dir {_TESSDATA.as_posix()} " if lang == "ocrb" else ""
    return parse_mrz(pytesseract.image_to_string(img, lang=lang, config=extra + _OCR.format(psm)))


_ROTATE = {0: None, 180: Image.Transpose.ROTATE_180, 90: Image.Transpose.ROTATE_90, 270: Image.Transpose.ROTATE_270}


def read_image(img: Image.Image) -> list[dict]:
    """Rasmni 4 tomonga burib, ikki xil model bilan o'qiydi va eng yaxshi natijani qaytaradi."""
    img = _prepare(img)
    best: list[dict] = []
    for t in _ROTATE.values():
        rot = img.transpose(t) if t else img
        # OCR-B modeli pasport harflarini aniqroq o'qiydi: u asosiy, inglizcha model tekshiruvchi
        a = _ocr(rot, "ocrb", 6) if _OCRB else _ocr(rot, "eng", 6)
        b = _ocr(rot, "eng", 6) if _OCRB else _ocr(rot, "eng", 11)
        if not (a or b):
            b = _ocr(rot, "eng", 11) if _OCRB else []  # siyrak matn rejimi, oxirgi urinish
            if not b:
                continue
        main, other = (a, b) if _score(a) >= _score(b) else (b, a)
        ps = _confirm(main, other)
        if _OCRB and not all(p["readable"] for p in ps) and any(p["readable"] for p in main):
            ps = _confirm(main, other + _ocr(rot, "eng", 11))  # kelishmasa, uchinchi fikr
        if _score(ps) > _score(best) or not best:
            best = ps
        if all(p["readable"] for p in ps):
            break
    return best


def _images(raw: bytes, is_pdf: bool) -> list[Image.Image]:
    if is_pdf:
        try:
            pdf = pdfium.PdfDocument(raw)
            return [pdf[i].render(scale=200 / 72).to_pil() for i in range(min(len(pdf), MAX_PDF_PAGES))]
        except Exception as e:
            raise BadFile(f"PDF ochilmadi: {type(e).__name__}") from e
    try:
        return [ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")]
    except Exception as e:
        raise BadFile(f"rasm ochilmadi: {type(e).__name__}") from e


def read_file(raw: bytes, is_pdf: bool) -> list[dict]:
    found = []
    for img in _images(raw, is_pdf):
        found += read_image(img)
    return to_rows({"passports": found})


class Reader:
    async def read(self, raw: bytes, is_pdf: bool) -> list[dict]:
        return await asyncio.to_thread(read_file, raw, is_pdf)
