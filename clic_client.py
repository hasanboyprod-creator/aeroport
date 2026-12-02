"""CLIC tizimi (~/clic_system) API mijozi — onlayn to'lov (checkout).

Oqim:
  1. create_checkout() — CLIC'da to'lov yaratiladi, javobda pay_url keladi.
  2. Mijoz pay_url'ga yo'naltiriladi: CLIC'ga kiradi/ro'yxatdan o'tadi va parol bilan tasdiqlaydi.
  3. CLIC mijozni return_url'ga qaytaradi. Natijani havoladagi parametrlarga ishonmasdan
     get_checkout() orqali serverdan-serverga tekshiramiz.

Sozlash (muhit o'zgaruvchilari yoki .env):
    CLIC_API_URL  — masalan http://127.0.0.1:5000/api/v1
    CLIC_API_KEY  — CLIC admin panel → API kalitlar (clic_...)
"""
import json
import os
import urllib.error
import urllib.request

API_URL = os.environ.get("CLIC_API_URL", "http://127.0.0.1:5000/api/v1").rstrip("/")
API_KEY = os.environ.get("CLIC_API_KEY", "").strip()
TIMEOUT = 15


class ClicUnavailable(Exception):
    """CLIC serveriga ulanib bo'lmadi yoki javob noaniq."""


def configured() -> bool:
    return bool(API_KEY)


def _call(method: str, path: str, body: dict | None = None):
    headers = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API_URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            raise ClicUnavailable(f"CLIC HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ClicUnavailable(str(e)) from e


def create_checkout(order_id: str, amount: int, description: str, return_url: str,
                    expires_in: int) -> tuple[int, dict]:
    """To'lov yaratadi. Bitta order_id uchun faol to'lov bo'lsa, CLIC o'shani qaytaradi."""
    return _call("POST", "/checkouts", {"order_id": order_id, "amount": amount, "description": description,
                                        "return_url": return_url, "expires_in": expires_in})


def get_checkout(checkout_id: int) -> tuple[int, dict]:
    return _call("GET", f"/checkouts/{checkout_id}")


ERROR_MESSAGES = {
    "invalid_api_key": "To'lov tizimi sozlanmagan (API kalit noto'g'ri). Administratorga murojaat qiling.",
    "revoked_api_key": "To'lov tizimi sozlanmagan (API kalit bekor qilingan). Administratorga murojaat qiling.",
    "missing_api_key": "To'lov tizimi sozlanmagan. Administratorga murojaat qiling.",
    "order_conflict": "Bu bron uchun boshqa summali to'lov mavjud. Administratorga murojaat qiling.",
}


def error_message(resp: dict) -> str:
    err = (resp or {}).get("error") or {}
    code = err.get("code", "")
    if code == "validation_error" and err.get("fields"):
        return " ".join(err["fields"].values())
    return ERROR_MESSAGES.get(code) or err.get("message") or "To'lovni boshlab bo'lmadi."
