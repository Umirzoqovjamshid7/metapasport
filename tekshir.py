"""Sozlamalarni tekshirish: python tekshir.py

Bot yoqishdan oldin hamma narsa joyidami, birma-bir ko'rsatadi va nima qilish kerakligini aytadi.
Jadvalga hech qanday qator yozmaydi (bo'sh bo'lsa, faqat sarlavhalarni yaratadi).
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).parent
ok_all = True


def ok(msg):
    print(f"  ✅ {msg}")


def bad(msg, fix=""):
    global ok_all
    ok_all = False
    print(f"  ❌ {msg}" + (f"\n     👉 {fix}" if fix else ""))


def main():
    print("\n1) .env fayli")
    if not (ROOT / ".env").is_file():
        bad(".env yo'q", ".env.example dan nusxa olib .env deb nomlang")
        return
    from metatravel import config
    ok(".env bor")

    print("\n2) Telegram")
    if not config.BOT_TOKEN:
        bad("BOT_TOKEN bo'sh", "@BotFather > /newbot, tokenni .env ga yozing")
    else:
        from aiogram import Bot

        async def me():
            bot = Bot(config.BOT_TOKEN)
            try:
                return await bot.get_me()
            finally:
                await bot.session.close()
        try:
            u = asyncio.run(me())
            ok(f"Bot: @{u.username}")
        except Exception as e:
            bad(f"Token ishlamadi: {e}", "@BotFather dan tokenni qayta nusxalang")
    (ok if config.CHAT_IDS else bad)(f"CHAT_IDS = {config.CHAT_IDS or 'bo`sh'}",
                                     *([] if config.CHAT_IDS else ["Guruh topikida /id yozing, javob shaxsiy chatga keladi"]))
    ok(f"Pasport topigi: {', '.join(map(str, config.TOPIC_IDS)) or 'hamma topiklar'}")
    if config.PAY_TOPIC_IDS:
        ok(f"Zaklad topigi: {', '.join(map(str, config.PAY_TOPIC_IDS))}")
    else:
        print("  ➖ Zaklad topigi sozlanmagan (PAY_TOPIC_IDS). Kerak bo'lsa, o'sha topikda /id yozing")
    (ok if config.ADMIN_IDS else bad)(f"ADMIN_IDS = {config.ADMIN_IDS or 'bo`sh'}",
                                      *([] if config.ADMIN_IDS else ["Botga shaxsiy chatda /start bosing"]))

    print("\n3) Pasport o'qish (Tesseract)")
    try:
        import pytesseract
        from metatravel import passport
        ok(f"Tesseract {pytesseract.get_tesseract_version()}" + (" + OCR-B modeli" if passport._OCRB else ""))
    except Exception as e:
        bad(f"Tesseract topilmadi: {e}", "winget install UB-Mannheim.TesseractOCR")

    print("\n4) Google Sheets")
    cred = Path(config.GOOGLE_CREDENTIALS)
    if not cred.is_file():
        bad(f"{cred.name} topilmadi ({cred.parent} papkasida)", "QOLLANMA.md, 3-bo'lim: Service Account JSON kalitini yuklab, shu nom bilan qo'ying")
        return
    try:
        email = json.loads(cred.read_text(encoding="utf-8"))["client_email"]
        ok(f"credentials.json bor. Bot e-maili:\n     {email}")
    except Exception:
        bad("credentials.json noto'g'ri fayl", "Service Accounts > Keys > Add key > JSON orqali qayta yuklang")
        return
    if not config.SPREADSHEET_ID:
        bad("SPREADSHEET_ID bo'sh", "Jadval havolasini to'liq nusxalab .env ga qo'ying")
        return
    from metatravel.sheets import Book, explain
    try:
        b = Book(str(cred), config.SPREADSHEET_ID, config.SHEET_NAME, config.HEADER_ROW, config.SHEET_BY)
        ok(f"Jadval ochildi: \"{b.book.title}\"")
        tabs = [w.title for w in b.book.worksheets()]
        ok(f"Varaqlar ({len(tabs)} ta): {', '.join(tabs)}")
        if config.SHEET_NAME:
            s = b.tab("")
            cols, vals = s._load()
            head = vals[config.HEADER_ROW - 1] if len(vals) >= config.HEADER_ROW else []
            ok(f"\"{config.SHEET_NAME}\" varag'ida ustunlar: {len(cols)} ta"
               + (f" ({', '.join(str(h) for h in head if h)})" if head else ""))
        else:
            ok("Har sana uchun alohida varaq yuritiladi" + (" (oylik)" if config.SHEET_BY == "month" else "")
               + ": varaq yo'q bo'lsa bot pastga yangisini ochadi")
    except Exception as e:
        msg = explain(e)
        bad(msg, f"Jadvalda Share bosib, shu e-mailga Editor bering: {email}" if "ruxsat" in msg or "ulashilmagan" in msg else "")


if __name__ == "__main__":
    main()
    print("\n" + ("🎉 Hammasi tayyor! Botni yoqing: run.bat" if ok_all else "Yuqoridagi ❌ larni tuzatib, qayta tekshiring.") + "\n")
