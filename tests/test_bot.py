import asyncio, io, os, sys, time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import metatravel.bot as B
from metatravel import config, passport
from metatravel.parser import *
from metatravel.passport import mrz_agrees, to_rows, parse_mrz
from metatravel.sheets import Book, Sheet, explain, tab_name
from metatravel.store import Store

OPS = ["Jasmin Akmalova", "Ziyoda", "Diyorlik Chorayev"]


@pytest.mark.parametrize("text,exp", [
    ("7 kunlik 1100 Jasmin Akmalova", ("7", 1100, "Jasmin Akmalova", "")),
    ("14 kunlik\nNarxi: 1500$\nZiyoda", ("14", 1500, "Ziyoda", "")),
    ("8-kunlik, 1 100 $, jasmin", ("8", 1100, "Jasmin Akmalova", "")),
    ("14 кунлик нархи 1500 Зиёда", ("14", 1500, "Ziyoda", "")),
    ("7kunlik 1,100 25.01.2027 Chorayev", ("7", 1100, "Diyorlik Chorayev", "25.01.2027")),
    ("7 kunlik 15-yanvar 1100 Nodira Aliyeva", ("7", 1100, "Nodira Aliyeva", "15-yanvar")),
    ("2 kishi 7 kunlik 1100 operator: Olim +998 90 123 45 67", ("7", 1100, "Olim", "")),
    ("1100 7 kunlik Ziyoda", ("7", 1100, "Ziyoda", "")),
    ("7/8 kunlik 1100/1500 Ziyoda", ("7 / 8", "1100 / 1500", "Ziyoda", "")),
    ("7 kunlik 14 000 000 so'm Ziyoda", ("7", "14 000 000 so'm", "Ziyoda", "")),
    ("", ("", "", "", "")),
])
def test_caption(text, exp):
    c = parse_caption(text, OPS)
    assert (c.days, c.price, c.operator, c.date) == exp


@pytest.mark.parametrize("text,ops,exp", [
    ("7 kunlik 1100 Jasmin Karimova", OPS, "Jasmin Karimova"),   # boshqa Jasmin, almashtirilmaydi
    ("7 kunlik 1100 Jasmin", OPS, "Jasmin Akmalova"),            # qisqa yozilgan -> ro'yxatdan to'liq
    ("7 kunlik 1100 Ziyoda Rahimova", OPS, "Ziyoda"),
    ("7 kunlik 1100 nodira ALIYEVA", OPS, "Nodira Aliyeva"),
    ("7 кунлик 1100 Нодира Алиева", OPS, "Nodira Alieva"),
    ("7 kunlik 1100 Jasmin yangi guruh", OPS, "Jasmin Akmalova"),
    ("10 kunlik 1200 Malika opa", [], "Malika"),                 # ro'yxat bo'sh bo'lsa ham ishlaydi
    ("7 kunlik 1100 Ziyoda", [], "Ziyoda"),
    ("operator: Sardor Aliyev, 7 kunlik 1100", [], "Sardor Aliyev"),
])
def test_any_operator(text, ops, exp):
    assert parse_caption(text, ops).operator == exp


PAX = ["KARIMOV ANVAR", "ALIYEVA LOLA"]


@pytest.mark.parametrize("text,have,exp", [
    ("Sardor", {}, {"operator": "Sardor"}),                        # ro'yxatda yo'q operator ham
    ("malika toshpulatova", {}, {"operator": "Malika Toshpulatova"}),
    ("Lola", {}, {}),                                              # yo'lovchi (ALIYEVA LOLA) ismiga o'xshaydi
    ("Sardor", {"operator": "Ziyoda"}, {}),                        # operator bor: oddiy gap deb olinadi
    ("operator: Sardor", {"operator": "Ziyoda"}, {"operator": "Sardor"}),  # aniq yozilsa almashtiradi
    ("Ziyoda", {"operator": "Sardor"}, {"operator": "Ziyoda"}),    # ro'yxatdagi operator
    ("narxi 1300", {"price": 1100}, {"price": 1300}),
    ("1100 Sardor", {}, {"price": 1100, "operator": "Sardor"}),
    ("7 kunlik", {}, {"days": "7"}),
    ("25.01.2027", {}, {"date": "25.01.2027"}),
    ("7 kunlik 1100 Nodira", {"operator": "Ziyoda"}, {"days": "7", "price": 1100, "operator": "Nodira"}),
    ("rahmat", {}, {}), ("ok", {}, {}), ("tushunarli", {}, {}), ("Sardor?", {}, {}),
    ("Anvar", {}, {}),                                             # yo'lovchi ismi, operator emas
    ("1100 tashladi", {}, {}), ("otkaz", {}, {}),                  # bular buyruq
    ("bugun Toshkentdan keldi hammasi joyida", {}, {}),
])
def test_fill_later(text, have, exp):
    assert fill_fields(text, OPS, have, PAX) == exp


