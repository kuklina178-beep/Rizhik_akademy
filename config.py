# -*- coding: utf-8 -*-
"""Настройки бота из файла .env (см. .env.example)."""
import os
import re

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))


def _int_list(value: str):
    # берём только числа: «Id: 123456», «123456, 789» — лишний текст не мешает
    return [int(x) for x in re.findall(r"-?\d+", value)]


BOT_TOKEN = os.getenv("BOT_TOKEN", "")
# на BotHost переживает перезапуски только папка DATA_DIR
DATA_DIR = os.getenv("DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
os.makedirs(DATA_DIR, exist_ok=True)
# если переменная не задана — адрес игры на GitHub Pages
MINIAPP_URL = (os.getenv("MINIAPP_URL") or "https://kuklina178-beep.github.io/ryzhik-academy/").strip().strip("'\"")
PRICE_RUB = int(os.getenv("PRICE_RUB", "990"))
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "").lstrip("@")
ADMIN_NOTIFY_IDS = _int_list(os.getenv("ADMIN_NOTIFY_IDS", ""))
# кому игра открыта полностью и бесплатно: владелец (ADMIN_NOTIFY_IDS) и все из FREE_ACCESS_IDS
FREE_ACCESS_IDS = set(ADMIN_NOTIFY_IDS) | set(_int_list(os.getenv("FREE_ACCESS_IDS", "")))

# "platega" или "yookassa" (оплата через счёт Telegram)
PAYMENT_PROVIDER = os.getenv("PAYMENT_PROVIDER", "platega").lower()
YOOKASSA_PROVIDER_TOKEN = os.getenv("YOOKASSA_PROVIDER_TOKEN", "")
YOOKASSA_TAX_SYSTEM = os.getenv("YOOKASSA_TAX_SYSTEM", "")

PLATEGA_MERCHANT_ID = os.getenv("PLATEGA_MERCHANT_ID", "").strip()
PLATEGA_SECRET = os.getenv("PLATEGA_SECRET", "").strip()
PLATEGA_BASE_URL = os.getenv("PLATEGA_BASE_URL", "https://app.platega.io").rstrip("/")
# способ оплаты Platega: 2 — СБП, 11 — карта (уточните в кабинете)
PLATEGA_PAYMENT_METHOD = int(os.getenv("PLATEGA_PAYMENT_METHOD", "2"))

# закрытый ключ подписи доступа (PEM-файл рядом с ботом); см. gen_keys.py
ACCESS_KEY_FILE = os.getenv("ACCESS_KEY_FILE", os.path.join(os.path.dirname(__file__), "access_private.pem"))
# или сам ключ целиком в переменной (переводы строк можно писать как \n)
ACCESS_PRIVATE_KEY = os.getenv("ACCESS_PRIVATE_KEY", "")

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN пуст: заполните .env (см. .env.example)")
