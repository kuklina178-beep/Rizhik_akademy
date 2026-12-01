# -*- coding: utf-8 -*-
"""Данные бота в одном JSON-файле users.json: согласие, демо, оплата, версия
закреплённых кнопок. Запись атомарная (через временный файл) и под замком."""
import json
import os
import threading
from datetime import datetime, timezone

DEMO_SECTIONS_HOURS = 24

_LOCK = threading.Lock()
from config import DATA_DIR, FREE_ACCESS_IDS

_PATH = os.path.join(DATA_DIR, "users.json")


def _now():
    return datetime.now(timezone.utc).isoformat()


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


def _update(user_id, **fields):
    with _LOCK:
        data = _load()
        row = data.setdefault(str(user_id), {})
        row.update(fields)
        _save(data)


def _get(user_id, key, default=None):
    with _LOCK:
        return _load().get(str(user_id), {}).get(key, default)


def has_consent(user_id, version) -> bool:
    return _get(user_id, "consent_version") == version


def record_consent(user_id, version):
    _update(user_id, consent_version=version, consent_at=_now())


def kb_version(user_id):
    return _get(user_id, "kb_version")


def set_kb_version(user_id, version):
    _update(user_id, kb_version=version)


def demo_started_at(user_id):
    return _get(user_id, "demo_started_at")


def start_demo(user_id):
    """Фиксирует момент первой выдачи демо (повторно не меняет)."""
    with _LOCK:
        data = _load()
        row = data.setdefault(str(user_id), {})
        if not row.get("demo_started_at"):
            row["demo_started_at"] = _now()
            _save(data)


def has_paid(user_id) -> bool:
    if int(user_id) in FREE_ACCESS_IDS:      # владелец и приглашённые: полный доступ без оплаты
        return True
    return bool(_get(user_id, "paid_at"))


def record_payment(user_id, charge_id, amount_kopecks):
    _update(user_id, paid_at=_now(), charge_id=str(charge_id), amount_kopecks=int(amount_kopecks))


def delete_personal_data(user_id) -> int:
    """Отзыв согласия. Записи об оплате и дата демо остаются (учёт по закону).
    Возвращает число удалённых отзывов (в этой версии отзывы не хранятся — 0)."""
    with _LOCK:
        data = _load()
        row = data.get(str(user_id))
        if row:
            for key in ("consent_version", "consent_at"):
                row.pop(key, None)
            _save(data)
    return 0