def test_fill_step_by_step(monkeypatch):
    """Izohsiz pasport tashlanadi, operator keyin bosqichma-bosqich to'ldiradi."""
    monkeypatch.setattr(config, "OPERATORS", OPS); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    ws = FakeWS([], 5, 4)
    app, said, _ = make(ws, {"p": ["KARIMOV ANVAR", "ALIYEVA LOLA"]})
    msg = lambda i: NS(chat=NS(id=-1), message_id=i)
    cell = lambda r, t: ws.g[r][ws.g[0].index(t)] if ws.g[0].index(t) < len(ws.g[r]) else ""
    async def go():
        app.store.enqueue(-1, 10, "m10", 1, "p", 0, "", "25.12.2026", 0)
        for (c, g), m in app.store.due().items(): await app.process(c, g, m)
        assert cell(1, "Operator") == "" and len(ws.g) == 3
        assert await app.reply(msg(20), "m10", "Sardor")
        assert [cell(r, "Operator") for r in (1, 2)] == ["Sardor", "Sardor"]
        assert await app.reply(msg(21), "m10", "narxi 1300") and cell(2, "Narxi") == 1300
        assert await app.reply(msg(22), "m10", "10 kunlik") and cell(1, "Necha kunlik") == "10"
        assert not await app.reply(msg(23), "m10", "rahmat")
        assert not await app.reply(msg(24), "m10", "Malika")      # operator endi bor: oddiy gap
        assert cell(1, "Operator") == "Sardor"
        assert await app.reply(msg(25), "m10", "operator: Malika") and cell(1, "Operator") == "Malika"
        assert app.bot.reacts[(-1, 20)] == config.OK_REACTION and (-1, 23) not in app.bot.reacts
        # Eski pasportga reply qilib tashlangan yangi pasport rasmi to'ldirish emas, pasport bo'lib o'qiladi
        photo = NS(chat=NS(id=-1), message_id=26, photo=[NS(file_id="x")], document=None)
        assert not await app.reply(photo, "m10", "7 kunlik 1500 Ziyoda")
        assert cell(1, "Operator") == "Malika"
    asyncio.run(go())


@pytest.mark.parametrize("text,kind,amount", [
    ("otkaz", "refuse", None), ("Отказ бўлди", "refuse", None), ("отказ", "refuse", None),
    ("otkaz emas", "restore", None), ("1100", "pay", 1100), ("1100$ tashladi", "pay", 1100),
    ("pul tashladi 1 100", "pay", 1100), ("1100 доллар ташлади", "pay", 1100),
    ("50 tashladi", "pay", 50), ("3 ta pasport 90$ tashladi", "pay", 90),
    ("оплатил 500", "pay", 500), ("5 mln so'm to'ladi", "pay", 5_000_000), ("3 kishi 3300 tashladi", "pay", 3300),
    ("pul tashladi", "ask", None), ("2 kishi otkaz", "ask", None), ("500 va 600 tashladi", "ask", None),
    ("1100 tashlamadi", None, None), ("ertaga 1100 tashlaydi", None, None), ("pul tashladimi?", None, None),
    ("rahmat", None, None), ("7 kunlik 1100 Ziyoda", None, None), ("hali to'lamadi", None, None),
    ("25.12 da 1100 tashladi", "pay", 1100), ("1100 to'lov qildi", "pay", 1100), ("300 avans berdi", "pay", 300),
])
def test_command(text, kind, amount):
    c = parse_command(text)
    assert (c.kind if c else None) == kind
    assert (c.money.amount if c and c.money else None) == amount


def test_targets():
    n = ["KARIMOV ANVAR", "KARIMOVA DILNOZA", "ALIYEV O‘KTAM", "ALIYEV SARDOR"]
    f = lambda t: pick_targets(t, n, OPS)
    assert f("otkaz").idx == [0, 1, 2, 3]
    assert f("Anvar otkaz").idx == [0] and f("Дилноза отказ").idx == [1]
    assert f("№3 otkaz").idx == [2] and f("Aliyev Sardor 1100 tashladi").idx == [3]
    assert f("Anvar va Sardor otkaz").idx == [0, 3]
    assert f("Aliyev otkaz").error and f("№9 otkaz").error and f("Botirov otkaz").error
    assert f("Ziyoda 1100 pul tashladi").idx == [0, 1, 2, 3]
    assert f("Otkaz boldi").idx == [0, 1, 2, 3] and f("Pul tashladi 1100").idx == [0, 1, 2, 3]


def test_cell():
    u = lambda x: Money(x, "usd")
    assert add_to_cell("", u(300)) == 300 and add_to_cell(300, u(800)) == 1100
    assert add_to_cell(300, u(900), True) == 900
    mix = add_to_cell(300, Money(5e6, "uzs"))
    assert mix == "300$ + 5 000 000 so'm"
    assert add_to_cell(mix, u(100)) == "400$ + 5 000 000 so'm"
    assert [m.amount for m in split_money(u(1000), 3)] == [333.33, 333.33, 333.34]


def test_mrz():
    assert mrz_agrees("KARIMOV", "ANVAR", "P<UZBKARIMOV<<ANVAR<<<<<")
    assert mrz_agrees("O‘KTAMOV", "ALI", "P<UZBOKTAMOV<<ALI<<<")
    assert not mrz_agrees("KARIMOV", "ANVAR", "P<UZBKARIMOV<<AKBAR<<<<<")
    r = to_rows({"passports": [{"surname": "", "given_names": "", "mrz_name": "", "readable": False}]})
    assert r == [{"name": "O'QILMADI", "ok": False}]


