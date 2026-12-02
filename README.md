# NV Airways — O'zbekiston bo'ylab aviachiptalar

Flask + SQLite. 11 ta shahar (Toshkent, Samarqand, Buxoro, Namangan, Andijon, Farg'ona,
Qarshi, Termiz, Navoiy, Urganch, Nukus) o'rtasidagi istalgan yo'nalishga chipta qidirish,
bron qilish va **CLIC** (`~/clic_system`) orqali to'lash.

## Ishga tushirish

To'lov sizning **CLIC tizimingiz** (`~/clic_system`) API'si orqali o'tadi, shuning uchun ikkala
ilova ishlab turishi kerak:

```bash
# 1-terminal: CLIC (port 5000)
cd ~/clic_system && ./venv/bin/python app.py

# 2-terminal: NV Airways (port 5001)
cd "~/aeroport " && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env      # CLIC_API_KEY ni yozing (pastga qarang)
.venv/bin/python app.py
```

Brauzerda: http://127.0.0.1:5001

### CLIC API kalitini olish

1. http://127.0.0.1:5000 ga admin bo'lib kiring → **API kalitlar**.
2. Nomiga `NV Airways` deb yozib **Kalit yaratish** → `clic_...` kalitni nusxalang (bir marta ko'rsatiladi).
3. NV Airways papkasidagi `.env` ga `CLIC_API_KEY=clic_...` deb yozing va NV Airwaysni qayta ishga tushiring.

## Imkoniyatlar

- Istalgan shahardan istalgan shaharga reys qidirish (sana, yo'lovchilar soni 1–6, Ekonom/Biznes)
- Qo'shni kunlar bo'yicha tezkor o'tish, bo'sh joylar soni, uchishga 2 soatdan kam qolganda sotuv yopiladi
- Yo'lovchi ma'lumotlari tekshiruvi (lotin ism-familiya, pasport `AA1234567`, telefon `+998XXXXXXXXX`)
- Bron 30 daqiqa joyni ushlab turadi, to'lanmasa avtomatik bekor bo'ladi
- To'lovdan keyin elektron chipta (chop etish / PDF)
- "Mening bronim" — bron kodi + telefon orqali topish

## CLIC to'lovi qanday ishlaydi

1. Bron sahifasida **CLIC orqali to'lash** → NV Airways `POST {CLIC_API_URL}/checkouts` bilan to'lov yaratadi
   (`order_id=nvairways-<bron №>`, summa, `return_url`, muddat = bronning qolgan vaqti).
2. Mijoz CLIC'dagi to'lov sahifasiga (`pay_url`) o'tadi: hisobiga kiradi yoki ro'yxatdan o'tadi,
   kartasi va balansini ko'radi, **parol bilan tasdiqlaydi** (yoki bekor qiladi).
3. CLIC mijozni NV Airwaysga qaytaradi. NV Airways havoladagi `status` ga ishonmaydi —
   `GET {CLIC_API_URL}/checkouts/<id>` orqali tekshirib, shundan keyingina bronni `paid` qiladi.

- Bitta bron uchun pul ikki marta yechilmaydi (CLIC'da `checkout:<order_id>` unikal kaliti).
- Mijoz CLIC'dan qaytmasdan oynani yopsa ham, bron sahifasi ochilganda holat CLIC'dan tekshiriladi.
- Ikkala sayt `127.0.0.1` da bo'lgani uchun NV Airways sessiya cookie'si `nvairways_session` deb nomlangan.

## Fayllar

- `app.py` — sahifalar, bron, CLIC'ga yo'naltirish va qaytishda tekshirish
- `clic_client.py` — CLIC checkout API mijozi
- `flights.py` — aeroportlar va reyslar generatori (narx masofaga qarab hisoblanadi)
- `templates/`, `static/style.css` — interfeys

Eslatma: reyslar namuna (demo) ma'lumotlar. Haqiqiy reyslar uchun
`flights.py` ni aviakompaniya / GDS API bilan almashtirish kerak.
