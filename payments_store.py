# -*- coding: utf-8 -*-
"""Платежи Platega: простой JSON-файл payments.json (рядом с users.json).

Запись: order_id -> {user_id, amount_rub, transaction_id, url, status,
created_at, expires_at, credited_at}. Статусы: PENDING, CONFIRMED, CANCELED,
EXPIRED, MISMATCH, CHARGEBACKED. Зачисление (claim_credit) атомарно под замком:
даже если оплату одновременно заметят фоновая проверка и кнопка «Я оплатил(а)»,
доступ откроется ровно один раз.
"""
import json
import os
import threading
from datetime import datetime, timedelta, timezone

_LOCK = threading.Lock()
from config import DATA_DIR

_PATH = os.path.join(DATA_DIR, "payments.json")


def _now():
    return datetime.now(timezone.utc)


def _load():
    if not os.path.exists(_PATH):
        return {}
    with open(_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(data):
    tmp = _PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _PATH)


def create(order_id, user_id, amount_rub, transaction_id, url, expires_in_seconds):
    with _LOCK:
        data = _load()
        data[order_id] = {
            "user_id": int(user_id),
            "amount_rub": amount_rub,
            "transaction_id": transaction_id,
            "url": url,
            "status": "PENDING",
            "created_at": _now().isoformat(),
            "expires_at": (_now() + timedelta(seconds=expires_in_seconds)).isoformat(),
            "credited_at": None,
        }
        _save(data)


def get(order_id):
    with _LOCK:
        row = _load().get(order_id)
        return dict(row) if row else None


def active_for_user(user_id, min_seconds_left=90):
    """Неоплаченная ссылка этого пользователя, которая ещё действует (чтобы
    не плодить несколько счетов и не дать заплатить дважды)."""
    with _LOCK:
        for order_id, row in _load().items():
            if row["user_id"] == int(user_id) and row["status"] == "PENDING":
                left = (datetime.fromisoformat(row["expires_at"]) - _now()).total_seconds()
                if left > min_seconds_left:
                    return order_id, dict(row), int(left)
    return None


def list_pending(max_age_minutes):
    with _LOCK:
        border = _now() - timedelta(minutes=max_age_minutes)
        return [oid for oid, row in _load().items()
                if row["status"] == "PENDING" and datetime.fromisoformat(row["created_at"]) >= border]


def expire_old(max_age_minutes):
    with _LOCK:
        data = _load()
        border = _now() - timedelta(minutes=max_age_minutes)
        changed = False
        for row in data.values():
            if row["status"] == "PENDING" and datetime.fromisoformat(row["created_at"]) < border:
                row["status"] = "EXPIRED"
                changed = True
        if changed:
            _save(data)


def set_status(order_id, status, only_if=None) -> bool:
    with _LOCK:
        data = _load()
        row = data.get(order_id)
        if not row or (only_if and row["status"] != only_if):
            return False
        row["status"] = status
        _save(data)
        return True


def claim_credit(order_id) -> bool:
    """True — только первому, кто успел; дальше всегда False."""
    with _LOCK:
        data = _load()
        row = data.get(order_id)
        if not row or row["credited_at"] is not None:
            return False
        row["status"] = "CONFIRMED"
        row["credited_at"] = _now().isoformat()
        _save(data)
        return True
