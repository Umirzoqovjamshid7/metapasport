"""Izoh (caption) va reply matnlarini tushunish. Tarmoqqa chiqmaydi."""
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

_CYR = dict(zip("абвгдезийклмнопрстуфхыэўқғҳ", "abvgdeziyklmnoprstufxieoqgh"))
_CYR.update({"ж": "j", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ь": "",
             "ё": "yo", "ю": "yu", "я": "ya"})
_APOS = "'`’‘ʻʼ´ʹ"


def norm(s: str) -> str:
    """Kichik harf, kirill -> lotin, apostroflarsiz."""
    return "".join("" if c in _APOS else _CYR.get(c, c) for c in str(s).lower())


def _alike(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.84


_MONTHS = ("yanvar|fevral|mart|aprel|may|iyun|iyul|avgust|sentabr|sentyabr|oktabr|oktyabr|"
           "noyabr|dekabr|yanvarya|fevralya|marta|aprelya|maya|iyunya|iyulya|avgusta|"
           "sentyabrya|oktyabrya|noyabrya|dekabrya")
_DATE = re.compile(
    rf"(?<![\d.])\d{{1,2}}[./-]\d{{1,2}}(?:[./-]\d{{2,4}})?(?![\d])(?!\s*-?\s*kun)"
    rf"|(?<!\d)\d{{1,2}}\s*-?\s*(?:{_MONTHS})\b")
_DAYS = re.compile(
    r"(?<![\d.])((?:\d{1,2}\s*[/,-]\s*)*\d{1,2})\s*-?\s*(?:kun|dney|dnya|dnev|den\b|dn\b|day)\w*")
_PHONE = re.compile(r"\+?998[\s()-]*\d{2}[\s()-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}|\+?\d{9,}")
_COUNT = re.compile(r"(?<!\d)\d{1,2}\s*-?\s*(?:ta(?!shla)|tasi|kishi|kishilik|nafar|odam|chelovek|pasport)\w*\b")
_REF = re.compile(r"[#№]\s*(\d{1,2})(?!\d)")
_MONEY = re.compile(
    r"(?<![\d.,])(\$)?\s*(\d{1,3}(?:[ .,]\d{3})+(?!\d)|\d+(?:[.,]\d{1,2})?(?!\d))"
    r"\s*(mln|million|ming|tisyach|tis|k\b)?\w*\s*(\$|usd|dollar|dollor|dol\b|som|sum|uzs)?")


@dataclass(frozen=True)
class Money:
    amount: float
    cur: str  # "usd" | "uzs"


def find_money(text: str) -> list[Money]:
    """norm() qilingan matndan summalar. Sana, telefon, '7 kunlik', '3 ta' hisobga olinmaydi."""
    for rx in (_PHONE, _DAYS, _DATE, _COUNT, _REF):
        text = rx.sub(" ; ", text)
    out = []
    for pre, num, mult, cur in _MONEY.findall(text):
        if re.fullmatch(r"\d{1,3}(?:[ .,]\d{3})+", num):
            val = float(re.sub(r"[ .,]", "", num))
        else:
            val = float(num.replace(",", "."))
        if mult in ("mln", "million"):
            val *= 1_000_000
        elif mult:
            val *= 1000
        if pre or cur.startswith(("$", "usd", "dol")):
            c = "usd"
        elif cur or mult in ("mln", "million", "ming") or val >= 100_000:
            c = "uzs"
        else:
            c = "usd"
        if val >= 10:
            out.append(Money(round(val, 2), c))
    return out


def fmt(m: Money):
    """Jadval katagi uchun: dollar - son, so'm - matn."""
    v = int(m.amount) if m.amount == int(m.amount) else m.amount
    return v if m.cur == "usd" else f"{v:,}".replace(",", " ") + " so'm"


# ---------------------------------------------------------------- izoh

_STOP = set("""kun kunlik kunli narx narxi narhi narxlari usd dollar dollor som sum uzs mln ming ta kishi kishilik
nafar odam umra umraga uchish uchadi reys sana sanasi operator operatori menejer menedjer manager pasport passport
pasporti pasportlar turi paket tarif summa pul puli tashladi tashlagan tashlab toladi tolandi tolagan tolov tolovi
qildi qilgan tushdi berdi otkaz atkaz otkazi boldi bolgan hammasi hamma jami bular bu shu shular klient klientlar
mijoz mijozlar har biri biridan dan uchun bilan va emas bekor tuzat tuzatish ha yana qolgan qolgani avans zaklad
zadatok predoplata oplata oplatil oplachen oplatili dney dnya dnev den viza vizasi vip standart ekonom econom
komfort comfort lux lyuks mehmonxona otel hotel makka madina madinah toshkent bugun kecha ertaga edi ekan
plastik naqd karta kartaga click payme aka opa rahmat umumiy""".split()) | set(_MONTHS.split("|"))
_WORD = re.compile(rf"[^\W\d_](?:[^\W\d_]|[{_APOS}])*")


@dataclass
class Caption:
    days: str = ""
    price: object = ""
    operator: str = ""
    date: str = ""


def _words(text: str) -> list[str]:
    return _WORD.findall(text)


def known_operator(text: str, operators: list[str]) -> str:
    toks = [norm(w) for w in _words(text)]
    best, best_key = "", (0, -1)
    for op in operators:
        parts = [norm(p) for p in op.split()]
        hits = [i for p in parts for i, t in enumerate(toks) if _alike(p, t)]
        n = sum(any(_alike(p, t) for t in toks) for p in parts)
        if n and (n, max(hits)) > best_key:
            best, best_key = op, (n, max(hits))
    return best


def parse_caption(text: str, operators: list[str]) -> Caption:
    t = norm(text or "")
    c = Caption()
    if not t.strip():
        return c
    days = []
    for m in _DAYS.finditer(t):
        days += re.findall(r"\d+", m.group(1))
    c.days = " / ".join(dict.fromkeys(days))
    dates = [m.group(0).strip() for m in _DATE.finditer(_DAYS.sub(" ; ", _PHONE.sub(" ; ", t)))]
    c.date = ", ".join(dict.fromkeys(dates))
    prices = [fmt(m) for m in find_money(t) if m.amount >= 100]
    prices = list(dict.fromkeys(prices))
    c.price = prices[0] if len(prices) == 1 else " / ".join(map(str, prices))

    c.operator = caption_operator(text, operators)
    return c


def _free_name(text: str) -> list[str]:
    """Izohdagi raqam va xizmat so'zlaridan tashqari qolgan so'zlar (oxirgi shunday qatordan)."""
    for line in reversed(text.splitlines()):
        left = [w for w in _words(line) if norm(w) not in _STOP and len(w) > 2]
        if left:
            return left[:3]
    return []


def _pretty(words: list[str]) -> str:
    """'nodira ALIYEVA' -> 'Nodira Aliyeva', kirill -> lotin: jadvalda bir xil ko'rinsin."""
    out = []
    for w in words:
        if re.search(r"[а-яёўқғҳ]", w, re.I):
            w = norm(w)
        if w.islower() or w.isupper():
            w = w[:1].upper() + w[1:].lower()
        out.append(w)
    return " ".join(out)


def caption_operator(text: str, operators: list[str]) -> str:
    """Operator har doim izohdan olinadi. OPERATORS ro'yxati majburiy emas: u faqat qisqa yozilgan
    ismni to'liq qilish uchun ("jasmin" -> "Jasmin Akmalova"). Ro'yxatda yo'q operator ham yoziladi."""
    m = re.search(r"(?:operator|оператор|menejer|менеджер|manager)\w*\s*[:\-–]?\s*([^\n,;|]+)", text, re.I)
    src = m.group(1) if m else text
    free = _free_name(src)
    known = (known_operator(src, operators) if m else "") or known_operator(text, operators)
    if known:
        parts = [norm(p) for p in known.split()]
        matched = sum(any(_alike(p, norm(w)) for w in free) for p in parts)
        extra = [w for w in free if not any(_alike(norm(w), p) for p in parts)]
        # "Jasmin Karimova" != "Jasmin Akmalova": ism bir xil, familiya boshqa -> bu boshqa operator
        if free and matched < len(parts) and extra and all(w[:1].isupper() for w in extra):
            known = ""
    return known or _pretty(free)


# ---------------------------------------------------------------- keyin to'ldirish

# Guruhdagi oddiy gaplar: operator ismi deb olinmasin
_CHAT = set("""ok okay oke xop hop mayli yaxshi zor super klass tushunarli tushundim tushundik kerak bor yoq yok
hozir kutamiz kuting tekshir tekshiring tekshirib bilmadim nima nega qachon qayerda salom assalomu alaykum xayr
tayyor qabul olindi oldim keldi ketdi yubordim yubordik qara qarang mana manavi shunaqa boladi bolsin ishonch
gap yangi eski hali endi kimni kim""".split())


def looks_like_name(text: str, passengers: list[str] = ()) -> bool:
    """'Sardor' yoki 'Malika Karimova' kabi qisqa ism. 'rahmat', 'ok', yo'lovchi ismi - emas."""
    if re.search(r"[\d?!]", text):
        return False
    words = _words(text)
    if not 1 <= len(words) <= 3 or any(len(w) < 3 for w in words):
        return False
    toks = [norm(w) for w in words]
    if any(t in _STOP or t in _CHAT for t in toks):
        return False
    people = {norm(w) for p in passengers for w in _words(p)}
    return not any(_alike(t, p) for t in toks for p in people)


def fill_fields(text: str, operators: list[str], have: dict, passengers: list[str] = ()) -> dict:
    """Pasportga keyin reply qilib yozilgan ma'lumot: {maydon: qiymat}. Bo'sh = bu to'ldirish emas.

    Operator istalgan paytda, bosqichma-bosqich yozishi mumkin:
      "7 kunlik 1100 Sardor" | "Sardor" | "narxi 1100" | "1100 Sardor" | "25.01.2027" | "operator: Malika"
    have: shu pasportlar uchun allaqachon ma'lum maydonlar (izohdan yoki oldingi reply'dan).
    """
    t = norm(text or "")
    if not t.strip() or "?" in t or parse_command(text):
        return {}
    cap = parse_caption(text, operators)
    out = {}
    if cap.days:
        out["days"] = cap.days
    if cap.date:
        out["date"] = cap.date
    if cap.price != "" and (cap.days or re.search(r"narx|tsena|summa|paket", t) or not have.get("price")):
        out["price"] = cap.price
    if cap.operator:
        explicit = re.search(r"operator|menejer|manager", t)
        if out or explicit or cap.operator in operators:
            out["operator"] = cap.operator
        elif not have.get("operator") and looks_like_name(text, passengers):
            out["operator"] = cap.operator  # operator yo'q edi, qisqa ism yozildi -> shu operator
    return out


# ---------------------------------------------------------------- reply

_RESTORE = re.compile(r"otkaz\w*\s+(?:emas|bekor)|\btikla")
_REFUSE = re.compile(r"\b(?:otkaz|atkaz|otmen|bekor|rad et|refus|cancel)")
_NOT_PAID = re.compile(
    r"\w+ma(?:di|gan|pti|yapti|ydi)\w*\b|\b(?:tashla|tola|to|tush|ber)(?:ydi|adi|moqchi|sa|sin)\w*\b"
    r"|moqchi|ertaga|\bne oplat")
_PAID = re.compile(
    r"\b(?:tashla(?:di|gan|b|shdi)|tola(?:di|ndi|gan|b|shdi)|tolov|tushdi|tushgan|berdi|bergan|oldi[mk]"
    r"|pul|oplat|oplach|zaplat|paid|predoplat|avans|zadatok|zaklad|tuzat|qildi)")
_FIX = re.compile(r"\btuzat")
_EACH = re.compile(r"\bhar\b|\d\s*(?:\$|usd|dollar|som|ming|mln)?\s*dan\b|\bbiridan\b")


@dataclass
class Command:
    kind: str  # refuse | restore | pay | ask
    money: Money | None = None
    each: bool = False
    fix: bool = False
    ask: str = ""


def parse_command(text: str) -> Command | None:
    t = norm(text or "")
    if not t.strip() or "?" in t:
        return None
    if _RESTORE.search(t):
        return Command("restore")
    if _REFUSE.search(t):
        if re.search(r"\botkaz\w*\s+(?:qilma|bolma)", t):
            return None
        if _COUNT.search(t):
            return Command("ask", ask="Qaysi biri otkaz? Ismini yoki raqamini yozing, masalan: №2 otkaz")
        return Command("refuse")
    if _NOT_PAID.search(t):
        return None
    money = find_money(t)
    bare = not [w for w in _words(t) if w not in ("usd", "dollar", "dollor", "som", "sum", "uzs", "mln",
                                                 "million", "ming", "dan", "k")]
    if not _PAID.search(t) and not (bare and money and not _DAYS.search(t) and not _DATE.search(t)):
        return None
    if not money:
        if re.search(r"\b(?:pul|tolov)\w*\s+(?:tashla|qil|tush|ber)|\b(?:tashladi|toladi|tolandi|oplat)", t):
            return Command("ask", ask="Summasini ham yozing, masalan: 1100 tashladi")
        return None
    if len(money) > 1:
        return Command("ask", ask="Bir nechta summa yozilgan. Bitta reply'da bitta summa yozing, "
                                  "masalan: №2 1100 tashladi")
    return Command("pay", money[0], bool(_EACH.search(t)), bool(_FIX.search(t)))


@dataclass
class Targets:
    idx: list[int] = field(default_factory=list)
    explicit: bool = False
    error: str = ""


def pick_targets(text: str, names: list[str], operators: list[str]) -> Targets:
    """Reply kimga tegishli: №2, ism yoki (hech kim aytilmasa) hammasi."""
    everyone = Targets(list(range(len(names))))
    refs = [int(x) for x in _REF.findall(norm(text))]
    if refs:
        if any(r < 1 or r > len(names) for r in refs):
            return Targets(error=f"Bunday raqam yo'q, ro'yxatda {len(names)} ta pasport bor.")
        return Targets(sorted({r - 1 for r in refs}), True)
    if len(names) < 2:
        return everyone
    name_toks = [[norm(w) for w in _words(n)] for n in names]
    op_toks = {norm(w) for o in operators for w in _words(o)}
    sure, vague, unknown = set(), [], []
    for w in _words(text):
        t = norm(w)
        if len(t) < 3 or t in _STOP or _REFUSE.search(t) or _PAID.search(t):
            continue
        hit = {i for i, toks in enumerate(name_toks) if t in toks} or \
              {i for i, toks in enumerate(name_toks) if any(_alike(t, x) for x in toks)}
        if len(hit) == 1:
            sure |= hit
        elif hit:
            vague.append(hit)
        elif w[0].isupper() and t not in op_toks:
            unknown.append(w)
    if any(not (v & sure) for v in vague):
        return Targets(error="Bu ismga bir nechta pasport mos keldi. Raqamini yozing, masalan: №2 otkaz")
    if unknown and not sure and len(unknown) >= 1 and not (len(unknown) == 1 and _words(text)[0] == unknown[0]
                                                           and len(_words(text)) == 1):
        return Targets(error=f"\"{' '.join(unknown)}\" ro'yxatda topilmadi. Raqamini yozing, masalan: №2 otkaz")
    return Targets(sorted(sure), True) if sure else everyone


# ---------------------------------------------------------------- to'lov katagi

def add_to_cell(old, new: Money, fix: bool = False):
    """Katakdagi eski summaga yangisini qo'shadi. Dollar va so'm aralashmaydi."""
    if fix or old in ("", None):
        return fmt(new)
    if isinstance(old, (int, float)):
        have = [Money(float(old), "usd" if old < 100_000 else "uzs")]
    else:
        have = []
        for part in str(old).split("+"):
            found = find_money(norm(part))
            if len(found) != 1:
                return f"{old} + {fmt(new)}"
            have += found
    total: dict[str, float] = {}
    for m in [*have, new]:
        total[m.cur] = round(total.get(m.cur, 0) + m.amount, 2)
    parts = [fmt(Money(v, c)) for c, v in total.items()]
    if len(parts) == 1:
        return parts[0]
    return " + ".join(f"{p}$" if not isinstance(p, str) else p for p in parts)


def sub_from_cell(old, gone: list[Money]):
    """Katakdan shu xabar oldin yozgan summalarni ayiradi (xabar edit qilinganda). Ajratib bo'lmasa ValueError."""
    if isinstance(old, (int, float)):
        have = [Money(float(old), "usd" if old < 100_000 else "uzs")]
    else:
        have = []
        for part in str(old).split("+"):
            found = find_money(norm(part))
            if len(found) != 1:
                raise ValueError(f"katakni o'qib bo'lmadi: {old}")
            have += found
    total: dict[str, float] = {}
    for m in have:
        total[m.cur] = total.get(m.cur, 0) + m.amount
    for m in gone:
        total[m.cur] = round(total.get(m.cur, 0) - m.amount, 2)
    if any(v < 0 for v in total.values()):
        raise ValueError(f"katakdagi summa kutilganidan kam: {old}")
    parts = [fmt(Money(v, c)) for c, v in total.items() if v]
    if len(parts) < 2:
        return parts[0] if parts else ""
    return " + ".join(f"{p}$" if not isinstance(p, str) else p for p in parts)


def split_money(m: Money, n: int) -> list[Money]:
    base = round(m.amount / n, 2) if m.cur == "usd" else m.amount // n
    parts = [base] * (n - 1)
    return [Money(p, m.cur) for p in [*parts, round(m.amount - sum(parts), 2)]]
