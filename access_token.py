# -*- coding: utf-8 -*-
"""Подписанный токен доступа для игры (проверяется в miniapp/index.html).

Формат: base64url(JSON {"u": telegram_id, "a": "full"|"demo", "s": старт_демо_мс}) +
"." + base64url(подпись ECDSA P-256 / SHA-256 в виде r||s по первой части)."""
import base64
import json
import logging
import os

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from config import ACCESS_KEY_FILE, ACCESS_PRIVATE_KEY

_key = None


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _private_key():
    global _key
    if _key is None:
        if ACCESS_PRIVATE_KEY:
            pem = ACCESS_PRIVATE_KEY.replace("\\n", "\n").encode()
        else:
            with open(ACCESS_KEY_FILE, "rb") as f:
                pem = f.read()
        _key = serialization.load_pem_private_key(pem, password=None)
    return _key


def make_token(user_id, access, started_ms=None):
    """Токен или None, если ключа нет / подписать не удалось."""
    try:
        payload = {"u": int(user_id), "a": access}
        if access == "demo":
            if not started_ms:
                return None
            payload["s"] = int(started_ms)
        head = _b64(json.dumps(payload, separators=(",", ":")).encode())
        r, s = decode_dss_signature(_private_key().sign(head.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{head}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    except Exception:
        logging.exception("Не удалось подписать токен доступа")
        return None
