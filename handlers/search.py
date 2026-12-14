"""Qidiruv: serial nomi -> fasl -> qism tugmalari -> post copy_message bilan.

Callback'lar (hammasi id/raqam, kesh kerak emas):
    sr:<series_id>                     - serial (fasllar yoki bitta fasl qismlari)
    ss:<series_id>:<season>:<page>     - fasl qismlari
    ep:<episode_id>                    - qismni yuborish
"""

from __future__ import annotations

import html
import logging

from aiogram import F, Router, types
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.utils.keyboard import InlineKeyboardBuilder

from db.series import (
    delete_episode_by_post, get_episode, get_series, list_episodes,
    list_seasons, search_series,
)
from db.users import is_banned, upsert_user
from handlers.start import BANNED_TEXT

router = Router()
logger = logging.getLogger(__name__)

MAX_RESULTS = 10
EP_PAGE = 25          # 5x5 tugma
EP_ROW = 5

NOT_FOUND = (
    "❌ Bunday serial topilmadi.\n\n"
    "Nomini boshqacha yozib ko'ring (lotin yoki kirill), masalan: Squid Game / Uyin."
)
SEND_FAILED = "⚠️ Qismni yuborib bo'lmadi. Birozdan keyin qayta urinib ko'ring."


def _btn(text: str, limit: int = 60) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


# ------------------------------------------------------------------
# Klaviaturalar
# ------------------------------------------------------------------
def results_keyboard(items: list[dict]) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for it in items[:MAX_RESULTS]:
        kb.button(text=_btn(f"📺 {it['name']} ({it['episodes']})"),
                  callback_data=f"sr:{it['id']}")
    kb.adjust(1)
    return kb.as_markup()


def seasons_keyboard(series_id: int, seasons: list[dict]) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for s in seasons:
        kb.button(text=f"{s['number']}-fasl ({s['episodes']} qism)",
                  callback_data=f"ss:{series_id}:{s['number']}:0")
    kb.adjust(2)
    return kb.as_markup()


def episode_label(ep: dict, position: int) -> str:
    """Qism raqami; raqamsiz bo'lsa tartib raqami yulduzcha bilan."""
    return str(ep["episode"]) if ep["episode"] is not None else f"{position}*"


def episodes_keyboard(series_id: int, season: int, page: int, episodes: list[dict],
                      total: int, *, back: bool) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    start = page * EP_PAGE
    for i, ep in enumerate(episodes, start=start + 1):
        kb.button(text=episode_label(ep, i), callback_data=f"ep:{ep['id']}")
    kb.adjust(EP_ROW)

    nav = InlineKeyboardBuilder()
    if page > 0:
        nav.button(text="⬅️", callback_data=f"ss:{series_id}:{season}:{page - 1}")
    if start + len(episodes) < total:
        nav.button(text="➡️", callback_data=f"ss:{series_id}:{season}:{page + 1}")
    if back:
        nav.button(text="🔙 Fasllar", callback_data=f"sr:{series_id}")
    if nav.buttons:
        nav.adjust(3)
        kb.attach(nav)
    return kb.as_markup()


# ------------------------------------------------------------------
# Ko'rinishlar
# ------------------------------------------------------------------
async def series_view(series_id: int) -> tuple[str, types.InlineKeyboardMarkup] | None:
    s = await get_series(series_id)
    seasons = await list_seasons(series_id)
    if not s or not seasons:
        return None
    if len(seasons) == 1:
        return await season_view(series_id, seasons[0]["number"], 0, series=s, back=False)
    text = (f"📺 <b>{html.escape(s['name'])}</b>\n"
            f"{len(seasons)} ta fasl, {s['episodes']} ta qism.\n\nFaslni tanlang:")
    return text, seasons_keyboard(series_id, seasons)


