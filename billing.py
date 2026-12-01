# -*- coding: utf-8 -*-
"""Оплата через Platega — ПОКА ЗАГЛУШКА.

Формат API Platega не сверен с документацией (она недоступна из среды, где
писался бот), поэтому реальные запросы не отправляются. Бот работает целиком
(демо, согласие, FAQ), а кнопка оплаты честно сообщает, что оплата не подключена.
Для подключения реализуйте start_checkout / check_payment / poll_loop (хранилище
счетов — payments_store.py уже готово)."""
import asyncio
import enum
import logging


class CheckResult(enum.Enum):
    CREDITED = "credited"
    ALREADY = "already"
    WAITING = "waiting"
    CANCELED = "canceled"
    MISMATCH = "mismatch"
    ERROR = "error"


async def start_checkout(bot, user_id, username):
    """Возвращает текст ошибки для пользователя (или None, если ссылка отправлена)."""
    logging.warning("Оплата Platega ещё не подключена (user=%s)", user_id)
    return "Оплата пока не подключена 😔 Напишите в «🆘 Помощь» — мы откроем доступ вручную."


async def check_payment(bot, order_id, deliver_access):
    return CheckResult.ERROR


async def poll_loop(bot, deliver_access):
    while True:      # нечего проверять, пока оплата не подключена
        await asyncio.sleep(3600)
