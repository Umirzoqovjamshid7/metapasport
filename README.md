# metapasport

Meta Travel uchun Telegram bot: guruhga tashlangan pasport rasmlaridan ism-familiyani o'qib,
Google Sheets jadvaliga yozadi.

- Pasportni bepul, oflayn o'qiydi (Tesseract OCR, MRZ zonasi). Pullik API kerak emas.
- Guruhga hech narsa yozmaydi: faqat reaksiya qo'yadi (👍 yozildi / 👎 yozilmadi), hisobot adminga shaxsiy chatda boradi.
- Izohdan kun, narx, operator va uchish sanasini oladi: `7 kunlik 1100 Ziyoda`.
  Operator keyin reply qilib to'ldirishi mumkin: `Sardor`, `narxi 1300`, `10 kunlik`.
- Reply buyruqlari: `otkaz`, `otkaz emas`, `1100 tashladi`, `№2 tuzat 900` va boshqalar.

## Tez boshlash (Windows)

1. [Python 3.12](https://www.python.org/downloads/) va [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) o'rnating.
2. `.env.example` dan nusxa olib `.env` qiling va to'ldiring, `credentials.json` ni qo'ying.
3. Tekshiring: `venv\Scripts\python tekshir.py`
4. Yoqing: `run.bat`

Batafsil: [QOLLANMA.md](QOLLANMA.md). Docker: `docker compose up -d --build`.

## Testlar

    venv\Scripts\python -m pytest tests
