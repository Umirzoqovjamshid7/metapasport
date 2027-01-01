# Meta Travel pasport boti

## Papkalar

    metatravel/      botning kodi
      bot.py           Telegram, asosiy mantiq
      config.py        .env sozlamalari
      parser.py        izoh va buyruqlarni tushunish
      passport.py      pasportdan ismni o'qish (bepul OCR)
      sheets.py        Google Sheets jadvali
      store.py         ichki baza (navbat, pasportlar)
      tessdata/        pasport shrifti modeli (o'chirmang)
    tests/           testlar:  venv\Scripts\python -m pytest tests
    deploy/          Linux serverga o'rnatish (systemd)
    data/            bot bazasi (o'zi yaratiladi)
    main.py          botni yoqish:  run.bat  yoki  python main.py
    tekshir.py       sozlamalarni tekshirish:  python tekshir.py
    .env             sizning sozlamalaringiz (maxfiy)
    credentials.json Google kaliti (maxfiy, o'zingiz qo'yasiz)

## 1. Telegram bot
1. @BotFather da `/newbot` qiling, tokenni oling.
2. Botni guruhga qo'shing va **admin** qiling. Admin bo'lmasa, bot rasmlarni ko'rmaydi.

## 2. Pasport o'qish (bepul)
Ismlarni bepul **Tesseract OCR** o'qiydi, rasmlar internetga yuborilmaydi. U pasport pastidagi
`P<UZBKARIMOV<<ANVAR<<<` qatorlarini o'qiydi, shuning uchun rasmda shu qatorlar to'liq va aniq ko'rinsin.
Shubhali o'qilgan ismlar jadvalda "Ismni tekshiring" deb belgilanadi.

- Windows: `winget install UB-Mannheim.TesseractOCR` (yoki https://github.com/UB-Mannheim/tesseract/wiki)
- Linux: `apt install tesseract-ocr`
- Docker: o'zi o'rnatiladi.

## 3. Google Sheets (bepul)
Bot jadvalga o'zining "robot" akkaunti (Service Account) orqali yozadi. Bir marta sozlanadi, 10 daqiqa:

1. https://console.cloud.google.com ga Google akkauntingiz bilan kiring.
   Yuqoridagi loyiha tanlagichdan **New Project** bosing, nomi: `metatravel-bot` > **Create**.
2. Qidiruvga `Google Sheets API` deb yozing > oching > **Enable**.
3. Qidiruvga `Service Accounts` deb yozing > **+ Create service account** > nomi: `bot` > **Done**
   (rol berish shart emas).
4. Yaratilgan akkauntni bosing > **Keys** > **Add key** > **Create new key** > **JSON** > **Create**.
   Fayl yuklanadi. Uni `credentials.json` deb nomlab, bot papkasiga (`main.py` yoniga) qo'ying.
   Bu fayl parol kabi: hech kimga bermang.
5. Google Sheets'da jadval oching (yangi bo'sh jadval ham bo'ladi). **Share** (Поделиться) bosing,
   `credentials.json` ichidagi `client_email` manzilini (`bot@....iam.gserviceaccount.com`) yozing,
   huquq: **Editor**, "Notify" belgisini olib tashlang > **Share**.
6. Jadval havolasini to'liq nusxalab `.env` dagi `SPREADSHEET_ID=` ga qo'ying.

Tekshirish: `venv\Scripts\python tekshir.py`. U nima yetishmayotganini va nima qilishni aytadi.

**Varaqlar sana bo'yicha.** Hamma narsa bitta jadval faylida. Pasport guruhga qaysi kuni tashlangan bo'lsa,
o'sha sana nomli varaqqa yoziladi (`26.12.2026`). Bunday varaq yo'q bo'lsa, bot pastga yangisini ochadi.
Otkaz, to'lov va keyin to'ldirish ham pasport turgan varaqqa yoziladi. Varaqlarni oy bo'yicha qilish uchun
`.env` ga `SHEET_BY=month` yozing (`Dekabr 2026`). Hammasini bitta varaqqa yozish uchun `SHEET_NAME=` ga uning nomini yozing.

Varaq bo'sh bo'lsa, bot sarlavhalarni o'zi yozadi (qalin, rangli, qotirilgan qator). Tayyor jadvalingiz bo'lsa, ustunlarni nomidan topadi
(Ism, Narxi, Operator, Pul tashladi ...), yetishmaganini o'ng tomonga qo'shadi. Yashirin `BOT_ID` ustunini o'chirmang:
bot qatorni shu orqali topadi. Qatorlarni saralash, joyini almashtirish mumkin.

## 4. Sozlash
`.env.example` dan nusxa olib `.env` deb nomlang va to'ldiring.

**Bot guruhga hech narsa yozmaydi**, guruhdagilar uning ishlayotganini sezmaydi. Hisobot va xatolar faqat
`ADMIN_IDS` dagi odamlarga botning shaxsiy chatida boradi.

1. Faqat BOT_TOKEN ni yozib botni yoqing.
2. Botga **shaxsiy chatda** `/start` bosing: u raqamingizni aytadi, uni `ADMIN_IDS` ga yozing.
3. **Pasport** topigida `/id` deb yozing: bot bu xabarni darhol o'chiradi, raqamlarni shaxsiy chatga yuboradi.
   Ularni `CHAT_IDS` / `TOPIC_IDS` ga yozing.
4. **Zaklad** topigida ham `/id` yozing va kelgan topik raqamini `PAY_TOPIC_IDS` ga yozing. Botni qayta yoqing.

**Qo'shimcha sozlamalar.** Odatda kerak emas: `.env` da bo'lmasa, quyidagi standart qiymat ishlatiladi.
Biror narsani o'zgartirish kerak bo'lsa, o'sha qatorni `.env` ga qo'shing.

| Kalit | Standart | Nima qiladi |
|---|---|---|
| `SHEET_BY` | `day` | `month` = har oyga bitta varaq (`Dekabr 2026`) |
| `SHEET_NAME` | bo'sh | nom yozilsa, hammasi shu bitta varaqqa yoziladi |
| `OK_REACTION` / `FAIL_REACTION` | 👍 / 👎 | reaksiya belgilari (✅ ❌ ni Telegram ruxsat bermaydi). Bo'sh = reaksiya yo'q |
| `TESSERACT_CMD` | avtomatik | tesseract.exe boshqa joyga o'rnatilgan bo'lsa, uning yo'li |
| `HEADER_ROW` | `1` | sarlavhalar turgan qator |
| `GOOGLE_CREDENTIALS` | `credentials.json` | Google kalit fayli |
| `TIMEZONE` | `Asia/Tashkent` | sana shu vaqt bo'yicha olinadi |
| `DB_PATH` | `data/bot.db` | bot bazasi |

## 5. Ishga tushirish
Docker bilan:

    docker compose up -d --build
    docker compose logs -f

`.env` o'zgarsa: `docker compose up -d --force-recreate`

Windowsda: `run.bat` ni ikki marta bosing.

Dockersiz (Python 3.11+), papka `/opt/metatravel-bot` da bo'lsa:

    cd /opt/metatravel-bot
    python3 -m venv venv && venv/bin/pip install -r requirements.txt
    cp deploy/metatravel-bot.service /etc/systemd/system/
    systemctl daemon-reload && systemctl enable --now metatravel-bot
    journalctl -u metatravel-bot -f

Botni bir vaqtda faqat bitta joyda yoqing.

## 6. Operatorlar uchun
Pasportlarni albom qilib tashlab, izoh yozing: `7 kunlik 1100 Ziyoda`. Uchish sanasini ham yozish mumkin: `25.01.2027`.

Bot guruhga yozmaydi, faqat xabarga **reaksiya** qo'yadi: 👍 = jadvalga yozildi, 👎 = yozilmadi
(o'qilmadi yoki xato, sababi adminga shaxsiy chatda boradi). Belgilarni `.env` dagi `OK_REACTION` / `FAIL_REACTION`
da o'zgartirish mumkin, lekin Telegram ✅ va ❌ ni ruxsat bermaydi.

Keyin pasportga reply qiling (buyruq bajarilsa, unga ham 👍 qo'yiladi):

| Yoziladi | Natija |
|---|---|
| `otkaz` | albomdagi hamma qator qizaradi |
| `Anvar otkaz` yoki `№2 otkaz` | faqat o'sha odam |
| `otkaz emas` | qizil olib tashlanadi |
| `1100 tashladi` | summa yoziladi. Bir necha odam bo'lsa, teng bo'linadi (otkazlar hisobga olinmaydi) |
| `№2 1100 tashladi` | faqat o'sha odamga |
| `har biri 1100 tashladi` | har biriga 1100 |
| `yana 300 tashladi` | oldingi summaga qo'shiladi |
| `№2 tuzat 900` | summa 900 ga almashtiriladi |
| `7 kunlik 1100 Ziyoda` | izohsiz tashlangan pasportni to'ldiradi |

**Zaklad topigi.** Pul tashlanganda pasportni Zaklad topigiga qayta tashlab, izohiga summani yozing:
`1100 tashladi`. Bot pasportdan ismni o'qiydi va jadvaldan o'sha odamni topadi, odam qaysi sanadagi varaqda
bo'lsa ham. Keyin uning "Pul tashladi" ustuniga summani yozadi. Albomda bir necha pasport bo'lsa, summa teng
bo'linadi (`har biri 1100 tashladi` = har biriga 1100). `yana 300 tashladi` oldingi summaga qo'shadi.
👍 = yozildi. 👎 = yozilmadi: ism jadvalda topilmadi, pasport o'qilmadi yoki izohda summa yo'q.
Sababi adminga shaxsiy chatda boradi.

**Edit.** Xabar edit qilinsa, jadval ham o'zgaradi: pasport izohi, reply (`1100 tashladi` -> `1050 tashladi`, `otkaz`,
`Sardor`) va Zaklad izohi. Eski summa ayirilib, o'rniga yangisi yoziladi, ikki marta qo'shilmaydi. Izohdan olib
tashlangan narsa jadvaldan ham o'chadi. Summa keyin `tuzat` bilan yoki jadvalda qo'lda o'zgartirilgan bo'lsa, edit
unga tegmaydi (👎, sababi adminga boradi). Rasmning o'zi almashtirilsa, ism o'zgarmaydi: pasportni qayta tashlang.

Xatodan keyin yozilmay qolganlarini qayta o'qitish: `/qayta` (guruhdan darhol o'chiriladi).
