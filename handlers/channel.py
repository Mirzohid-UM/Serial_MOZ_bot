"""Serial kanalidagi yangi va tahrirlangan postlar qism sifatida saqlanadi."""

from __future__ import annotations

import logging

from aiogram import Router, types

from config import CHANNEL_IDS
from db.series import upsert_episode
from service.episodes import parse_episode_post

router = Router()
logger = logging.getLogger(__name__)


async def save_channel_post(message: types.Message, *, edited: bool) -> int | None:
    """Postni qism qilib saqlaydi; saqlanmasa None."""
    if message.chat.id not in CHANNEL_IDS:
        logger.debug("Ignoring post from channel_id=%s", message.chat.id)
        return None
    if not (message.video or message.document):
        return None

    info = parse_episode_post(message.caption)
    if info is None:
        if edited:
            logger.info("Edited post has no series title, kept as is (channel=%s msg=%s)",
                        message.chat.id, message.message_id)
        return None

    episode_id = await upsert_episode(
        info, channel_id=message.chat.id, message_id=message.message_id
    )
    logger.info(
        "%s episode id=%s: %r s=%s e=%s (channel=%s msg=%s)",
        "Updated" if edited else "Added", episode_id, info.name, info.season,
        info.episode, message.chat.id, message.message_id,
    )
    return episode_id


@router.channel_post()
async def channel_post_handler(message: types.Message):
    await save_channel_post(message, edited=False)


@router.edited_channel_post()
async def edited_channel_post_handler(message: types.Message):
    await save_channel_post(message, edited=True)
