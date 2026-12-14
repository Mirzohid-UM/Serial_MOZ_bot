"""Idempotent migratsiyalar: bot har ishga tushganda init_db() chaqiriladi.

Jadvallar:
    series          - serial (name, name_norm noyob)
    series_aliases  - muqobil nomlar ("Squid Game" / "Игра в кальмара")
    seasons         - fasllar (series_id, number noyob)
    episodes        - qismlar: har bir kanal posti bitta qism
                      (channel_id, message_id noyob)
    users           - foydalanuvchilar (bot bepul: obuna yo'q, faqat ban)
    audit_log       - admin amallari
"""

from __future__ import annotations

import logging

from db.core import get_pool

logger = logging.getLogger(__name__)

# Bir vaqtda ikki nusxa (redeploy) migratsiya qilmasligi uchun
_MIGRATION_LOCK_KEY = 517_300_411

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS series (
        id BIGSERIAL PRIMARY KEY,
        name TEXT NOT NULL,
        name_norm TEXT NOT NULL UNIQUE,
        created_at BIGINT NOT NULL,
        updated_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS series_aliases (
        id BIGSERIAL PRIMARY KEY,
        series_id BIGINT NOT NULL REFERENCES series(id) ON DELETE CASCADE,
        alias TEXT NOT NULL,
        alias_norm TEXT NOT NULL,
        UNIQUE (series_id, alias_norm)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS seasons (
        id BIGSERIAL PRIMARY KEY,
        series_id BIGINT NOT NULL REFERENCES series(id) ON DELETE CASCADE,
        number INTEGER NOT NULL CHECK (number >= 0),
        UNIQUE (series_id, number)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS episodes (
        id BIGSERIAL PRIMARY KEY,
        series_id BIGINT NOT NULL REFERENCES series(id) ON DELETE CASCADE,
        season_id BIGINT NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
        episode INTEGER CHECK (episode IS NULL OR episode >= 0),
        title_raw TEXT NOT NULL,
        channel_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL,
        source TEXT NOT NULL DEFAULT 'channel'
            CHECK (source IN ('channel', 'kino_import')),
        created_at BIGINT NOT NULL,
        updated_at BIGINT NOT NULL,
        UNIQUE (channel_id, message_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_episodes_season_order
    ON episodes (season_id, episode, message_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_episodes_series
    ON episodes (series_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_series_aliases_norm
    ON series_aliases (alias_norm)
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id BIGINT PRIMARY KEY,
        username TEXT,
        full_name TEXT,
        joined_at BIGINT NOT NULL,
        last_seen BIGINT NOT NULL,
        is_banned BOOLEAN NOT NULL DEFAULT FALSE,
        is_bot_blocked BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_users_joined ON users (joined_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_log (
        id BIGSERIAL PRIMARY KEY,
        actor_id BIGINT NOT NULL,
        action TEXT NOT NULL,
        target_id BIGINT,
        meta JSONB,
        created_at BIGINT NOT NULL
    )
    """,
]


async def _trigram_indexes(conn) -> None:
    """pg_trgm: imlo xatoli qidiruv uchun. Bo'lmasa bot baribir ishlaydi."""
    try:
        async with conn.transaction():
            await conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_series_name_trgm "
                "ON series USING GIN (name_norm gin_trgm_ops)"
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_series_aliases_trgm "
                "ON series_aliases USING GIN (alias_norm gin_trgm_ops)"
            )
    except Exception as e:  # huquq yetmasa
        logger.warning("pg_trgm indexes skipped: %s", e)


async def init_db() -> None:
    pool = get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK_KEY)
            for sql in _SCHEMA:
                await conn.execute(sql)
            await _trigram_indexes(conn)
    logger.info("Database migrations completed")
