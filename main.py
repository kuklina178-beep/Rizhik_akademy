import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import GetUpdates, SendPhoto
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, PreCheckoutQuery, LabeledPrice, FSInputFile, BotCommand, ErrorEvent,
)

import billing
import consent
import docs
import faq
import storage
from config import (
    BOT_TOKEN, MINIAPP_URL, YOOKASSA_PROVIDER_TOKEN, YOOKASSA_TAX_SYSTEM, PRICE_RUB,
    SUPPORT_USERNAME, ADMIN_NOTIFY_IDS, PAYMENT_PROVIDER,
)
from keyboards import (
    PERSISTENT_KB, KB_VERSION, HELP_BUTTON_TEXT, START_BUTTON_TEXT, FAQ_BUTTON_TEXT,
    consent_kb, open_app_kb, demo_active_kb,
    faq_menu_kb, faq_back_kb, doc_kb, delete_data_kb,
)

# Файл — обязателен: через планировщик задач бот запускается через
# pythonw.exe без окна консоли, там обычный StreamHandler некуда писать.
_LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(_LOG_DIR, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        RotatingFileHandler(
            os.path.join(_LOG_DIR, "bot.log"), maxBytes=5_000_000, backupCount=3, encoding="utf-8"
        ),
        logging.StreamHandler(),
    ],
)