class FakeWS:
    """Google varag'ining xotiradagi nusxasi (A1 yozuvlari va rang)."""
    def __init__(self, vals=(), rows=5, cols=4):
        self.g = [list(r) for r in vals]; self.row_count, self.col_count, self.id = rows, cols, 0
        self.red, self.hidden, self.spreadsheet = set(), set(), self
        self.fail, self.styled, self.frozen = 0, set(), 0
    def get_values(self, value_render_option=None):
        return [list(r) for r in self.g]
    def resize(self, rows=None, cols=None):
        self.row_count, self.col_count = rows or self.row_count, cols or self.col_count
    def batch_update(self, data, value_input_option=None):
        if self.fail: self.fail -= 1; raise OSError("sheets")
        if isinstance(data, dict):
            for r in data["requests"]:
                if "repeatCell" in r:
                    i, cell = r["repeatCell"]["range"]["startRowIndex"], r["repeatCell"]["cell"]
                    if "textFormat" in cell.get("userEnteredFormat", {}): self.styled.add(i)
                    else: (self.red.add if cell else self.red.discard)(i)
                elif "updateSheetProperties" in r:
                    self.frozen = r["updateSheetProperties"]["properties"]["gridProperties"]["frozenRowCount"]
                elif r["updateDimensionProperties"]["properties"].get("hiddenByUser"):
                    self.hidden.add(r["updateDimensionProperties"]["range"]["startIndex"])
            return
        from gspread.utils import a1_to_rowcol
        for d in data:
            r, c = a1_to_rowcol(d["range"])
            for j, v in enumerate(d["values"][0]):
                assert r <= self.row_count and c + j <= self.col_count
                while len(self.g) < r: self.g.append([])
                row = self.g[r - 1]; row += [""] * (c + j - len(row)); row[c + j - 1] = v


class FakeBook:
    """Jadval fayli: varaqlar nomi bo'yicha, yangisi oxiriga qo'shiladi."""
    def __init__(self, tabs=None): self.tabs = dict(tabs or {})
    def worksheet(self, name):
        import gspread
        if name not in self.tabs: raise gspread.WorksheetNotFound(name)
        return self.tabs[name]
    def add_worksheet(self, name, rows, cols):
        self.tabs[name] = FakeWS([], rows, cols); return self.tabs[name]


def book(tabs, fixed="", by="day"):
    b = Book.__new__(Book); b.book, b.fixed, b.header_row, b.by, b.tabs = FakeBook(tabs), fixed, 1, by, {}
    return b


def make(ws, people, s=None):
    s = s or book({"T": ws}, fixed="T")
    said = []
    class TG:
        n = 1000
        async def download(self, fid): return io.BytesIO(fid.encode())
        async def send_message(self, chat, text, **k):
            assert chat in config.ADMIN_IDS, "guruhga hech narsa yozilmasligi kerak"
            TG.n += 1; said.append(text); return NS(message_id=TG.n)
        reacts = {}
        async def set_message_reaction(self, chat, mid, reaction):
            self.reacts[(chat, mid)] = reaction[0].emoji
    class R:
        fail = 0
        async def read(self, raw, pdf):
            if R.fail: R.fail -= 1; raise OSError("net")
            return [{"name": n, "ok": True} for n in people[raw.decode()]]
    return B.App(TG(), Store(":memory:"), s, R()), said, R


def col(ws, title):
    c = ws.g[0].index(title)
    return [r[c] if c < len(r) else "" for r in ws.g[1:]]


