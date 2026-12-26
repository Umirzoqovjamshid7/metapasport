"""Sozlamalar .env faylidan o'qiladi."""
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent  # loyiha papkasi (.env, credentials.json, data/ shu yerda)
load_dotenv(ROOT / ".env")


def _int_set(name: str) -> set[int]:
    return {int(x) for x in os.getenv(name, "").replace(" ", "").split(",") if x}


def _path(name: str, default: str) -> str:
    """Nisbiy yo'l loyiha papkasiga nisbatan: bot qaysi papkadan yoqilishidan qat'i nazar topiladi."""
    return str(ROOT / (os.getenv(name, "").strip() or default))


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "").strip()  # bo'sh = avtomatik topiladi

CHAT_IDS = _int_set("CHAT_IDS")
TOPIC_IDS = _int_set("TOPIC_IDS")  # pasport topiklari. Bo'sh = guruhdagi hamma topiklar
# Zaklad topigi: pasport "1100 tashladi" izohi bilan qayta tashlanadi, bot ismni topib to'lovni yozadi
PAY_TOPIC_IDS = _int_set("PAY_TOPIC_IDS")
# Guruhdagi xabarga qo'yiladigan reaksiya. Telegram botlarga faqat o'z ro'yxatidagi emojilarni ruxsat beradi
# (✅ va ❌ yo'q): 👍 👎 👌 🔥 💯 🏆 🤝 😢 💔 ... Bo'sh = reaksiya qo'yilmaydi
OK_REACTION = os.getenv("OK_REACTION", "👍").strip()
FAIL_REACTION = os.getenv("FAIL_REACTION", "👎").strip()
ADMIN_IDS = _int_set("ADMIN_IDS")  # bot hisobotlari shu odamlarga shaxsiy chatda boradi, guruhga hech narsa yozilmaydi


def sheet_id(s: str) -> str:
    """Jadvalning to'liq havolasi yoki faqat ID: ikkalasi ham bo'ladi."""
    m = re.search(r"/d/([\w-]+)", s)
    return m.group(1) if m else s.strip()


SPREADSHEET_ID = sheet_id(os.getenv("SPREADSHEET_ID", ""))
# Bo'sh = har sana uchun alohida varaq (yo'q bo'lsa bot o'zi ochadi). Nom yozilsa, hammasi shu bitta varaqqa
SHEET_NAME = os.getenv("SHEET_NAME", "").strip()
SHEET_BY = "month" if os.getenv("SHEET_BY", "").strip().lower() in ("month", "oy", "oylik") else "day"
HEADER_ROW = int(os.getenv("HEADER_ROW", "").strip() or 1)
GOOGLE_CREDENTIALS = _path("GOOGLE_CREDENTIALS", "credentials.json")

OPERATORS = [x.strip() for x in os.getenv("OPERATORS", "").split(",") if x.strip()]
DB_PATH = _path("DB_PATH", "data/bot.db")
TZ = ZoneInfo(os.getenv("TIMEZONE", "").strip() or "Asia/Tashkent")


def missing() -> list[str]:
    """/id buyrug'i ishlashi uchun faqat BOT_TOKEN kerak, qolgani to'liq ish uchun."""
    need = {
        "CHAT_IDS": CHAT_IDS,
        "SPREADSHEET_ID": SPREADSHEET_ID,
        f"{Path(GOOGLE_CREDENTIALS).name} fayli": Path(GOOGLE_CREDENTIALS).is_file(),
    }
    return [k for k, v in need.items() if not v]
