"""Admin buyruqlari (Kino MOZ dagi kabi, obunasiz):

    /admin                 - statistika
    /post (reply qilib)    - hammaga yuborish, avval "Yuborilsinmi?" tasdig'i
    /ban ID, /unban ID
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time

from aiogram import Bot, F, Router, types
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS
from db.series import content_counts
from db.users import list_broadcast_user_ids, set_banned, set_bot_blocked, user_counts

router = Router()
log = logging.getLogger(__name__)

CONFIRM_TTL_SEC = 10 * 60
SEND_DELAY = 0.05             # ~20 xabar/soniya, Telegram limiti (30/s) ostida

_PENDING: dict[str, dict] = {}


def _is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


# ------------------------------------------------------------------
# Statistika
# ------------------------------------------------------------------
@router.message(Command("admin"))
async def admin_stats(message: types.Message):
    if not _is_admin(message.from_user.id):
        return
    u = await user_counts()
    c = await content_counts()
    await message.answer(
        "🛠 Admin panel\n\n"
        f"👥 Foydalanuvchilar: {u['total']}\n"
        f"🆕 Bugun qo'shilgan: {u['new_today']}\n"
        f"🟢 Bugun faol: {u['active_today']}\n"
        f"🚫 Botni bloklagan: {u['blocked']}\n"
        f"⛔ Ban qilingan: {u['banned']}\n\n"
        f"📺 Seriallar: {c['series']}\n"
        f"🗂 Fasllar: {c['seasons']}\n"
        f"🎞 Qismlar: {c['episodes']}"
    )


# ------------------------------------------------------------------
# Ban
# ------------------------------------------------------------------
async def _ban(message: types.Message, command: CommandObject, banned: bool):
    if not _is_admin(message.from_user.id):
        return
    name = "ban" if banned else "unban"
    try:
        user_id = int((command.args or "").strip())
    except ValueError:
        await message.answer(f"❌ Format noto'g'ri.\nIshlatish: /{name} <user_id>")
        return
    if banned and user_id in ADMIN_IDS:
        await message.answer("❌ Adminni ban qilib bo'lmaydi.")
        return
    await set_banned(user_id, banned, admin_id=message.from_user.id)
    await message.answer(
        f"⛔ {user_id} ban qilindi." if banned else f"✅ {user_id} bandan chiqarildi."
    )


@router.message(Command("ban"))
async def ban_cmd(message: types.Message, command: CommandObject):
    await _ban(message, command, True)


@router.message(Command("unban"))
async def unban_cmd(message: types.Message, command: CommandObject):
    await _ban(message, command, False)


# ------------------------------------------------------------------
# Broadcast (tasdiq bilan)
# ------------------------------------------------------------------
def _drop_expired() -> None:
    now = time.monotonic()
    for token, item in list(_PENDING.items()):
        if now - item["created"] > CONFIRM_TTL_SEC:
            _PENDING.pop(token, None)


@router.message(Command("post"))
async def post_cmd(message: types.Message):
    if not _is_admin(message.from_user.id):
        return
    src = message.reply_to_message
    if src is None:
        await message.answer("📨 Yubormoqchi bo'lgan postga reply qilib /post yozing.")
        return
    user_ids = await list_broadcast_user_ids()
    if not user_ids:
        await message.answer("⚠️ Foydalanuvchilar topilmadi.")
        return

    _drop_expired()
    token = secrets.token_hex(6)
    _PENDING[token] = {
        "admin_id": message.from_user.id,
        "from_chat_id": src.chat.id,
        "message_id": src.message_id,
        "created": time.monotonic(),
    }
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Ha, yuborish", callback_data=f"bcc:yes:{token}")
    kb.button(text="❌ Bekor qilish", callback_data=f"bcc:no:{token}")
    kb.adjust(2)
    await message.answer(
        f"📣 Yuborilsinmi?\n\nReply qilingan post hamma foydalanuvchilarga "
        f"(~{len(user_ids)} ta) yuboriladi.",
        reply_markup=kb.as_markup(),
    )


@router.callback_query(F.data.startswith("bcc:"))
async def broadcast_confirm(call: types.CallbackQuery):
    if not _is_admin(call.from_user.id):
        await call.answer()
        return
    parts = (call.data or "").split(":")
    if len(parts) != 3:
        await call.answer()
        return
    _, action, token = parts
    _drop_expired()
    item = _PENDING.get(token)
    if not item or item["admin_id"] != call.from_user.id:
        await call.answer("Bu so'rov eskirgan.", show_alert=True)
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass
        return

    _PENDING.pop(token, None)     # ikki marta bosilsa ham bir marta yuboriladi
    if action != "yes":
        await call.answer("Bekor qilindi")
        await call.message.edit_text("❎ Broadcast bekor qilindi.")
        return

    await call.answer("Yuborish boshlandi")
    await call.message.edit_text("📣 Tasdiqlandi, yuborish boshlandi.")
    await run_broadcast(
        call.bot,
        status_chat_id=call.message.chat.id,
        from_chat_id=item["from_chat_id"],
        message_id=item["message_id"],
        user_ids=await list_broadcast_user_ids(),
    )


async def run_broadcast(bot: Bot, *, status_chat_id: int, from_chat_id: int,
                        message_id: int, user_ids: list[int]) -> tuple[int, int]:
    sent = failed = 0
    status = await bot.send_message(status_chat_id, f"📣 Yuborilyapti... 0/{len(user_ids)}")

    for i, uid in enumerate(user_ids, start=1):
        try:
            try:
                await bot.copy_message(chat_id=uid, from_chat_id=from_chat_id,
                                       message_id=message_id)
            except TelegramRetryAfter as e:
                log.warning("Broadcast flood wait %ss", e.retry_after)
                await asyncio.sleep(e.retry_after + 1)
                await bot.copy_message(chat_id=uid, from_chat_id=from_chat_id,
                                       message_id=message_id)
            sent += 1
        except TelegramForbiddenError:
            failed += 1
            await set_bot_blocked(uid)
        except TelegramBadRequest as e:
            failed += 1
            log.warning("Broadcast bad request uid=%s: %s", uid, e)
        except Exception:
            failed += 1
            log.exception("Broadcast error uid=%s", uid)

        await asyncio.sleep(SEND_DELAY)
        if i % 50 == 0:
            try:
                await status.edit_text(f"📣 Yuborilyapti... {i}/{len(user_ids)}")
            except TelegramBadRequest:
                pass

    await status.edit_text(
        "✅ Broadcast yakunlandi\n\n"
        f"📨 Yuborildi: {sent}\n❌ Yetmadi: {failed}\n👥 Jami: {len(user_ids)}"
    )
    return sent, failed