class ResilientSession(AiohttpSession):
    """С сервера новые соединения до Telegram иногда «зависают» (SYN без ответа):
    приём сообщений идёт по уже открытому соединению, а ответ требует нового —
    и раньше бот ждал 20+ секунд и сдавался, пользователь видел тишину. Теперь
    любой запрос, кроме длинного getUpdates, делается с короткой попыткой (8 с;
    для загрузки картинок — 25 с) и до трёх повторов: зависшее соединение
    обычно не мешает следующей попытке. Эти запросы подвисают ДО отправки, так
    что дублей сообщений из-за повтора не будет."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # дольше держим простаивающие соединения открытыми: меньше новых «рукопожатий»
        self._connector_init["keepalive_timeout"] = 120

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetUpdates):
            return await super().make_request(bot, method, timeout=timeout)
        per_try = 25 if isinstance(method, SendPhoto) else 8
        last = None
        for attempt in range(1, 4):
            try:
                return await super().make_request(bot, method, timeout=per_try)
            except TelegramNetworkError as e:
                last = e
                logging.warning("Telegram не ответил на %s (попытка %d из 3)", type(method).__name__, attempt)
                await asyncio.sleep(0.3)
        raise last


# Общий таймаут сессии (для getUpdates: 20 + 10 с долгого опроса).
bot = Bot(token=BOT_TOKEN, session=ResilientSession(timeout=20))
dp = Dispatcher()


class KeyboardRefreshMiddleware(BaseMiddleware):
    """Закреплённые кнопки («Старт / FAQ / Помощь») у пользователя меняются
    только когда бот присылает сообщение с клавиатурой. Раньше это было лишь
    при /start, поэтому после смены раскладки (или если клавиатура пропала)
    кнопок не было, пока человек сам не нажмёт /start. Теперь при любом
    нажатии, если мы ещё не присылали актуальную версию (keyboards.KB_VERSION),
    бот после ответа досылает кнопки сам."""

    async def __call__(self, handler, event, data):
        result = await handler(event, data)
        try:
            if isinstance(event, Message):
                chat = event.chat
            else:
                chat = event.message.chat if getattr(event, "message", None) else None
            if chat is not None and chat.type == "private" and storage.kb_version(chat.id) != KB_VERSION:
                await bot.send_message(chat.id, "Кнопки внизу обновлены 👇", reply_markup=PERSISTENT_KB)
                storage.set_kb_version(chat.id, KB_VERSION)
        except Exception:
            logging.exception("Не удалось обновить закреплённые кнопки")
        return result


dp.message.outer_middleware(KeyboardRefreshMiddleware())
dp.callback_query.outer_middleware(KeyboardRefreshMiddleware())

# Бот работает только в личных чатах: если его добавят в группу, он молчит
# (иначе согласие, оплата и доступ привязывались бы к ID группы, а не человека).
dp.message.filter(F.chat.type == "private")
dp.callback_query.filter(F.message.chat.type == "private")

RYZHIK_WAVE_PHOTO = FSInputFile(
    os.path.join(os.path.dirname(__file__), "assets", "ryzhik_wave.png")
)

WELCOME_AFTER_PAYMENT_TEXT = (
    "Оплата прошла успешно! 🎉🦊\n\n"
    "Добро пожаловать в Академию! Впереди — 25 уровней вместе с Рыжиком: "
    "буквы, цифры и весёлые переменки между ними.\n\n"
    "Небольшое напутствие: не гонитесь за скоростью — 10–15 спокойных минут "
    "в день дают больше, чем один долгий вечер через силу. Хвалите за "
    "старание, а не только за правильный ответ, и пусть ошибки будут просто "
    "частью игры, а не поводом расстроиться.\n\n"
    "Рыжик уже заждался — удачи вам обоим!"
)

SUPPORT_TEXT = (
    f"Если есть вопрос — напишите сюда: @{SUPPORT_USERNAME}"
    if SUPPORT_USERNAME else
    "Контакт поддержки ещё не настроен (SUPPORT_USERNAME пуст в .env) — "
    "сообщите об этом тому, кто настраивал бота."
)

def _demo_started_ms(user_id):
    iso = storage.demo_started_at(user_id)
    if not iso:
        return None
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def _demo_sections_hours_left(user_id) -> float:
    """Сколько ещё в демо открыты «Алфавит» и «Числа» (часов, 0 — истекло)."""
    iso = storage.demo_started_at(user_id)
    if not iso:
        return 0.0
    elapsed_h = (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 3600
    return max(0.0, storage.DEMO_SECTIONS_HOURS - elapsed_h)


def _format_left(hours: float) -> str:
    """«около 5 ч» / «45 мин» — вместо округления до «0 ч» в последний час."""
    if hours >= 1:
        return f"около {round(hours)} ч"
    return f"{max(1, round(hours * 60))} мин"


async def show_entry_point(user_id: int):
    """Общая точка входа после /start и после успешной оплаты: решает, что
    показать — согласие, демо-доступ, оплату или сразу кнопку запуска
    приложения. Принимает ID пользователя (в личном чате он равен ID чата) и
    шлёт сообщение напрямую, не завися от того, жива ли старая кнопка/сообщение,
    с которого всё началось."""
    if not storage.has_consent(user_id, consent.POLICY_VERSION):
        await bot.send_message(
            user_id,
            consent.CONSENT_TEXT,
            parse_mode="HTML",
            reply_markup=consent_kb(),
        )
        return

    if not MINIAPP_URL:
        await bot.send_message(
            user_id, "Ссылка на приложение ещё не настроена (MINIAPP_URL пуст в .env)."
        )
        return

    if storage.has_paid(user_id):
        kb = open_app_kb(user_id, "full")
        text = "С возвращением! Открывай Академию и продолжай заниматься 🦊"
    else:
        # Демо: уровень 1 «Первые шаги» — бессрочно, «Алфавит» и «Числа» — 24 часа
        # с первой выдачи (её момент уходит в подписанную ссылку полем "s").
        first_time = not storage.demo_started_at(user_id)
        storage.start_demo(user_id)
        kb = demo_active_kb(user_id, _demo_started_ms(user_id))
        hours_left = _demo_sections_hours_left(user_id)
        if first_time:
            free = (
                f"Бесплатно: первый уровень «Первые шаги» — без ограничения по времени, "
                f"а «Алфавит» и «Числа» — на {storage.DEMO_SECTIONS_HOURS} часа."
            )
        elif hours_left > 0:
            free = (
                f"Бесплатно: первый уровень «Первые шаги» — без ограничения по времени, "
                f"«Алфавит» и «Числа» открыты ещё {_format_left(hours_left)}."
            )
        else:
            free = (
                "Первый уровень «Первые шаги» по-прежнему бесплатный. "
                f"Бесплатные {storage.DEMO_SECTIONS_HOURS} часа «Алфавита» и «Чисел» закончились."
            )
        text = (
            f"Привет, дружок! Я Рыжик 🦊\n\n{free}\n\n"
            f"Все 25 уровней, алфавит, числа до 100 и повторение — разовая оплата "
            f"{PRICE_RUB} ₽, доступ навсегда."
        )

    if kb is None:
        # не удалось подписать ссылку (нет ключа) — лучше честно сказать, чем
        # показать кнопку, которая откроет заблокированную игру
        await bot.send_message(
            user_id,
            "Не получилось подготовить ссылку на Академию 😔 Мы уже знаем о сбое — "
            "попробуйте через несколько минут или напишите в «🆘 Помощь».",
        )
        return
    await bot.send_message(user_id, text, reply_markup=kb)


@dp.message(CommandStart())
async def cmd_start(message: Message):
    # Прикрепляем неисчезающую кнопку "Помощь" отдельным служебным сообщением
    # только при самом первом /start — дальше reply-клавиатура и так остаётся
    # закреплённой у пользователя, дублировать её на каждом сообщении не нужно.
    await message.answer("Рыжик на связи 🦊", reply_markup=PERSISTENT_KB)
    storage.set_kb_version(message.chat.id, KB_VERSION)
    await show_entry_point(message.chat.id)


@dp.message(F.text == START_BUTTON_TEXT)
async def on_start_button(message: Message):
    # То же самое, что /start, но без повторного "Рыжик на связи" — сама
    # клавиатура уже закреплена, дублировать её незачем.
    await show_entry_point(message.chat.id)


@dp.message(F.text == HELP_BUTTON_TEXT)
@dp.message(Command("help"))
async def on_help(message: Message):
    await message.answer(SUPPORT_TEXT)


@dp.message(F.text == FAQ_BUTTON_TEXT)
@dp.message(Command("faq"))
async def on_faq(message: Message):
    await message.answer(faq.INTRO_TEXT, reply_markup=faq_menu_kb())


@dp.callback_query(F.data.startswith("faq:"))
async def on_faq_choice(callback: CallbackQuery):
    key = callback.data.split(":", 1)[1]
    await callback.answer()
    if key == "menu":
        await callback.message.edit_text(faq.INTRO_TEXT, reply_markup=faq_menu_kb())
        return
    text = faq.answer_text(key)
    if text is None:
        return
    await callback.message.edit_text(text, reply_markup=faq_back_kb())


# --- политика конфиденциальности и удаление данных ---------------------------
# Как в «Сказочном конструкторе» (skazka-bot/app/handlers/terms.py).

@dp.message(Command("privacy"))
async def cmd_privacy(message: Message):
    await message.answer(
        docs.pages("privacy")[0], parse_mode="HTML", reply_markup=doc_kb("privacy", 0)
    )


@dp.message(Command("offer"))
async def cmd_offer(message: Message):
    await message.answer(
        docs.pages("offer")[0], parse_mode="HTML", reply_markup=doc_kb("offer", 0)
    )


@dp.callback_query(F.data == "doc:noop")
async def cb_doc_noop(callback: CallbackQuery):
    await callback.answer()


@dp.callback_query(F.data == "doc:close")
async def cb_doc_close(callback: CallbackQuery):
    await callback.answer()
    try:
        await callback.message.delete()
    except Exception:
        pass


def _is_doc_message(message: Message) -> bool:
    # Сообщение уже само документ (на нём есть «Закрыть») — листаем его;
    # иначе документ открыли с экрана согласия — присылаем отдельным
    # сообщением, чтобы не потерять кнопку «Принимаю условия».
    markup = message.reply_markup
    if not markup:
        return False
    return any(b.callback_data == "doc:close" for row in markup.inline_keyboard for b in row)


@dp.callback_query(F.data.regexp(r"^doc:(privacy|offer):\d+$"))
async def cb_doc_page(callback: CallbackQuery):
    _, kind, page_raw = callback.data.split(":")
    pages = docs.pages(kind)
    page = max(0, min(int(page_raw), len(pages) - 1))
    await callback.answer()
    kb = doc_kb(kind, page)
    try:
        if _is_doc_message(callback.message):
            await callback.message.edit_text(pages[page], parse_mode="HTML", reply_markup=kb)
        else:
            await callback.message.answer(pages[page], parse_mode="HTML", reply_markup=kb)
    except Exception:
        logging.exception("Не удалось показать страницу документа %s/%s", kind, page)


DELETE_PROMPT = (
    "Удалить ваши данные?\n\n"
    "Будет удалено: тексты ваших отзывов и ваше согласие на обработку данных "
    "(при следующем «🚀 Старт» бот снова его запросит).\n"
    "Останется: записи об оплате и дата выдачи демо-урока — они нужны для "
    "учёта по закону.\n\n"
    "Имя ребёнка и результаты занятий лежат только в самой игре на вашем "
    "устройстве — их можно сбросить в настройках игры (⚙️ → «Сбросить прогресс»).\n\n"
    "Это нельзя отменить."
)


@dp.message(Command("deletedata"))
async def cmd_delete_data(message: Message):
    await message.answer(DELETE_PROMPT, reply_markup=delete_data_kb())


@dp.callback_query(F.data == "deletedata:no")
async def cb_delete_cancel(callback: CallbackQuery):
    await callback.answer()
    try:
        await callback.message.edit_text("Хорошо, ничего не удалено 🙂", reply_markup=None)
    except Exception:
        pass


@dp.callback_query(F.data == "deletedata:yes")
async def cb_delete_confirm(callback: CallbackQuery):
    user_id = callback.from_user.id
    removed = storage.delete_personal_data(user_id)
    logging.info("Пользователь %s удалил свои данные: отзывов %d", user_id, removed)
    await callback.answer("Готово")
    text = (
        f"Готово: удалено отзывов — {removed}, согласие отозвано. "
        "Записи об оплате и сведения о демо-доступе сохранены. "
        "Чтобы пользоваться Академией дальше, нажмите «🚀 Старт» и примите условия снова."
    )
    try:
        await callback.message.edit_text(text, reply_markup=None)
    except Exception:
        await callback.message.answer(text)


@dp.callback_query(F.data == consent.CALLBACK_YES)
async def on_consent_yes(callback: CallbackQuery):
    user_id = callback.from_user.id
    storage.record_consent(user_id, consent.POLICY_VERSION)
    await callback.answer("Спасибо!")
    try:
        await callback.message.edit_text(
            consent.CONSENT_TEXT + consent.CONSENT_ACCEPTED_SUFFIX,
            parse_mode="HTML",
            reply_markup=None,
        )
    except Exception:
        pass  # сообщение могло устареть (или быть недоступно) — не страшно
    await show_entry_point(user_id)


@dp.callback_query(F.data == "demo")
async def on_demo(callback: CallbackQuery):
    user_id = callback.from_user.id
    if not storage.has_consent(user_id, consent.POLICY_VERSION):
        # кнопка осталась от старого сообщения, а согласия (или его актуальной
        # версии) нет — сначала согласие
        await callback.answer()
        await show_entry_point(user_id)
        return
    # кнопка «Бесплатный демо-урок» из старых сообщений: демо теперь выдаётся
    # сразу, просто показываем актуальную точку входа
    await callback.answer()
    await show_entry_point(user_id)


def _invoice_payload(user_id: int) -> str:
    return f"ryzhik_access:{user_id}"


def _receipt_provider_data():
    """Данные для фискального чека ЮKassa (54-ФЗ). Включаются, только если задан
    YOOKASSA_TAX_SYSTEM (код системы налогообложения: 1 ОСН, 2 УСН доход,
    3 УСН доход–расход, 6 патент). Без него инвойс уходит как раньше — это нужно,
    если в кабинете ЮKassa чеки не подключены."""
    if not YOOKASSA_TAX_SYSTEM:
        return None
    return json.dumps({
        "receipt": {
            "tax_system_code": int(YOOKASSA_TAX_SYSTEM),
            "items": [{
                "description": "Доступ к Академии Рыжика",
                "quantity": "1.00",
                "amount": {"value": f"{PRICE_RUB}.00", "currency": "RUB"},
                "vat_code": 1,                      # без НДС (ИП на упрощёнке)
                "payment_mode": "full_payment",
                "payment_subject": "service",
            }],
        }
    }, ensure_ascii=False)


@dp.callback_query(F.data == "pay")
async def on_pay(callback: CallbackQuery):
    user_id = callback.from_user.id
    await callback.answer()
    if not storage.has_consent(user_id, consent.POLICY_VERSION):
        await show_entry_point(user_id)
        return
    if storage.has_paid(user_id):
        # уже оплачено — второй счёт выставлять нельзя
        await show_entry_point(user_id)
        return
    if PAYMENT_PROVIDER == "platega":
        # ссылка на страницу оплаты картой/СБП + фоновая проверка (billing.py)
        error = await billing.start_checkout(bot, user_id, callback.from_user.username)
        if error:
            await bot.send_message(user_id, error)
        return
    if not YOOKASSA_PROVIDER_TOKEN:
        await bot.send_message(
            user_id,
            "Оплата пока не подключена 😔 Напишите в «🆘 Помощь» — мы откроем доступ вручную.",
        )
        logging.error("Нажата оплата, но YOOKASSA_PROVIDER_TOKEN пуст (user=%s)", user_id)
        return

    provider_data = _receipt_provider_data()
    await bot.send_invoice(
        chat_id=user_id,
        title="Академия Рыжика",
        description="Доступ к тренажёру подготовки к школе — разовая оплата, доступ навсегда.",
        payload=_invoice_payload(user_id),
        provider_token=YOOKASSA_PROVIDER_TOKEN,
        currency="RUB",
        prices=[LabeledPrice(label="Доступ к Академии Рыжика", amount=PRICE_RUB * 100)],
        need_email=bool(provider_data),
        send_email_to_provider=bool(provider_data),
        provider_data=provider_data,
    )


@dp.pre_checkout_query()
async def on_pre_checkout(pre_checkout: PreCheckoutQuery):
    # Телеграм требует ответ в течение 10 секунд. Проверяем, что это именно наш
    # счёт этому пользователю на нашу сумму и что он ещё не оплачен (иначе
    # человек мог бы заплатить дважды по двум висящим счетам в чате).
    uid = pre_checkout.from_user.id
    problem = None
    if pre_checkout.invoice_payload != _invoice_payload(uid):
        problem = "Этот счёт выставлен для другого пользователя. Нажмите «Старт» и оплатите заново."
    elif pre_checkout.currency != "RUB" or pre_checkout.total_amount != PRICE_RUB * 100:
        problem = "Сумма счёта устарела. Нажмите «Старт» и оплатите заново."
    elif storage.has_paid(uid):
        problem = "Доступ уже оплачен — повторная оплата не нужна. Нажмите «Старт»."
    if problem:
        logging.warning("pre_checkout отклонён (user=%s): %s", uid, problem)
        await pre_checkout.answer(ok=False, error_message=problem)
        return
    await pre_checkout.answer(ok=True)


@dp.message(F.successful_payment)
async def on_successful_payment(message: Message):
    payment = message.successful_payment
    user_id = message.chat.id
    # Сначала запись об оплате: что бы ни случилось дальше (сеть, картинка), деньги
    # уже учтены и доступ открыт.
    storage.record_payment(
        user_id,
        charge_id=payment.telegram_payment_charge_id,
        amount_kopecks=payment.total_amount,
    )
    logging.info("ОПЛАТА: user=%s charge=%s сумма=%s коп.", user_id,
                 payment.telegram_payment_charge_id, payment.total_amount)
    await deliver_access(user_id, payment.total_amount / 100)


async def deliver_access(user_id: int, amount_rub):
    """После любой успешной оплаты (Telegram/ЮKassa или Platega): приветствие с
    Рыжиком, кнопка игры и уведомление владельцу. Запись об оплате к этому
    моменту уже сделана — что бы ни случилось с сообщениями, доступ открыт."""
    try:
        await bot.send_photo(user_id, RYZHIK_WAVE_PHOTO, caption=WELCOME_AFTER_PAYMENT_TEXT)
    except Exception:
        logging.exception("Не удалось отправить приветствие с картинкой после оплаты")
        await bot.send_message(user_id, WELCOME_AFTER_PAYMENT_TEXT)
    await show_entry_point(user_id)
    # Уведомление владельцу — чтобы знать о каждой оплате сразу.
    for admin_id in ADMIN_NOTIFY_IDS:
        try:
            await bot.send_message(admin_id, f"💰 Новая оплата: {amount_rub:.0f} ₽ от пользователя {user_id}")
        except Exception:
            logging.warning("Не удалось уведомить администратора %s об оплате", admin_id)


@dp.callback_query(F.data.startswith("paycheck:"))
async def on_pay_check(callback: CallbackQuery):
    """Кнопка «Я оплатил(а) — проверить» под ссылкой Platega."""
    order_id = callback.data.split(":", 1)[1]
    result = await billing.check_payment(bot, order_id, deliver_access)
    R = billing.CheckResult
    if result in (R.CREDITED, R.ALREADY):
        await callback.answer("Оплата получена ✅")
        if result is R.ALREADY:
            await show_entry_point(callback.from_user.id)
    elif result is R.WAITING:
        await callback.answer("Оплата пока не поступила — подождите минуту и нажмите ещё раз", show_alert=True)
    elif result is R.CANCELED:
        await callback.answer("Платёж отменён или ссылка истекла — нажмите «Старт» и оплатите заново", show_alert=True)
    elif result is R.MISMATCH:
        await callback.answer("С платежом что-то не так — мы уже проверяем. Напишите в «🆘 Помощь»", show_alert=True)
    else:
        await callback.answer("Не удалось проверить оплату. Попробуйте через минуту или напишите в «🆘 Помощь»", show_alert=True)


@dp.error()
async def on_error(event: ErrorEvent):
    """Единая страховка: любая необработанная ошибка в обработчике попадает в
    журнал, а человек получает понятное сообщение вместо тишины."""
    if isinstance(event.exception, TelegramNetworkError):
        # нет связи с Telegram — отвечать «что-то пошло не так» тоже нечем (и это
        # только добавило бы ещё одно ожидание); в журнал — коротко, без трассировки
        logging.warning("Нет связи с Telegram при обработке обновления: %s", event.exception)
        return True
    logging.error("Необработанная ошибка в обработчике", exc_info=event.exception)
    update = event.update
    user_id = None
    if update.message:
        user_id = update.message.chat.id
    elif update.callback_query:
        user_id = update.callback_query.from_user.id
    if user_id:
        try:
            await bot.send_message(
                user_id,
                "Что-то пошло не так 😔 Попробуйте ещё раз или нажмите «🆘 Помощь».",
            )
        except Exception:
            pass  # если и это не отправилось (нет сети) — уже записано в журнал
    return True


async def _set_commands():
    # Меню команд (кнопка «Меню» рядом с полем ввода), как в «Сказочном конструкторе».
    # Выполняется в фоне: если Telegram с сервера отвечает с задержкой, бот не
    # должен из-за этого не отвечать пользователям (так уже было при первом запуске).
    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Начать"),
            BotCommand(command="faq", description="Частые вопросы и инструкция"),
            BotCommand(command="help", description="Помощь и поддержка"),
            BotCommand(command="privacy", description="Политика конфиденциальности"),
            BotCommand(command="offer", description="Публичная оферта"),
            BotCommand(command="deletedata", description="Удалить мои данные"),
        ])
    except Exception:
        logging.warning("Не удалось задать меню команд (повторится при следующем запуске)")


async def _keep_warm():
    """Долгий опрос getUpdates постоянно занимает одно соединение, а для ответа
    нужно второе; если оно простаивало, его закрывают и приходится открывать новое
    (а это как раз то место, где с сервера бывают зависания). Лёгкий запрос раз в
    20 секунд держит второе соединение открытым и «тёплым»."""
    while True:
        await asyncio.sleep(20)
        try:
            await bot.get_me()
        except Exception:
            pass  # временные сбои связи здесь не важны — следующий пинг через 20 с


async def main():
    commands_task = asyncio.create_task(_set_commands())  # noqa: F841 — держим ссылку
    warm_task = asyncio.create_task(_keep_warm())  # noqa: F841
    # фоновая проверка платежей Platega (ничего не делает, пока ключей нет)
    payments_task = asyncio.create_task(billing.poll_loop(bot, deliver_access))  # noqa: F841
    logging.info("Оплата: %s", "Platega" if PAYMENT_PROVIDER == "platega" else "Telegram/ЮKassa")
    import access_token
    logging.info("Ключ подписи доступа: %s", "OK" if access_token.make_token(0, "full") else "НЕ РАБОТАЕТ (см. ошибку выше)")
    logging.info("Адрес игры: %s", MINIAPP_URL or "НЕ ЗАДАН")
    # Если при старте Telegram не ответил (первый запрос get_me подвис), не
    # падаем на весь процесс — пробуем ещё раз через пару секунд. Раньше
    # исключение убивало бота, и systemd поднимал его только через ~минуту.
    while True:
        try:
            await dp.start_polling(bot)
            break
        except TelegramNetworkError:
            logging.warning("Нет связи с Telegram при запуске, повторяю через 3 с")
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