def test_flow(monkeypatch):
    monkeypatch.setattr(config, "OPERATORS", OPS); monkeypatch.setattr(B, "RETRY", [0, 0])
    monkeypatch.setattr(config, "ADMIN_IDS", {999})
    # Mavjud jadval: boshqa tartib va begona ustun
    ws = FakeWS([["Ism", "Telefon", "Pul tashladi", "Narxi"], ["ESKI MIJOZ", "90", 5, 1000]])
    app, said, R = make(ws, {"a": ["KARIMOV ANVAR"], "b": ["ALIYEV SARDOR"], "c": ["TOSHEVA LOLA"], "chek": []})

    async def go():
        for i, f in enumerate("abc"):
            app.store.enqueue(-1, 10 + i, "a1", 1, f, 0, "7 kunlik 1100 Ziyoda" if i == 0 else "", "25.12.2026", 0)
        async def tick():
            for (c, g), m in app.store.due().items(): await app.process(c, g, m)
        R.fail = 1; await tick()          # bittasi yiqildi, ikkitasi yozildi
        assert len(ws.g) == 4
        await tick()
        assert sorted(col(ws, "Ism")) == ["ALIYEV SARDOR", "ESKI MIJOZ", "KARIMOV ANVAR", "TOSHEVA LOLA"]
        rx = app.bot.reacts
        assert [rx[(-1, i)] for i in (10, 11, 12)] == [config.OK_REACTION] * 3  # har bir pasportga reaksiya
        assert col(ws, "Operator")[1:] == ["Ziyoda"] * 3 and col(ws, "Narxi")[1:] == [1100] * 3
        assert ws.g[1][:4] == ["ESKI MIJOZ", "90", 5, 1000] and len(ws.hidden) == 1
        at = lambda name, t: col(ws, t)[col(ws, "Ism").index(name)]
        msg = lambda i: NS(chat=NS(id=-1), message_id=i)
        assert await app.reply(msg(50), "a1", "Sardor otkaz")
        assert at("ALIYEV SARDOR", "Holat") == "Otkaz" and ws.red == {col(ws, "Ism").index("ALIYEV SARDOR") + 1}
        assert app.store.group_of(-1, 1001) is None  # bot guruhga xabar qoldirmaydi
        assert await app.reply(msg(51), app.store.group_of(-1, 11), "2200 tashladi")
        assert at("KARIMOV ANVAR", "Pul tashladi") == 1100 == at("TOSHEVA LOLA", "Pul tashladi")
        assert at("ALIYEV SARDOR", "Pul tashladi") == ""
        await app.reply(msg(51), "a1", "2200 tashladi")   # takror kelgan update
        assert at("KARIMOV ANVAR", "Pul tashladi") == 1100
        await app.reply(msg(52), "a1", "Anvar yana 200 tashladi")
        assert at("KARIMOV ANVAR", "Pul tashladi") == 1300
        await app.reply(msg(53), "a1", "Sardor otkaz emas"); assert not ws.red
        assert not await app.reply(msg(54), "a1", "rahmat")
        ws.fail = 1; await app.reply(msg(55), "a1", "otkaz")
        assert "❌" in said[-1] and not app.store.is_done(-1, 55)
        assert rx[(-1, 50)] == config.OK_REACTION and rx[(-1, 55)] == config.FAIL_REACTION
        await app.caption_edited(-1, 10, "8 kunlik 1500 Jasmin")
        assert col(ws, "Operator")[1:] == ["Jasmin Akmalova"] * 3 and col(ws, "Narxi")[1:] == [1500] * 3
        # Izohsiz pasport, keyin reply bilan to'ldirish; Sheets xatosi qatorni takrorlamaydi
        ws.fail = 1; app.store.enqueue(-1, 60, "m60", 1, "a", 0, "", "25.12.2026", 0)
        await tick(); await tick(); assert len(ws.g) == 6 and "Izohda yo'q" in said[-1]
        await app.reply(msg(61), "m60", "14 kunlik 1500 Diyorlik"); assert ws.g[5][3] == 1500
        n = len(said); app.store.enqueue(-1, 70, "m70", 1, "chek", 0, "", "25.12.2026", 0); await tick()
        assert len(ws.g) == 6 and len(said) == n and (-1, 70) not in rx  # chekka reaksiya qo'yilmaydi
    asyncio.run(go())
    print("\n---\n".join(said))


def test_empty_sheet():
    ws = FakeWS([], 5, 4)
    app, *_ = make(ws, {})
    app.sheet.tab("").append([{"id": str(i), "name": f"=N{i}", "days": "7"} for i in range(9)])
    assert ws.g[0][:3] == ["Sana", "Ism familiya", "Necha kunlik"] and len(ws.g) == 10
    assert ws.styled == {0} and ws.frozen == 1 and not ws.red  # bo'sh jadvalda sarlavha bezatiladi


def test_existing_sheet_not_restyled():
    ws = FakeWS([["Ism", "Narxi"]], 5, 4)
    s = Sheet.__new__(Sheet); s.ws, s.header_row = ws, 1
    s._load()
    assert not ws.styled and not ws.frozen and "BOT_ID" in ws.g[0]  # tayyor jadvalga tegilmaydi


def test_tab_per_day(monkeypatch):
    """Har sana o'z varag'iga: varaq yo'q bo'lsa ochiladi, reply o'sha sanadagi varaqqa yoziladi."""
    monkeypatch.setattr(config, "OPERATORS", OPS); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    old = FakeWS([["Ism", "Narxi"]], 5, 4)                     # 25-dekabr varag'i allaqachon bor
    b = book({"Sheet1": FakeWS(), "25.12.2026": old})
    app, said, _ = make(None, {"a": ["KARIMOV ANVAR"], "b": ["ALIYEV SARDOR"]}, b)
    async def go():
        app.store.enqueue(-1, 10, "m10", 1, "a", 0, "7 kunlik 1100 Ziyoda", "25.12.2026", 0)
        app.store.enqueue(-1, 20, "m20", 1, "b", 0, "10 kunlik 1500 Ziyoda", "26.12.2026", 0)
        for (c, g), m in app.store.due().items(): await app.process(c, g, m)
        assert list(b.book.tabs) == ["Sheet1", "25.12.2026", "26.12.2026"]   # yangisi pastga qo'shildi
        new = b.book.tabs["26.12.2026"]
        assert col(old, "Ism") == ["KARIMOV ANVAR"] and col(new, "Ism familiya") == ["ALIYEV SARDOR"]
        assert new.styled == {0} and not old.styled and "varaq: 26.12.2026" in said[-1]
        assert await app.reply(NS(chat=NS(id=-1), message_id=11), "m10", "otkaz")
        assert col(old, "Holat") == ["Otkaz"] and col(new, "Holat") == [""]
        del b.book.tabs["26.12.2026"]; new.fail = 9             # kimdir varaqni o'chirib yubordi
        assert await app.reply(NS(chat=NS(id=-1), message_id=21), "m20", "otkaz")
        assert "❌" in said[-1] and "26.12.2026" not in b.tabs    # keyingi safar qayta ochiladi
    asyncio.run(go())
    assert tab_name("26.12.2026", "month") == "Dekabr 2026" and tab_name("05.01.2027") == "05.01.2027"


