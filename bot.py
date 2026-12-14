"""Serial MOZ bot: ishga tushirish nuqtasi.

    python bot.py
"""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, ErrorEvent

from config import ADMIN_IDS, BOT_TOKEN, CHANNEL_IDS
from db.core import close_pool, init_pool
from db.migrations import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("serial_bot")

USER_COMMANDS = [
    BotCommand(command="start", description="Botni ishga tushirish"),
    BotCommand(command="help", description="Yordam"),
]
ADMIN_COMMANDS = USER_COMMANDS + [
    BotCommand(command="admin", description="Statistika"),
    BotCommand(command="post", description="Hammaga post (reply qilib)"),
    BotCommand(command="ban", description="Ban qilish: /ban ID"),
    BotCommand(command="unban", description="Bandan chiqarish: /unban ID"),
]


def build_dispatcher() -> Dispatcher:
    from handlers import admin, channel, search, start

    dp = Dispatcher()
    dp.include_router(admin.router)
    dp.include_router(channel.router)
    dp.include_router(start.router)
    dp.include_router(search.router)   # oxirida: oddiy matn = qidiruv

    @dp.errors()
    async def on_error(event: ErrorEvent):
        logger.exception("Unhandled error: %s", event.exception)
        return True

    return dp


async def setup_commands(bot: Bot) -> None:
    await bot.set_my_commands(USER_COMMANDS, scope=BotCommandScopeDefault())
    for admin_id in ADMIN_IDS:
        try:
            await bot.set_my_commands(ADMIN_COMMANDS,
                                      scope=BotCommandScopeChat(chat_id=admin_id))
        except Exception:
            # Admin botga hali /start bosmagan bo'lishi mumkin
            logger.warning("set_my_commands for admin %s failed", admin_id)


async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN berilmagan (.env yoki Railway Variables).")
    if not CHANNEL_IDS:
        logger.warning("CHANNEL_IDS bo'sh: kanal postlari saqlanmaydi.")
    if not ADMIN_IDS:
        logger.warning("ADMIN_IDS bo'sh: admin buyruqlari ishlamaydi.")

    await init_pool(attempts=6, delay=2.0)   # ~30s gacha kutadi
    await init_db()

    bot = Bot(BOT_TOKEN, default=DefaultBotProperties())
    dp = build_dispatcher()
    try:
        await setup_commands(bot)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
