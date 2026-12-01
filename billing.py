# -*- coding: utf-8 -*-
"""Оплата доступа через Platega (разовая, PRICE_RUB ₽).

start_checkout создаёт платёж и присылает ссылку; оплату замечает фоновая
poll_loop (раз в 10 с) или кнопка «Я оплатил(а)». Зачисление — ровно один раз
(payments_store.claim_credit). Платёж с неверной суммой не засчитывается —
админам приходит предупреждение."""
import asyncio
import enum
import logging
import uuid

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import payments_store
import platega
import storage
from config import ADMIN_NOTIFY_IDS, PRICE_RUB

POLL_INTERVAL_SECONDS = 10
PENDING_MAX_AGE_MINUTES = 30
_bot_username = None


class CheckResult(enum.Enum):
    CREDITED = "credited"
    ALREADY = "already"
    WAITING = "waiting"
    CANCELED = "canceled"
    MISMATCH = "mismatch"
    CHARGEBACK = "chargeback"
    ERROR = "error"


async def _notify_admins(bot, text):
    for admin_id in ADMIN_NOTIFY_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            logging.warning("Не удалось написать администратору %s", admin_id)


def _pay_message(url, order_id, minutes):
    text = (
        f"💳 Доступ к Академии Рыжика — {PRICE_RUB} ₽, один раз и навсегда.\n\n"
        f"Нажмите «Оплатить» — откроется защищённая страница оплаты (карта или СБП). Ссылка действует "
        f"{minutes} мин. После оплаты доступ откроется сам, обычно в течение минуты."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"💳 Оплатить {PRICE_RUB} ₽", url=url)],
        [InlineKeyboardButton(text="🔄 Я оплатил(а) — проверить", callback_data=f"paycheck:{order_id}")],
    ])
    return text, kb


async def start_checkout(bot, user_id, username):
    """Присылает ссылку на оплату. Возвращает текст ошибки для пользователя или None."""
    global _bot_username
    if not platega.is_configured():
        return "Оплата пока не подключена 😔 Напишите в «🆘 Помощь» — мы откроем доступ вручную."
    active = payments_store.active_for_user(user_id)
    if active:   # не плодим счета: повторно показываем действующую ссылку
        order_id, row, left = active
        text, kb = _pay_message(row["url"], order_id, max(1, left // 60))
        await bot.send_message(user_id, text, reply_markup=kb)
        return None
    if _bot_username is None:
        _bot_username = (await bot.get_me()).username
    order_id = uuid.uuid4().hex
    try:
        created = await platega.create_payment(
            amount_rub=PRICE_RUB, description="Доступ к Академии Рыжика", order_id=order_id,
            user_id=user_id, username=username, return_url=f"https://t.me/{_bot_username}")
    except platega.PlategaError:
        logging.exception("Не удалось создать платёж Platega (user=%s)", user_id)
        return "Не получилось создать счёт. Попробуйте ещё раз через минуту 🙏"
    payments_store.create(order_id, user_id, PRICE_RUB, created.transaction_id, created.url, created.expires_in_seconds)
    text, kb = _pay_message(created.url, order_id, max(1, created.expires_in_seconds // 60))
    await bot.send_message(user_id, text, reply_markup=kb)
    return None


async def check_payment(bot, order_id, deliver_access):
    """Спрашивает Platega о платеже; если оплачен — открывает доступ (один раз)."""
    row = payments_store.get(order_id)
    if row is None or not row.get("transaction_id"):
        return CheckResult.ERROR
    if row["credited_at"] is not None:
        return CheckResult.ALREADY
    try:
        state = await platega.get_status(row["transaction_id"])
    except platega.PlategaError:
        logging.warning("Platega: не удалось узнать статус платежа %s", order_id)
        return CheckResult.ERROR

    if state.status == platega.CONFIRMED:
        wrong = (state.amount is not None and abs(state.amount - row["amount_rub"]) > 0.01) or \
                (bool(state.currency) and state.currency.upper() != "RUB")
        if wrong:
            if payments_store.set_status(order_id, "MISMATCH", only_if="PENDING"):
                await _notify_admins(bot, f"⚠️ Платёж {order_id}: сумма не совпала (ожидали {row['amount_rub']} ₽, "
                                          f"в Platega {state.amount} {state.currency}). Доступ НЕ открыт, проверьте.")
            return CheckResult.MISMATCH
        if not payments_store.claim_credit(order_id):
            return CheckResult.ALREADY
        user_id = row["user_id"]
        storage.record_payment(user_id, charge_id=order_id, amount_kopecks=int(round(row["amount_rub"] * 100)))
        logging.info("ОПЛАТА: user=%s order=%s сумма=%s ₽", user_id, order_id, row["amount_rub"])
        await deliver_access(user_id, row["amount_rub"])
        return CheckResult.CREDITED

    if state.status == platega.CANCELED:
        if payments_store.set_status(order_id, "CANCELED", only_if="PENDING"):
            try:
                await bot.send_message(row["user_id"], "Оплата не прошла или время ссылки истекло. "
                                                       "Нажмите «🚀 Старт» → «💳 Оплатить», чтобы попробовать снова.")
            except Exception:
                pass
        return CheckResult.CANCELED

    if state.status == platega.CHARGEBACKED:
        if payments_store.set_status(order_id, "CHARGEBACKED"):
            await _notify_admins(bot, f"⚠️ Платёж {order_id} ({row['amount_rub']} ₽, пользователь {row['user_id']}) "
                                      "возвращён банком (чарджбэк).")
        return CheckResult.CHARGEBACK
    return CheckResult.WAITING


async def poll_loop(bot, deliver_access):
    """Раз в 10 секунд проверяет ожидающие платежи (пока ключей Platega нет — ничего не делает)."""
    while True:
        try:
            if platega.is_configured():
                payments_store.expire_old(PENDING_MAX_AGE_MINUTES)
                for order_id in payments_store.list_pending(PENDING_MAX_AGE_MINUTES):
                    try:
                        await check_payment(bot, order_id, deliver_access)
                    except Exception:
                        logging.exception("Ошибка проверки платежа %s", order_id)
        except Exception:
            logging.exception("Ошибка фоновой проверки платежей")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