def test_zaklad(monkeypatch):
    """Zaklad topigi: pasport "1100 tashladi" bilan qayta tashlanadi, bot ismni topib to'lovni yozadi."""
    monkeypatch.setattr(config, "OPERATORS", OPS); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    monkeypatch.setattr(B, "RETRY", [0, 0])
    b = book({})
    app, said, _ = make(None, {"a": ["KARIMOV ANVAR"], "b": ["ALIYEV SARDOR"], "c": ["TOSHEVA LOLA"],
                               "a2": ["KARIMOV ANVAP"], "x": ["BEGONA ODAM"], "chek": []}, b)
    pay = lambda t: col(b.book.tabs[t], "Pul tashladi")
    async def tick():
        for (c, g), m in app.store.due().items(): await app.process(c, g, m)
    async def go():
        app.store.enqueue(-1, 10, "m10", 1, "a", 0, "7 kunlik 1100 Ziyoda", "25.12.2026", 0)
        app.store.enqueue(-1, 11, "m11", 1, "b", 0, "7 kunlik 1100 Ziyoda", "26.12.2026", 0)
        app.store.enqueue(-1, 12, "m12", 1, "c", 0, "7 kunlik 1100 Ziyoda", "26.12.2026", 0)
        await tick()
        z = lambda i, f, cap, grp=None: app.store.enqueue(-1, i, grp or f"m{i}", 2, f, 0, cap, "27.12.2026", 0,
                                                          kind="pay")
        z(20, "b", "1100 tashladi"); await tick()
        assert pay("26.12.2026") == [1100, ""] and app.bot.reacts[(-1, 20)] == config.OK_REACTION
        assert "Zaklad yozildi" in said[-1] and "ALIYEV SARDOR: 1100" in said[-1]
        assert "27.12.2026" not in b.book.tabs                   # zaklad sanasi uchun varaq ochilmaydi
        z(21, "a2", "500$ tashladi"); await tick()                # OCR bir harfni adashtirdi
        assert pay("25.12.2026") == [500]
        z(22, "x", "1100 tashladi"); await tick()
        assert app.bot.reacts[(-1, 22)] == config.FAIL_REACTION and "BEGONA ODAM jadvalda topilmadi" in said[-1]
        z(23, "c", "rahmat"); await tick()
        assert app.bot.reacts[(-1, 23)] == config.FAIL_REACTION and "summa topilmadi" in said[-1]
        z(24, "chek", "1100 tashladi"); await tick()
        assert app.bot.reacts[(-1, 24)] == config.FAIL_REACTION and "pasport o'qilmadi" in said[-1]
        # Albom: 2 pasport, 2200 ikkiga bo'linadi; Sheets xatosida qayta urinish ikki marta yozmaydi
        b.book.tabs["26.12.2026"].fail = 1
        z(30, "b", "2200 tashladi", "a5"); z(31, "c", "", "a5"); await tick()
        assert pay("26.12.2026") == [1100, 1100] and app.store.is_pending(-1, "a5")  # Sardornikida xato
        await tick()
        assert pay("26.12.2026") == [2200, 1100] and not app.store.is_pending(-1, "a5")
        await tick(); assert pay("26.12.2026") == [2200, 1100]
    asyncio.run(go())
    rows = [{"name": "KARIMOV ANVAR", "k": 1}, {"name": "KARIMOV AKBAR", "k": 2}, {"name": "KARIMOV ANVAR BEK", "k": 3}]
    assert B.match_name("KARIMOV ANVAR", rows)["k"] == 1
    assert B.match_name("ANVAR BEK KARIMOV", rows)["k"] == 3
    assert B.match_name("KARIMOV AKBAP", rows)["k"] == 2
    assert B.match_name("KARIMOVA MALIKA", rows) is None and B.match_name("", rows) is None


def test_spreadsheet_id_from_url():
    assert config.sheet_id("https://docs.google.com/spreadsheets/d/1AbC-d_9/edit#gid=0") == "1AbC-d_9"
    assert config.sheet_id(" 1AbC-d_9 ") == "1AbC-d_9"


def test_explain():
    assert "credentials.json topilmadi" in explain(FileNotFoundError("credentials.json"))
    e = Exception("x"); e.response = NS(status_code=403)
    assert "client_email" in explain(e)
    e.response = NS(status_code=404); assert "topilmadi" in explain(e)
    e = Exception("Google Sheets API has not been used in project"); e.response = NS(status_code=403)
    assert "API yoqilmagan" in explain(e)


def test_numbers_stay():
    s = Store(":memory:")
    for k, m in (("b", 11), ("a", 10), ("b", 11)): s.add_passport(k, 1, "g", m, k)
    assert [p["name"] for p in s.passports(1, "g")] == ["b", "a"]


