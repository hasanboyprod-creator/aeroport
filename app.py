"""NV Airways — O'zbekiston bo'ylab aviachiptalar, CLIC (~/clic_system) API orqali to'lov."""
import json
import os
import re
import secrets
import sqlite3
import string
import uuid
from datetime import date, datetime, timedelta

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for



def _load_env(path):
    """Oddiy .env o'quvchi (KEY=VALUE). Muhitda bor qiymatlar ustidan yozilmaydi."""
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.split(" #")[0].strip().strip('"').strip("'"))


_load_env(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
import clic_client as clic  # noqa: E402  (.env yuklangandan keyin)
from flights import AIRPORTS, FARES, generate_flights, get_flight

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "nvairways.db"))
HOLD_MINUTES = 30  # to'lanmagan bron joyni shuncha daqiqa ushlab turadi
MAX_PAX = 6

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(16))
# CLIC ham 127.0.0.1 da ishlaydi; brauzer cookie'larni port bo'yicha ajratmaydi,
# shuning uchun nom boshqacha bo'lishi shart — aks holda ikki sayt sessiyasi bir-birini o'chiradi.
app.config["SESSION_COOKIE_NAME"] = "nvairways_session"


# ---------------------------------------------------------------- DB
def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    # Eski (karta raqami bilan to'g'ridan-to'g'ri yechish) sxemasidan o'tish
    cols = {r[1] for r in conn.execute("PRAGMA table_info(payments)")}
    if cols and "clic_checkout_id" not in cols:
        conn.execute("ALTER TABLE payments RENAME TO payments_direct_old")
        conn.execute("DROP INDEX IF EXISTS ix_payments_booking")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pnr TEXT UNIQUE NOT NULL,
        token TEXT NOT NULL,
        flight_id TEXT NOT NULL,
        flight_json TEXT NOT NULL,
        fare TEXT NOT NULL,
        passengers_json TEXT NOT NULL,
        seats INTEGER NOT NULL,
        phone TEXT NOT NULL,
        email TEXT,
        amount INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',   -- pending | paid | cancelled
        created_at TEXT NOT NULL,
        paid_at TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_bookings_flight ON bookings(flight_id, status);
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        booking_id INTEGER NOT NULL REFERENCES bookings(id),
        clic_checkout_id INTEGER NOT NULL UNIQUE,  -- CLIC'dagi onlayn to'lov ID'si
        amount INTEGER NOT NULL,
        status TEXT NOT NULL,                      -- processing | paid | failed
        clic_tx_id INTEGER,                        -- CLIC'dagi pul yechish amali ID'si
        card_mask TEXT,
        error_code TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_payments_booking ON payments(booking_id);
    """)
    # Bron raqamlari 100001 dan boshlansin
    if conn.execute("SELECT COUNT(*) FROM sqlite_sequence WHERE name='bookings'").fetchone()[0] == 0:
        conn.execute("INSERT INTO sqlite_sequence(name, seq) VALUES ('bookings', 100000)")
    conn.commit()
    conn.close()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def is_expired(b) -> bool:
    return b["status"] == "pending" and \
        datetime.fromisoformat(b["created_at"]) < datetime.now() - timedelta(minutes=HOLD_MINUTES)


def expire_old_bookings():
    limit = (datetime.now() - timedelta(minutes=HOLD_MINUTES)).isoformat(timespec="seconds")
    # Muddati o'tgan, lekin CLIC'da ochiq to'lovi bor bronlar holatini avval tekshiramiz
    for (bid,) in db().execute(
            "SELECT DISTINCT b.id FROM bookings b JOIN payments p ON p.booking_id=b.id "
            "WHERE b.status='pending' AND b.created_at < ? AND p.status='processing'", (limit,)).fetchall():
        sync_payments(bid)
    # CLIC javob bermagan (to'lov holati noma'lum) bronlar joyni ushlab turadi
    db().execute(
        "UPDATE bookings SET status='cancelled' WHERE status='pending' AND created_at < ? "
        "AND id NOT IN (SELECT booking_id FROM payments WHERE status='processing')", (limit,))
    db().commit()


def seats_taken(flight_id: str) -> int:
    row = db().execute(
        "SELECT COALESCE(SUM(seats),0) FROM bookings WHERE flight_id=? AND status IN ('pending','paid')",
        (flight_id,)).fetchone()
    return row[0]


def get_booking(booking_id) -> sqlite3.Row | None:
    return db().execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()


def booking_view(b) -> dict:
    d = dict(b)
    d["flight"] = json.loads(b["flight_json"])
    d["passengers"] = json.loads(b["passengers_json"])
    d["fare_label"] = FARES[b["fare"]]["label"]
    d["baggage"] = FARES[b["fare"]]["baggage"]
    d["expired"] = is_expired(b)
    d["payment"] = db().execute("SELECT * FROM payments WHERE booking_id=? AND status='paid' "
                                "ORDER BY id DESC LIMIT 1", (b["id"],)).fetchone()
    return d


# ---------------------------------------------------------------- template helpers
@app.template_filter("som")
def fmt_som(v) -> str:
    return f"{int(round(float(v))):,}".replace(",", " ") + " so'm"


@app.template_filter("hm")
def fmt_hm(iso: str) -> str:
    return iso[11:16]


MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul",
          "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
WEEKDAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]


@app.template_filter("uzdate")
def fmt_uzdate(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.day}-{MONTHS[d.month - 1]}, {WEEKDAYS[d.weekday()].lower()}"


@app.template_filter("dur")
def fmt_dur(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} soat {m} daq" if h else f"{m} daq"


@app.context_processor
def inject_globals():
    cities = sorted(AIRPORTS.items(), key=lambda kv: kv[1]["city"])
    return {"cities": cities, "airports": AIRPORTS, "clic_configured": clic.configured(),
            "today": date.today().isoformat()}


# ---------------------------------------------------------------- pages
@app.route("/")
def index():
    popular = [("TAS", "SKD"), ("TAS", "BHK"), ("TAS", "UGC"), ("TAS", "NCU"), ("TAS", "TMJ"), ("SKD", "NCU")]
    return render_template("index.html", popular=popular)


@app.route("/search")
def search():
    origin = request.args.get("from", "").upper()
    dest = request.args.get("to", "").upper()
    pax = request.args.get("pax", "1")
    fare = request.args.get("fare", "econom")
    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        day = None
    pax = int(pax) if pax.isdigit() else 1
    errors = []
    if origin not in AIRPORTS or dest not in AIRPORTS:
        errors.append("Jo'nash va borish shaharlarini tanlang.")
    elif origin == dest:
        errors.append("Jo'nash va borish shaharlari bir xil bo'lishi mumkin emas.")
    if day is None:
        errors.append("Sanani to'g'ri kiriting.")
    elif day < date.today() or day > date.today() + timedelta(days=365):
        errors.append("Sana bugundan boshlab 1 yil ichida bo'lishi kerak.")
    if not 1 <= pax <= MAX_PAX:
        errors.append(f"Yo'lovchilar soni 1 dan {MAX_PAX} gacha bo'lishi kerak.")
    if fare not in FARES:
        fare = "econom"
    if errors:
        for e in errors:
            flash(e, "error")
        return redirect(url_for("index"))

    expire_old_bookings()
    flights = []
    cutoff = datetime.now() + timedelta(hours=2)  # 2 soatdan kam qolgan reyslarga sotuv yopiladi
    for f in generate_flights(origin, dest, day):
        f["seats_left"] = max(0, f["capacity"] - seats_taken(f["id"]))
        f["closed"] = datetime.fromisoformat(f["departure"]) < cutoff
        flights.append(f)
    days = [day + timedelta(days=i) for i in range(-3, 4) if day + timedelta(days=i) >= date.today()]
    return render_template("search.html", flights=flights, origin=origin, dest=dest, day=day,
                           pax=pax, fare=fare, fares=FARES, days=days)


PASSPORT_RE = re.compile(r"^[A-Z]{2}\d{7}$")
NAME_RE = re.compile(r"^[A-Za-z'‘’ -]{2,40}$")
PHONE_RE = re.compile(r"^\+998\d{9}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.route("/book/<flight_id>", methods=["GET", "POST"])
def book(flight_id):
    flight = get_flight(flight_id)
    if not flight:
        abort(404)
    fare = request.values.get("fare", "econom")
    if fare not in FARES:
        fare = "econom"
    pax_raw = request.values.get("pax", "1")
    pax = int(pax_raw) if pax_raw.isdigit() and 1 <= int(pax_raw) <= MAX_PAX else 1
    price = flight["prices"][fare]

    if datetime.fromisoformat(flight["departure"]) < datetime.now() + timedelta(hours=2):
        flash("Bu reysga sotuv yopilgan.", "error")
        return redirect(url_for("index"))

    form, errors = {}, {}
    if request.method == "POST":
        form = request.form.to_dict()
        passengers = []
        for i in range(pax):
            last = form.get(f"last_name_{i}", "").strip().upper()
            first = form.get(f"first_name_{i}", "").strip().upper()
            passport = form.get(f"passport_{i}", "").strip().upper().replace(" ", "")
            birth = form.get(f"birth_{i}", "").strip()
            gender = form.get(f"gender_{i}", "")
            if not NAME_RE.match(last):
                errors[f"last_name_{i}"] = "Familiyani lotin harflarida kiriting (pasportdagidek)"
            if not NAME_RE.match(first):
                errors[f"first_name_{i}"] = "Ismni lotin harflarida kiriting (pasportdagidek)"
            if not PASSPORT_RE.match(passport):
                errors[f"passport_{i}"] = "Format: AA1234567"
            try:
                bd = date.fromisoformat(birth)
                if bd > date.today() or bd.year < 1900:
                    raise ValueError
            except ValueError:
                errors[f"birth_{i}"] = "Tug'ilgan sanani to'g'ri kiriting"
            if gender not in ("M", "F"):
                errors[f"gender_{i}"] = "Jinsini tanlang"
            passengers.append({"last_name": last, "first_name": first, "passport": passport,
                               "birth": birth, "gender": gender})
        phone = re.sub(r"[\s()-]", "", form.get("phone", ""))
        if phone and not phone.startswith("+"):
            phone = "+" + phone
        email = form.get("email", "").strip()
        if not PHONE_RE.match(phone):
            errors["phone"] = "+998 dan keyin 9 ta raqam kiriting (masalan, +998 90 123 45 67)"
        if email and not EMAIL_RE.match(email):
            errors["email"] = "Elektron pochta noto'g'ri"
        if not form.get("agree"):
            errors["agree"] = "Shartlarga rozilik bildiring"

        if not errors:
            expire_old_bookings()
            conn = db()
            conn.execute("BEGIN IMMEDIATE")
            if flight["capacity"] - seats_taken(flight_id) < pax:
                conn.rollback()
                flash("Afsuski, bu reysda yetarli bo'sh joy qolmadi.", "error")
            else:
                pnr = "".join(secrets.choice(string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789")
                              for _ in range(6))
                token = uuid.uuid4().hex
                cur = conn.execute(
                    "INSERT INTO bookings (pnr, token, flight_id, flight_json, fare, passengers_json, seats, "
                    "phone, email, amount, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?, 'pending', ?)",
                    (pnr, token, flight_id, json.dumps(flight, ensure_ascii=False), fare,
                     json.dumps(passengers, ensure_ascii=False), pax, phone, email, price * pax, now()))
                conn.commit()
                return redirect(url_for("booking", booking_id=cur.lastrowid, t=token))

    return render_template("book.html", flight=flight, fare=fare, fare_info=FARES[fare], pax=pax,
                           price=price, total=price * pax, form=form, errors=errors)


def load_booking_or_404(booking_id):
    b = get_booking(booking_id)
    if not b or not secrets.compare_digest(request.args.get("t", ""), b["token"]):
        abort(404)
    return b


@app.route("/booking/<int:booking_id>")
def booking(booking_id):
    b = load_booking_or_404(booking_id)
    if b["status"] != "paid" and has_open_payment(b["id"]):
        sync_payments(b["id"])          # mijoz CLIC'dan qaytmay sahifani yopgan bo'lsa ham holat yangilanadi
        b = get_booking(booking_id)
    view = booking_view(b)
    deadline = datetime.fromisoformat(b["created_at"]) + timedelta(minutes=HOLD_MINUTES)
    return render_template("booking.html", b=view, deadline=deadline.isoformat(timespec="seconds"))


@app.route("/booking/<int:booking_id>/pay", methods=["POST"])
def pay(booking_id):
    """CLIC'da onlayn to'lov yaratib, mijozni CLIC to'lov sahifasiga yo'naltiradi."""
    b = load_booking_or_404(booking_id)
    back = redirect(url_for("booking", booking_id=booking_id, t=b["token"]))
    if b["status"] == "paid":
        return back
    if b["status"] != "pending" or is_expired(b):
        flash("Bu bronni to'lab bo'lmaydi: muddati tugagan yoki bekor qilingan.", "error")
        return back
    if not clic.configured():
        flash("To'lov tizimi sozlanmagan (CLIC_API_KEY yo'q). Administratorga murojaat qiling.", "error")
        return back

    deadline = datetime.fromisoformat(b["created_at"]) + timedelta(minutes=HOLD_MINUTES)
    expires_in = int((deadline - datetime.now()).total_seconds())
    if expires_in < 60:
        flash("Bron muddati tugash arafasida. Iltimos, qaytadan bron qiling.", "error")
        return back
    return_url = request.host_url.rstrip("/") + url_for("pay_return", booking_id=b["id"], t=b["token"])
    try:
        status, resp = clic.create_checkout(
            order_id=f"nvairways-{b['id']}", amount=b["amount"],
            description=f"Aviachipta {b['pnr']}: {json.loads(b['flight_json'])['origin_city']} → "
                        f"{json.loads(b['flight_json'])['dest_city']}",
            return_url=return_url, expires_in=expires_in)
    except clic.ClicUnavailable as exc:
        app.logger.warning("CLIC ulanish xatosi, bron %s: %s", b["id"], exc)
        flash("To'lov tizimiga ulanib bo'lmadi. Birozdan so'ng qayta urinib ko'ring.", "error")
        return back
    if not resp.get("ok"):
        app.logger.info("CLIC checkout rad etdi, bron %s: HTTP %s %s", b["id"], status, resp)
        flash(clic.error_message(resp), "error")
        return back

    co = resp["checkout"]
    conn = db()
    conn.execute(
        "INSERT INTO payments (booking_id, clic_checkout_id, amount, status, created_at, updated_at) "
        "VALUES (?,?,?, 'processing', ?, ?) ON CONFLICT(clic_checkout_id) DO NOTHING",
        (b["id"], co["id"], b["amount"], now(), now()))
    conn.commit()
    if co["status"] == "paid":          # avval to'langan (masalan, boshqa oynada)
        sync_payments(b["id"])
        return back
    return redirect(co["pay_url"])


@app.route("/booking/<int:booking_id>/paid")
def pay_return(booking_id):
    """CLIC mijozni shu yerga qaytaradi. Havoladagi status'ga ishonmaymiz — API orqali tekshiramiz."""
    b = load_booking_or_404(booking_id)
    result = sync_payments(b["id"])
    if result == "paid":
        flash("To'lov muvaffaqiyatli amalga oshirildi. Chiptangiz tayyor!", "ok")
    elif result == "unavailable":
        flash("To'lov holatini tekshirib bo'lmadi (CLIC javob bermadi). Sahifani birozdan so'ng yangilang.", "error")
    elif get_booking(booking_id)["status"] != "paid":
        flash("To'lov amalga oshmadi yoki bekor qilindi. Qayta urinib ko'rishingiz mumkin.", "error")
    return redirect(url_for("booking", booking_id=booking_id, t=b["token"]))