async def season_view(series_id: int, season: int, page: int, *, series: dict | None = None,
                      back: bool | None = None):
    s = series or await get_series(series_id)
    if not s:
        return None
    page = max(0, page)
    episodes, total = await list_episodes(series_id, season, offset=page * EP_PAGE,
                                          limit=EP_PAGE)
    if not episodes and page > 0:
        page = 0
        episodes, total = await list_episodes(series_id, season, limit=EP_PAGE)
    if not episodes:
        return None
    if back is None:
        back = len(await list_seasons(series_id)) > 1
    pages = (total - 1) // EP_PAGE + 1
    text = (f"📺 <b>{html.escape(s['name'])}</b> · {season}-fasl\n"
            f"{total} ta qism" + (f" ({page + 1}/{pages})" if pages > 1 else "") +
            ".\n\nQismni tanlang:")
    if any(e["episode"] is None for e in episodes):
        text += "\n<i>* raqami yo'q qism (kanaldagi tartib bo'yicha)</i>"
    return text, episodes_keyboard(series_id, season, page, episodes, total, back=back)


# ------------------------------------------------------------------
# Handlerlar
# ------------------------------------------------------------------
@router.message(F.chat.type == "private", F.text & ~F.text.startswith("/"))
async def search_handler(message: types.Message):
    u = message.from_user
    await upsert_user(u.id, u.username, u.full_name)
    if await is_banned(u.id):
        await message.answer(BANNED_TEXT)
        return

    query = (message.text or "").strip()
    if len(query) > 80 or "\n" in query:
        await message.answer("🔎 Serial nomini qisqa yozing (masalan: Squid Game)")
        return

    found = await search_series(query, limit=MAX_RESULTS)
    if not found:
        await message.answer(NOT_FOUND)
        return

    if len(found) == 1:
        view = await series_view(found[0]["id"])
        if view:
            await message.answer(view[0], reply_markup=view[1], parse_mode="HTML")
            return

    await message.answer(f"🔎 Topildi: {len(found)} ta serial. Tanlang:",
                         reply_markup=results_keyboard(found))


async def _edit(call: types.CallbackQuery, view) -> None:
    if view is None:
        await call.answer("Topilmadi", show_alert=True)
        return
    try:
        await call.message.edit_text(view[0], reply_markup=view[1], parse_mode="HTML")
    except TelegramBadRequest:
        pass
    await call.answer()


@router.callback_query(F.data.startswith(("sr:", "ss:", "ep:")))
async def series_callback(call: types.CallbackQuery):
    if await is_banned(call.from_user.id):
        await call.answer(BANNED_TEXT, show_alert=True)
        return

    parts = (call.data or "").split(":")
    try:
        if parts[0] == "sr" and len(parts) == 2:
            await _edit(call, await series_view(int(parts[1])))
            return
        if parts[0] == "ss" and len(parts) == 4:
            await _edit(call, await season_view(int(parts[1]), int(parts[2]), int(parts[3])))
            return
        if parts[0] == "ep" and len(parts) == 2:
            await send_episode(call, int(parts[1]))
            return
    except ValueError:
        pass
    await call.answer("Xatolik", show_alert=True)


async def send_episode(call: types.CallbackQuery, episode_id: int) -> None:
    ep = await get_episode(episode_id)
    if not ep:
        await call.answer("Bu qism endi yo'q", show_alert=True)
        return
    try:
        await call.bot.copy_message(
            chat_id=call.from_user.id,
            from_chat_id=int(ep["channel_id"]),
            message_id=int(ep["message_id"]),
            protect_content=True,
        )
    except TelegramBadRequest as e:
        if "not found" in str(e).lower():
            # Post kanaldan o'chirilgan: bazadan ham olib tashlaymiz
            await delete_episode_by_post(channel_id=ep["channel_id"],
                                         message_id=ep["message_id"])
            await call.answer("❌ Bu qism kanaldan o'chirilgan.", show_alert=True)
            return
        logger.exception("copy failed episode=%s", episode_id)
        await call.answer(SEND_FAILED, show_alert=True)
        return
    except TelegramAPIError:
        logger.exception("copy failed episode=%s", episode_id)
        await call.answer(SEND_FAILED, show_alert=True)
        return
    await call.answer()
