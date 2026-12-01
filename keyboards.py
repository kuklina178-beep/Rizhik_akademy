# -*- coding: utf-8 -*-
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton,
    WebAppInfo,
)

import access_token
import consent
import docs
import faq
from config import MINIAPP_URL, PRICE_RUB

HELP_BUTTON_TEXT = "🆘 Помощь"
START_BUTTON_TEXT = "🚀 Старт"
FAQ_BUTTON_TEXT = "❓ FAQ"

# Версия раскладки закреплённых кнопок. Telegram меняет reply-клавиатуру у
# пользователя только когда бот присылает сообщение с ней, поэтому main.py
# сам досылает кнопки каждому, у кого сохранена другая версия. Меняйте строку
# при любой правке PERSISTENT_KB.
KB_VERSION = "2026-10-12-v3"

# Не исчезающие кнопки "Старт"/"FAQ"/"Помощь" — reply-клавиатура,
# а не inline: inline-кнопки живут на одном сообщении и теряются в потоке
# чата, reply-клавиатура остаётся закреплённой внизу экрана всегда, вне
# зависимости от того, что бот прислал последним. Прикрепляем её к каждому
# ответу бота.
PERSISTENT_KB = ReplyKeyboardMarkup(
    keyboard=[
        [
            KeyboardButton(text=START_BUTTON_TEXT),
            KeyboardButton(text=FAQ_BUTTON_TEXT),
            KeyboardButton(text=HELP_BUTTON_TEXT),
        ],
    ],
    resize_keyboard=True,
    is_persistent=True,
)


def faq_menu_kb() -> InlineKeyboardMarkup:
    # по одной кнопке в ряд: подписи длинные, так их проще читать и нажимать
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=f"faq:{key}")]
        for key, label, _text in faq.ENTRIES
    ])


def faq_back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="⬅️ К списку вопросов", callback_data="faq:menu")
    ]])


def consent_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=consent.POLICY_BUTTON_LABEL, callback_data="doc:privacy:0")],
        [InlineKeyboardButton(text=consent.OFFER_BUTTON_LABEL, callback_data="doc:offer:0")],
        [InlineKeyboardButton(text=consent.YES_BUTTON_LABEL, callback_data=consent.CALLBACK_YES)],
    ])


def doc_kb(kind: str, page: int) -> InlineKeyboardMarkup:
    """Листалка документа: ◀️ 1/3 ▶️ и «Закрыть» (как в «Сказочном конструкторе»)."""
    total = len(docs.pages(kind))
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"doc:{kind}:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{total}", callback_data="doc:noop"))
    if page < total - 1:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"doc:{kind}:{page + 1}"))
    return InlineKeyboardMarkup(inline_keyboard=[
        nav,
        [InlineKeyboardButton(text="✖️ Закрыть", callback_data="doc:close")],
    ])


def delete_data_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗑 Да, удалить", callback_data="deletedata:yes")],
        [InlineKeyboardButton(text="Отмена", callback_data="deletedata:no")],
    ])


def _miniapp_url(user_id, access: str, started_ms=None):
    """Ссылка на игру с подписанным токеном доступа (см. access_token.py).
    access="full" — без ограничений; access="demo" — уровень 1 «Первые шаги»
    бессрочно, «Алфавит» и «Числа» — 24 часа от started_ms (момент первой
    выдачи демо, storage.demo_started_at); остальное игра закрывает сама.
    Токен привязан к Telegram ID: чужую или подделанную ссылку игра не примет.
    None — если подписать не удалось."""
    token = access_token.make_token(user_id, access, started_ms)
    if token is None:
        return None
    return f"{MINIAPP_URL}?t={token}"


def open_app_kb(user_id, access: str = "full", started_ms=None):
    url = _miniapp_url(user_id, access, started_ms)
    if url is None:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🦊 Открыть Академию", web_app=WebAppInfo(url=url))
    ]])


def demo_active_kb(user_id, started_ms):
    url = _miniapp_url(user_id, "demo", started_ms)
    if url is None:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🦊 Первый уровень — бесплатно", web_app=WebAppInfo(url=url))],
        [InlineKeyboardButton(text=f"💳 Оплатить {PRICE_RUB} ₽ — открыть всё", callback_data="pay")],
    ])
