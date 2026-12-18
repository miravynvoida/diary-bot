from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from app.core.config import BOT_TOKEN, TELEGRAM_PROXY

# Используем безопасный fallback-токен для инициализации при отсутствии боевого ключа в dev-окружении
token = BOT_TOKEN if (BOT_TOKEN and ":" in BOT_TOKEN) else "123456789:AABBBCCCDDDEEEFFF_DEV_PLACEHOLDER"
_session = AiohttpSession(proxy=TELEGRAM_PROXY) if TELEGRAM_PROXY else None
bot = Bot(token=token, session=_session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
# Явный MemoryStorage: FSM-состояния (онбординг, мастер ДЗ, опрос) живут в памяти процесса
dp = Dispatcher(storage=MemoryStorage())