def test_telegram_dispatch(monkeypatch):
    """Haqiqiy Telegram update'lari aiogram orqali: topik filtri, albom, reply."""
    from aiogram import Bot
    from aiogram.types import Update
    monkeypatch.setattr(config, "CHAT_IDS", {-100}); monkeypatch.setattr(config, "TOPIC_IDS", {7})
    monkeypatch.setattr(config, "PAY_TOPIC_IDS", {9})
    monkeypatch.setattr(config, "OPERATORS", OPS); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    sent = []
    async def call(self, method, request_timeout=None):
        sent.append(method); return None
    monkeypatch.setattr(Bot, "__call__", call)
    ws = FakeWS([], 5, 4); app, said, _ = make(ws, {"p1": ["KARIMOV ANVAR"], "p2": ["ALIYEV SARDOR"]})
    def upd(i, topic=7, reply=None, **kw):
        m = {"message_id": i, "date": 1798176000, "chat": {"id": -100, "type": "supergroup"},
             "from": {"id": 5, "is_bot": False, "first_name": "Z"}, "message_thread_id": topic, "is_topic_message": True, **kw}
        if reply: m["reply_to_message"] = {"message_id": reply, "date": 1, "chat": m["chat"]}
        return Update.model_validate({"update_id": i, "message": m})
    ph = lambda f: [{"file_id": f, "file_unique_id": f, "width": 9, "height": 9}]
    async def go():
        bot = Bot("1:a")
        feed = lambda u: B.dp.feed_update(bot, u, app=app)
        await feed(upd(1, photo=ph("p1"), media_group_id="9", caption="7 kunlik 1100 Ziyoda"))
        await feed(upd(2, photo=ph("p2"), media_group_id="9"))
        await feed(upd(3, topic=8, photo=ph("p1")))      # boshqa topik
        assert not app.store.due()                        # albom kutilyapti
        app.store.db.execute("UPDATE messages SET next_try=0")
        due = app.store.due(); assert list(due) == [(-100, "a9")]
        for (c, g), m in due.items(): await app.process(c, g, m)
        assert len(ws.g) == 3
        await feed(upd(4, reply=2, text="Anvar otkaz")); assert ws.red == {1}
        await feed(upd(5, reply=1, photo=ph("chek"), caption="№2 1100 tashladi"))
        assert ws.g[2][ws.g[0].index("Pul tashladi")] == 1100 and not app.store.due()
        # Zaklad topigi (9): pasport qayta tashlanadi, reply bo'lsa ham to'lov ism bo'yicha topiladi
        await feed(upd(9, topic=9, reply=2, photo=ph("p1"), caption="1100 tashladi"))
        app.store.db.execute("UPDATE messages SET next_try=0")
        for (c, g), m in app.store.due().items(): await app.process(c, g, m)
        assert ws.g[1][ws.g[0].index("Pul tashladi")] == 1100 and len(ws.g) == 3
        # /id: buyruq guruhdan o'chiriladi, javob yozgan odamga shaxsiy chatda boradi
        await feed(upd(6, text="/id"))
        assert type(sent[-2]).__name__ == "DeleteMessage" and sent[-2].message_id == 6
        assert sent[-1].chat_id == 5 and "CHAT_IDS=-100\nTOPIC_IDS=7" in sent[-1].text
        await B.dp.feed_update(bot, upd(7, text="/id"), app=None); assert len(sent) == 4
        await feed(upd(8, text="/qayta")); assert sent[-1].chat_id == 999
        # guruhga birorta ham xabar yuborilmagan
        assert not [x for x in sent if type(x).__name__ != "DeleteMessage" and x.chat_id == -100]
    asyncio.run(go())


TD3 = ["P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<", "L898902C36UTO7408122F1204159ZE184226B<<<<<10"]
TD1 = ["I<UTOD231458907<<<<<<<<<<<<<<<", "7408122F1204159UTO<<<<<<<<<<<6", "ERIKSSON<<ANNA<MARIA<<<<<<<<<<"]


def test_parse_mrz():
    want = {"surname": "ERIKSSON", "given_names": "ANNA MARIA", "mrz_name": "", "readable": True}
    assert parse_mrz("shovqin\n" + "\n".join(TD3) + "\nboshqa") == [want]
    assert parse_mrz("\n".join(TD1)) == [want]
    assert parse_mrz("\n".join(TD3 + TD3)) == [want, want]  # bitta rasmda ikki pasport
    # OCR xatolari: oxiridagi '<' K bo'lib, raqamdagi 0 O bo'lib o'qilgan
    noisy = [TD3[0][:30] + "KK<<KKK<<<<<<<", TD3[1][:13] + TD3[1][13:].replace("0", "O")]
    assert parse_mrz("\n".join(noisy)) == [want]
    bad = [TD3[0], TD3[1][:19] + "9" + TD3[1][20:]]  # nazorat raqami buzilgan
    assert parse_mrz("\n".join(bad)) == [dict(want, readable=False)]
    assert parse_mrz("Toshkent 2027\n7 kunlik 1100") == []


def _tesseract_ok():
    import pytesseract
    try:
        pytesseract.get_tesseract_version(); return True
    except Exception:
        return False