def has_open_payment(booking_id) -> bool:
    return db().execute("SELECT 1 FROM payments WHERE booking_id=? AND status='processing'",
                        (booking_id,)).fetchone() is not None


def sync_payments(booking_id) -> str | None:
    """Bronning ochiq to'lovlari holatini CLIC'dan so'raydi va bazaga yozadi.
    'paid', 'unavailable' yoki None qaytaradi."""
    conn = db()
    rows = conn.execute("SELECT * FROM payments WHERE booking_id=? AND status='processing'",
                        (booking_id,)).fetchall()
    result = None
    for p in rows:
        try:
            status, resp = clic.get_checkout(p["clic_checkout_id"])
        except clic.ClicUnavailable as exc:
            app.logger.warning("CLIC holatini olib bo'lmadi, to'lov %s: %s", p["id"], exc)
            result = result or "unavailable"
            continue
        if not resp.get("ok"):
            app.logger.warning("CLIC checkout %s: HTTP %s %s", p["clic_checkout_id"], status, resp)
            continue
        co = resp["checkout"]
        if co["status"] == "paid":
            tx = co.get("transaction") or {}
            if abs(float(co["amount"]) - p["amount"]) >= 0.01:   # bo'lishi mumkin emas, lekin tekshiramiz
                conn.execute("UPDATE payments SET status='failed', error_code='amount_mismatch', updated_at=? "
                             "WHERE id=?", (now(), p["id"]))
                continue
            conn.execute("UPDATE payments SET status='paid', clic_tx_id=?, card_mask=?, updated_at=? WHERE id=?",
                         (co.get("transaction_id"), tx.get("card_number"), now(), p["id"]))
            # Bron muddati shu orada tugagan bo'lsa ham — pul yechilgan, demak chipta beriladi
            conn.execute("UPDATE bookings SET status='paid', paid_at=? WHERE id=? AND status!='paid'",
                         (now(), booking_id))
            result = "paid"
        elif co["status"] in ("cancelled", "expired"):
            conn.execute("UPDATE payments SET status='failed', error_code=?, updated_at=? WHERE id=?",
                         (co["status"], now(), p["id"]))
    conn.commit()
    return result


@app.route("/find", methods=["GET", "POST"])
def find_booking():
    if request.method == "POST":
        pnr = request.form.get("pnr", "").strip().upper()
        phone = re.sub(r"[\s()+-]", "", request.form.get("phone", ""))
        b = db().execute("SELECT * FROM bookings WHERE pnr=?", (pnr,)).fetchone()
        if b and re.sub(r"\D", "", b["phone"]) == phone:
            return redirect(url_for("booking", booking_id=b["id"], t=b["token"]))
        flash("Bron topilmadi. Bron kodi va telefon raqamini tekshiring.", "error")
    return render_template("find.html")


@app.errorhandler(404)
def not_found(_e):
    return render_template("404.html"), 404


init_db()

if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5001)),
            debug=os.environ.get("DEBUG") == "1")
