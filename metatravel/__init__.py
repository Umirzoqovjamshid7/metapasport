"""Meta Travel pasport boti: Telegram guruhidagi pasportlarni o'qib, Google Sheets'ga yozadi.

Modullar:
    bot.py       Telegram bilan ishlash, asosiy mantiq
    config.py    .env dagi sozlamalar
    parser.py    izoh va buyruqlarni tushunish ("7 kunlik 1100 Ziyoda", "1100 tashladi")
    passport.py  pasport rasmidan ismni o'qish (Tesseract OCR, bepul)
    sheets.py    Google Sheets jadvali
    store.py     ichki baza (SQLite): navbat va pasportlar ro'yxati
"""
