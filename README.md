# Serial MOZ bot

Seriallar uchun alohida, **bepul** Telegram bot. Foydalanuvchi serial nomini
yozadi → faslni tanlaydi → qismni tanlaydi → bot qismni kanaldan
`copy_message` bilan yuboradi (forward va saqlash taqiqlangan).

Kino MOZ botidan alohida: o'z PostgreSQL bazasi, obuna yoki to'lov yo'q.
Nomlarni solishtirish (`normalize`) va fasl/qism aniqlash Kino MOZ bilan
bir xil kod (`db/utils.py`, `service/kinds.py`, `utils/post_parser.py`).

## Qanday ishlaydi

- **Kanal.** `CHANNEL_IDS` dagi kanalga video yoki fayl joylansa, caption'dan
  serial nomi, fasl va qism raqami olinadi va qism sifatida saqlanadi.
  Post tahrirlansa, yozuv yangilanadi. Reklama va nomsiz postlar o'tkaziladi.
  Caption misollari:
  - `Wonder Man - S01E03` → Wonder Man, 1-fasl, 3-qism
  - `Squid Game 2-mavsum 3-qism` → Squid Game, 2-fasl, 3-qism
  - `Jigar 3` → Jigar, 1-fasl, 3-qism (fasl yozilmasa 1-fasl)
  - `Uyin | Squid Game 4` → Uyin, muqobil nomi Squid Game, 4-qism
- **Qidiruv.** Nom yoki muqobil nom bo'yicha, lotin/kirill, imlo xatolari bilan.
- **Admin:** `/admin` (statistika), `/post` (postga reply qilib, tasdiq bilan
  hammaga yuborish), `/ban ID`, `/unban ID`.

## Lokal ishga tushirish

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # qiymatlarni to'ldiring (.env repoga tushmaydi)
.venv/bin/python bot.py
```

Jadvallar bot ishga tushganda o'zi yaratiladi (`db/migrations.py`, qayta
ishga tushirish xavfsiz).

## Railway'ga joylash

1. **Token.** @BotFather → `/newbot` → token oling. Botni seriallar
   kanaliga **admin** qilib qo'shing.
2. **Railway project.** New Project → *Deploy from GitHub repo* →
   `Mirzohid-UM/Serial_MOZ_bot`. Railway `Dockerfile` ni o'zi ishlatadi.
3. **Baza.** Shu project ichida *New → Database → PostgreSQL*. Bu serial
   bot'ning **o'z** bazasi (Kino MOZ bazasi emas).
4. **Variables** (bot service → Variables):
   - `BOT_TOKEN` - BotFather tokeni
   - `DATABASE_URL` - `${{Postgres.DATABASE_URL}}` (reference variable)
   - `ADMIN_IDS` - admin Telegram ID lari, vergul bilan
   - `CHANNEL_IDS` - seriallar kanali ID si (`-100...`), vergul bilan
5. **Deploy.** Loglarda `Database migrations completed` chiqishi kerak.
   Botga `/start` yozib tekshiring, kanalga bitta qism joylang va nomini qidiring.

Bot faqat bitta nusxada ishlashi kerak (polling): Railway'da *Replicas = 1*.

## Kino MOZ'dan seriallarni ko'chirish

Kino MOZ bazasida `kind = 'series'` deb belgilangan postlar ko'chiriladi
(avval Kino MOZ'da `classify_kinds_pg.py` va `/kinds` bajarilgan bo'lishi kerak).

```bash
# .env da: DATABASE_URL = serial bazasi, KINO_DATABASE_URL = Kino MOZ bazasi
python -m scripts.import_from_kino_moz                 # dry-run: nima ko'chishini ko'rsatadi
python -m scripts.import_from_kino_moz --apply         # faqat localhost bazaga
python -m scripts.import_from_kino_moz --apply --i-know-this-is-prod   # Railway
```

- Kino MOZ bazasi faqat **o'qiladi**.
- Muhim: qismlar Kino MOZ kanallaridan yuboriladi, shuning uchun serial bot
  o'sha kanallarda ham a'zo/admin bo'lishi kerak (yoki postlarni seriallar
  kanaliga qayta joylang).

## Testlar

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

PostgreSQL testlari uchun lokal, nomi `_test` bilan tugaydigan bazalar:

```bash
TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/serial_test \
KINO_TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/kino_src_test \
    .venv/bin/python -m unittest discover -s tests -t .
```

Ular berilmasa, bazaga bog'liq testlar o'tkazib yuboriladi.