@pytest.mark.skipif(not _tesseract_ok(), reason="Tesseract o'rnatilmagan")
def test_ocr_image():
    from PIL import Image, ImageDraw, ImageFont
    font = next((ImageFont.truetype(f, 34) for f in ("C:/Windows/Fonts/consola.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf") if os.path.exists(f)), None)
    if font is None:
        pytest.skip("monospace shrift yo'q")
    img = Image.new("RGB", (1100, 700), "white"); d = ImageDraw.Draw(img)
    d.text((40, 60), "REPUBLIC OF UTOPIA  PASSPORT", fill="black", font=font)
    d.text((40, 560), TD3[0], fill="black", font=font); d.text((40, 610), TD3[1], fill="black", font=font)
    want = [{"name": "ERIKSSON ANNA MARIA", "ok": True}]
    b = io.BytesIO(); img.save(b, "JPEG")
    assert asyncio.run(passport.Reader().read(b.getvalue(), False)) == want
    # Teskari rasm va PDF ham o'qiladi (modellar kelishmasa "ok" qo'yilmaydi, lekin ism to'g'ri)
    b = io.BytesIO(); img.rotate(180).save(b, "JPEG")
    [r] = asyncio.run(passport.Reader().read(b.getvalue(), False))
    assert r["name"] == want[0]["name"]
    b = io.BytesIO(); img.save(b, "PDF")
    [r] = asyncio.run(passport.Reader().read(b.getvalue(), True))
    assert r["name"] == want[0]["name"]
    with pytest.raises(passport.BadFile): asyncio.run(passport.Reader().read(b"junk", False))


def test_edit(monkeypatch):
    """Guruhda nima edit qilinsa, jadvalda ham o'zgaradi. Pul ikki marta qo'shilmaydi."""
    monkeypatch.setattr(config, "OPERATORS", []); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    ws = FakeWS([], 5, 4)
    app, said, _ = make(ws, {"a": ["KARIMOV ANVAR"], "b": ["ALIYEV SARDOR"]})
    msg = lambda i, to=10: NS(chat=NS(id=-1), message_id=i, reply_to_message=NS(message_id=to))
    def both(t):
        c = ws.g[0].index(t); return [r[c] if c < len(r) else "" for r in ws.g[1:3]]
    ok = lambda i: app.bot.reacts[(-1, i)] == config.OK_REACTION
    async def go():
        async def tick():
            for (c, g), m in app.store.due().items(): await app.process(c, g, m)
        app.store.enqueue(-1, 10, "a1", 1, "a", 0, "7 kunlik 1100 Ziyoda", "25.12.2026", 0)
        app.store.enqueue(-1, 11, "a1", 1, "b", 0, "", "25.12.2026", 0)
        await tick()
        await app.caption_edited(-1, 10, "7 kunlik 1050 Ziyoda"); assert both("Narxi") == [1050, 1050]
        await app.reply(msg(20), "a1", "narxi 1300")
        await app.caption_edited(-1, 10, "7 kunlik 1050"); assert both("Operator") == ["", ""]
        assert both("Narxi") == [1300, 1300]                       # reply bilan yozilgani bosilmadi
        await app.caption_edited(-1, 11, "900 Malika")             # faqat o'sha rasmdagi odam
        assert both("Operator")[1] == "Malika" and both("Narxi")[1] == 900
        # to'lov reply'i
        await app.reply(msg(30), "a1", "2200 tashladi"); assert both("Pul tashladi") == [1100, 1100]
        await app.reply(msg(31), "a1", "№1 yana 300 tashladi")
        await app.reply_edited(msg(30), "2100 tashladi"); assert both("Pul tashladi") == [1350, 1050] and ok(30)
        await app.reply_edited(msg(30), "2100 tashladi"); assert both("Pul tashladi") == [1350, 1050]
        await app.reply_edited(msg(30), "№2 1050 tashladi"); assert both("Pul tashladi") == [300, 1050]
        await app.reply_edited(msg(30), "500 va 600 tashladi")     # tushunarsiz: eskisi qoladi
        assert both("Pul tashladi") == [300, 1050] and not ok(30)
        ws.fail = 1; await app.reply_edited(msg(30), "№2 1000 tashladi"); assert "❌" in said[-1]
        await app.reply_edited(msg(30), "№2 1010 tashladi"); assert both("Pul tashladi") == [300, 1010]
        await app.reply_edited(msg(30), "№2 1000 tashlamadi")
        assert both("Pul tashladi") == [300, ""] and both("Holat") == ["Pul tashladi", ""]
        await app.reply_edited(msg(30), "№2 1050 tashladi"); assert both("Pul tashladi") == [300, 1050]
        # tuzat, keyin qo'shilgan to'lov, qo'lda o'zgartirish
        await app.reply(msg(32), "a1", "№1 tuzat 900"); await app.reply(msg(33), "a1", "№1 yana 200 tashladi")
        await app.reply_edited(msg(32), "№1 tuzat 950"); assert both("Pul tashladi") == [1150, 1050]
        await app.reply_edited(msg(31), "№1 yana 400 tashladi"); assert both("Pul tashladi")[0] == 1150 and not ok(31)
        ws.g[2][ws.g[0].index("Pul tashladi")] = 777
        await app.reply_edited(msg(30), "№2 1000 tashladi"); assert both("Pul tashladi")[1] == 777 and "qo'lda" in said[-1]
        # otkaz va to'ldirish
        await app.reply(msg(40), "a1", "№1 otkaz"); await app.reply_edited(msg(40), "№2 otkaz")
        assert both("Holat") == ["Pul tashladi", "Otkaz"] and ws.red == {2}
        await app.reply_edited(msg(33), "№1 yana 100 tashladi"); assert both("Pul tashladi")[0] == 1050
        await app.reply_edited(msg(40), "rahmat"); assert not ws.red
        await app.reply(msg(41), "a1", "operator: Sardor"); await app.reply_edited(msg(41), "operator: Nodira")
        assert both("Operator") == ["Nodira", "Nodira"]
        await app.reply_edited(msg(41), "rahmat"); assert both("Operator") == ["Malika", "Malika"]  # izohdagisi qaytdi
        assert not await app.reply(msg(42), "a1", "rahmat")        # oddiy gap edit bilan buyruqqa aylandi
        await app.reply_edited(msg(42), "№1 yana 50 tashladi"); assert both("Pul tashladi")[0] == 1100
        # reply hali kutayotganda edit: faqat yangi summa yoziladi
        app.store.enqueue(-1, 50, "m50", 1, "a", 0, "7 kunlik 1100 Ziyoda", "25.12.2026", 0)
        one = asyncio.create_task(app.reply(msg(51, 50), "m50", "1100 tashladi")); await asyncio.sleep(0)
        two = asyncio.create_task(app.reply_edited(msg(51, 50), "1050 tashladi")); await asyncio.sleep(0)
        await tick(); await asyncio.gather(one, two)
        assert ws.g[3][ws.g[0].index("Pul tashladi")] == 1050
    asyncio.run(go())


