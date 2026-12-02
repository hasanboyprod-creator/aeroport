"""O'zbekiston aeroportlari va reyslar generatori.

Reyslar har bir yo'nalish + sana uchun deterministik tarzda yaratiladi
(bir xil so'rov har doim bir xil reyslarni qaytaradi), shuning uchun alohida
reyslar jadvali kerak emas. Bron qilinganda reys ma'lumoti bronga nusxalanadi.
"""
import hashlib
import math
import random
from datetime import date, datetime, timedelta

AIRPORTS = {
    "TAS": {"city": "Toshkent", "name": "Islom Karimov nomidagi xalqaro aeroport", "lat": 41.257, "lon": 69.281},
    "SKD": {"city": "Samarqand", "name": "Samarqand xalqaro aeroporti", "lat": 39.700, "lon": 66.984},
    "BHK": {"city": "Buxoro", "name": "Buxoro xalqaro aeroporti", "lat": 39.775, "lon": 64.483},
    "NMA": {"city": "Namangan", "name": "Namangan aeroporti", "lat": 40.984, "lon": 71.557},
    "AZN": {"city": "Andijon", "name": "Andijon aeroporti", "lat": 40.728, "lon": 72.294},
    "FEG": {"city": "Farg'ona", "name": "Farg'ona aeroporti", "lat": 40.359, "lon": 71.745},
    "KSQ": {"city": "Qarshi", "name": "Qarshi aeroporti", "lat": 38.833, "lon": 65.922},
    "TMJ": {"city": "Termiz", "name": "Termiz aeroporti", "lat": 37.287, "lon": 67.310},
    "NVI": {"city": "Navoiy", "name": "Navoiy xalqaro aeroporti", "lat": 40.117, "lon": 65.171},
    "UGC": {"city": "Urganch", "name": "Urganch xalqaro aeroporti", "lat": 41.584, "lon": 60.642},
    "NCU": {"city": "Nukus", "name": "Nukus aeroporti", "lat": 42.488, "lon": 59.623},
}

# Barcha reyslar NV Airways tomonidan bajariladi
AIRLINES = [{"code": "NV", "name": "NV Airways"}]

AIRCRAFT = ["Airbus A320", "Boeing 737-800", "ATR 72-600", "Airbus A321neo"]
CAPACITY = {"Airbus A320": 150, "Boeing 737-800": 160, "ATR 72-600": 70, "Airbus A321neo": 190}
FARES = {
    "econom": {"label": "Ekonom", "mult": 1.0, "baggage": "20 kg"},
    "biznes": {"label": "Biznes", "mult": 2.4, "baggage": "30 kg"},
}


def distance_km(a: str, b: str) -> float:
    p, q = AIRPORTS[a], AIRPORTS[b]
    lat1, lon1, lat2, lon2 = map(math.radians, (p["lat"], p["lon"], q["lat"], q["lon"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def _rng(*parts) -> random.Random:
    seed = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def _round_price(x: float) -> int:
    return int(round(x / 1000.0)) * 1000


def generate_flights(origin: str, dest: str, day: date) -> list[dict]:
    """Berilgan yo'nalish va sana uchun reyslar ro'yxati (vaqt bo'yicha saralangan)."""
    if origin not in AIRPORTS or dest not in AIRPORTS or origin == dest:
        return []
    rng = _rng(origin, dest, day.isoformat())
    dist = distance_km(origin, dest)
    # 40 daqiqa uchish/qo'nish + ~750 km/soat
    minutes = int(40 + dist / 750 * 60)
    minutes = int(round(minutes / 5.0)) * 5
    count = rng.randint(2, 4)
    hours = sorted(rng.sample(range(6, 23), count))
    flights = []
    for idx, hour in enumerate(hours):
        airline = rng.choice(AIRLINES)
        aircraft = rng.choice(AIRCRAFT)
        dep = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour, minutes=rng.choice([0, 10, 20, 30, 40, 50]))
        arr = dep + timedelta(minutes=minutes)
        base = 280_000 + dist * 950
        base *= 1 + (rng.random() - 0.5) * 0.3  # ±15%
        if hour < 8 or hour > 20:
            base *= 0.9  # erta/kech reyslar arzonroq
        flights.append({
            "id": f"{origin}-{dest}-{day.isoformat()}-{idx}",
            "number": f"{airline['code']} {rng.randint(100, 999)}",
            "airline": airline["name"],
            "aircraft": aircraft,
            "capacity": CAPACITY[aircraft],
            "origin": origin,
            "dest": dest,
            "origin_city": AIRPORTS[origin]["city"],
            "dest_city": AIRPORTS[dest]["city"],
            "departure": dep.isoformat(timespec="minutes"),
            "arrival": arr.isoformat(timespec="minutes"),
            "duration_min": minutes,
            "prices": {k: _round_price(base * f["mult"]) for k, f in FARES.items()},
        })
    return flights


def get_flight(flight_id: str) -> dict | None:
    try:
        origin, dest, y, m, d, idx = flight_id.split("-")
        day = date(int(y), int(m), int(d))
        idx = int(idx)
    except (ValueError, TypeError):
        return None
    for f in generate_flights(origin, dest, day):
        if f["id"] == flight_id:
            return f
    return None
