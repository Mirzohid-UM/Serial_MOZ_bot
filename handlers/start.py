"""/start va /help: bot bepul, ro'yxatdan o'tkazadi va qanday qidirishni aytadi."""

from __future__ import annotations

from aiogram import F, Router, types
from aiogram.filters import Command, CommandStart

from db.users import is_banned, upsert_user

router = Router()

WELCOME = (
    "👋 Assalomu alaykum! Serial MOZ botiga xush kelibsiz.\n\n"
    "🔎 Serial nomini yozing, masalan: <b>Squid Game</b> yoki <b>Uyin</b>.\n"
    "Keyin faslni va qismni tanlaysiz, bot qismni shu yerga yuboradi.\n\n"
    "Bot bepul ✅"
)

BANNED_TEXT = "⛔ Siz bloklangansiz. Savol bo'lsa adminga yozing."


@router.message(CommandStart(), F.chat.type == "private")
async def start_cmd(message: types.Message):
    u = message.from_user
    await upsert_user(u.id, u.username, u.full_name)
    if await is_banned(u.id):
        await message.answer(BANNED_TEXT)
        return
    await message.answer(WELCOME, parse_mode="HTML")


@router.message(Command("help"), F.chat.type == "private")
async def help_cmd(message: types.Message):
    await message.answer(WELCOME, parse_mode="HTML")