def test_edit_during_ocr(monkeypatch):
    """Pasport o'qilayotgan paytda izoh edit qilinsa ham yangi narx tushadi."""
    monkeypatch.setattr(config, "OPERATORS", []); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    ws = FakeWS([], 5, 4); app, *_ = make(ws, {"a": ["KARIMOV ANVAR"]})
    async def go():
        app.store.enqueue(-1, 10, "m10", 1, "a", 0, "7 kunlik 1100 Ziyoda", "25.12.2026", 0)
        (k, ms), = app.store.due().items()
        p = asyncio.create_task(app.process(*k, ms)); await asyncio.sleep(0)
        await app.caption_edited(-1, 10, "7 kunlik 1050 Ziyoda"); await p
        assert col(ws, "Narxi") == [1050]
    asyncio.run(go())


def test_edit_zaklad(monkeypatch):
    monkeypatch.setattr(config, "OPERATORS", []); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    monkeypatch.setattr(B, "RETRY", [0, 0])
    ws = FakeWS([], 5, 4)
    app, said, _ = make(ws, {"ab": ["KARIMOV ANVAR", "ALIYEV SARDOR"]})
    paid = lambda: [r[ws.g[0].index("Pul tashladi")] for r in ws.g[1:]]
    async def go():
        async def tick():
            for (c, g), m in app.store.due().items(): await app.process(c, g, m)
        app.store.enqueue(-1, 10, "m10", 1, "ab", 0, "7 kunlik 1100 Ziyoda", "25.12.2026", 0); await tick()
        app.store.enqueue(-1, 20, "m20", 2, "ab", 0, "2200 tashladi", "26.12.2026", 0, kind="pay"); await tick()
        assert paid() == [1100, 1100]
        await app.caption_edited(-1, 20, "2100 tashladi"); await tick(); assert paid() == [1050, 1050]
        ws.fail = 1; await app.caption_edited(-1, 20, "2000 tashladi"); await tick(); await tick(); await tick()
        assert paid() == [1000, 1000]                              # xatodan keyin qayta urinish ikki marta yozmaydi
        await app.caption_edited(-1, 20, "tashlamadi"); await tick(); assert paid() == ["", ""]
        await app.caption_edited(-1, 20, "har biri 900 tashladi"); await tick(); assert paid() == [900, 900]
    asyncio.run(go())


def test_edit_dispatch(monkeypatch):
    """Haqiqiy edited_message update'i reply'gacha yetib boradi."""
    from aiogram import Bot
    from aiogram.types import Update
    monkeypatch.setattr(config, "CHAT_IDS", {-100}); monkeypatch.setattr(config, "TOPIC_IDS", {7})
    monkeypatch.setattr(config, "OPERATORS", []); monkeypatch.setattr(config, "ADMIN_IDS", {999})
    ws = FakeWS([], 5, 4); app, *_ = make(ws, {"a": ["KARIMOV ANVAR"]})
    def upd(kind, i, text, reply=None, **kw):
        m = {"message_id": i, "date": 1798176000, "chat": {"id": -100, "type": "supergroup"}, "message_thread_id": 7,
             "from": {"id": 5, "is_bot": False, "first_name": "Z"}, "is_topic_message": True, **kw}
        m["caption" if "photo" in kw else "text"] = text
        if kind == "edited_message": m["edit_date"] = 1798176001
        if reply: m["reply_to_message"] = {"message_id": reply, "date": 1, "chat": m["chat"]}
        return Update.model_validate({"update_id": i, kind: m})
    ph = {"photo": [{"file_id": "a", "file_unique_id": "a", "width": 9, "height": 9}]}
    async def go():
        bot = Bot("1:a"); feed = lambda u: B.dp.feed_update(bot, u, app=app)
        await feed(upd("message", 1, "7 kunlik 1100 Ziyoda", **ph))
        app.store.db.execute("UPDATE messages SET next_try=0")
        for (c, g), m in app.store.due().items(): await app.process(c, g, m)
        await feed(upd("edited_message", 1, "7 kunlik 1050 Ziyoda", **ph)); assert col(ws, "Narxi") == [1050]
        await feed(upd("message", 2, "1100 tashladi", 1)); assert col(ws, "Pul tashladi") == [1100]
        await feed(upd("edited_message", 2, "1050 tashladi", 1)); assert col(ws, "Pul tashladi") == [1050]
    asyncio.run(go())
