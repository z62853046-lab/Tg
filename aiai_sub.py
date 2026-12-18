import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, types
from aiogram.filters import CommandStart, Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, LabeledPrice, PreCheckoutQuery
from openai import AsyncOpenAI

# --- Настройки ---
TELEGRAM_TOKEN = "8823667341:AAGuF9if-wxeXMFNEUqy8XvUvV96Awx8Ksk"
POLZA_TOKEN = "pza_euGCRs4sFmz0EuofnBC3yc2aHYpNjx-O"

# Цена подписки в Telegram Stars (1 звезда = 1 рубль для пользователя)
SUB_PRICE_STARS = 100
SUB_DURATION_DAYS = 30

# Простое хранилище подписок в файле (для продакшена замени на БД)
SUBS_FILE = "subscriptions.json"

# --- Хранилище подписок ---
def load_subs():
    if os.path.exists(SUBS_FILE):
        with open(SUBS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_subs(subs):
    with open(SUBS_FILE, "w", encoding="utf-8") as f:
        json.dump(subs, f, ensure_ascii=False, indent=2)

def is_active(subs, user_id: int) -> bool:
    rec = subs.get(str(user_id))
    if not rec:
        return False
    return datetime.now(timezone.utc) < datetime.fromisoformat(rec["expires_at"])

def grant(subs, user_id: int, days: int = SUB_DURATION_DAYS):
    expires = datetime.now(timezone.utc) + timedelta(days=days)
    subs[str(user_id)] = {"expires_at": expires.isoformat(), "granted_at": datetime.now(timezone.utc).isoformat()}
    save_subs(subs)

# --- Клиенты ---
bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()

ai_client = AsyncOpenAI(
    base_url="https://polza.ai",
    api_key=POLZA_TOKEN,
)

# --- Клавиатура с кнопкой оплаты ---
def sub_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Купить подписку — {SUB_PRICE_STARS} ⭐", callback_data="buy_sub")],
            [InlineKeyboardButton(text="Проверить статус", callback_data="check_sub")],
        ]
    )

# --- Старт ---
@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    subs = load_subs()
    if is_active(subs, message.from_user.id):
        await message.answer("Подписка активна. Спрашивай что угодно — отвечу через ИИ.")
    else:
        await message.answer(
            f"Привет! Без подписки ИИ недоступен.\n"
            f"Подписка: {SUB_PRICE_STARS} ⭐ на {SUB_DURATION_DAYS} дней.\n"
            f"Нажми кнопку ниже.",
            reply_markup=sub_keyboard(),
        )

# --- Обработка обычного сообщения (только для подписчиков) ---
@dp.message()
async def handle_message(message: types.Message):
    if not message.text:
        return

    subs = load_subs()
    if not is_active(subs, message.from_user.id):
        await message.answer("Для доступа к ИИ нужна подписка. Используй /start, чтобы купить.", reply_markup=sub_keyboard())
        return

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    try:
        response = await ai_client.chat.completions.create(
            model="openai/gpt-4o-mini",
            messages=[{"role": "user", "content": message.text}],
        )
        await message.answer(response.choices[0].message.content)
    except Exception as e:
        await message.answer(f"Произошла ошибка при обращении к ИИ: {e}")

# --- Кнопки ---
@dp.callback_query(lambda c: c.data == "buy_sub")
async def buy_sub(callback: types.CallbackQuery):
    # Отправляем счёт на оплату в Stars
    await bot.send_invoice(
        chat_id=callback.message.chat.id,
        title="Подписка на ИИ-бота",
        description=f"Доступ к ИИ на {SUB_DURATION_DAYS} дней",
        payload=f"sub:{callback.from_user.id}",
        provider_token="",  # Stars — без провайдера
        currency="XTR",
        prices=[LabeledPrice(label="Подписка", amount=SUB_PRICE_STARS)],
        start_parameter="buy_sub",
    )
    await callback.answer()

@dp.callback_query(lambda c: c.data == "check_sub")
async def check_sub(callback: types.CallbackQuery):
    subs = load_subs()
    if is_active(subs, callback.from_user.id):
        rec = subs[str(callback.from_user.id)]
        exp = datetime.fromisoformat(rec["expires_at"]).strftime("%d.%m.%Y")
        await callback.answer(f"Активна до {exp}", show_alert=True)
    else:
        await callback.answer("Подписки нет. Купи через /start.", show_alert=True)

# --- Проверка перед оплатой (обязательно для Stars) ---
@dp.pre_checkout_query()
async def pre_checkout(pre_checkout: PreCheckoutQuery):
    await pre_checkout.answer(ok=True)

# --- Успешная оплата ---
@dp.message(lambda m: m.successful_payment)
async def on_payment(message: types.Message):
    payload = message.successful_payment.invoice_payload
    if payload.startswith("sub:"):
        user_id = int(payload.split("sub:")[1])
        subs = load_subs()
        grant(subs, user_id, SUB_DURATION_DAYS)
        await message.answer("Спасибо! Подписка активирована. Пиши вопрос — отвечу через ИИ.")

# --- Админ-команда: выдать подписку вручную (например, за тест) ---
ADMIN_IDS = []  # впиши свой Telegram user_id

@dp.message(Command("grant"))
async def cmd_grant(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: /grant <user_id> [дней]")
        return
    target = int(args[1])
    days = int(args[2]) if len(args) > 2 else SUB_DURATION_DAYS
    subs = load_subs()
    grant(subs, target, days)
    await message.answer(f"Выдана подписка пользователю {target} на {days} дней.")

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
