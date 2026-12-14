"""asyncpg pool: bitta umumiy pool, bot ishga tushganda ochiladi."""

from __future__ import annotations

import asyncio
import logging
import os
from urllib.parse import urlsplit

import asyncpg

logger = logging.getLogger(__name__)

_pool: asyncpg.Pool | None = None


def _dsn() -> str:
    dsn = os.getenv("DATABASE_URL", "").strip()
    if not dsn:
        raise RuntimeError("DATABASE_URL is not set")
    # Railway ba'zan postgres:// beradi
    if dsn.startswith("postgres://"):
        dsn = "postgresql://" + dsn[len("postgres://"):]
    return dsn


def db_host(dsn: str) -> str:
    """Logga faqat host (parol va foydalanuvchisiz)."""
    return urlsplit(dsn).hostname or "(unix socket)"


async def init_pool(
    dsn: str | None = None,
    min_size: int = 1,
    max_size: int = 10,
    *,
    attempts: int = 1,
    delay: float = 2.0,
):
    """Pool ochadi. attempts > 1 bo'lsa, ulanish xatosida qayta urinadi.

    Railway'da konteyner ishga tushgan zahoti ichki tarmoq
    (postgres.railway.internal) bir necha soniya topilmasligi mumkin.
    """
    global _pool
    if _pool is not None:
        return _pool

    dsn = dsn or _dsn()
    host = db_host(dsn)
    for attempt in range(1, max(1, attempts) + 1):
        try:
            _pool = await asyncpg.create_pool(
                dsn=dsn,
                min_size=min_size,
                max_size=max_size,
                command_timeout=30,
            )
            break
        except (OSError, asyncpg.CannotConnectNowError) as e:
            if attempt >= attempts:
                logger.error(
                    "Bazaga ulanib bo'lmadi: host=%s (%s). DATABASE_URL ni "
                    "tekshiring: Railway'da baza shu project ichida bo'lishi va "
                    "reference nomi aniq bo'lishi kerak.", host, e,
                )
                raise
            wait = delay * attempt
            logger.warning(
                "Bazaga ulanish %d/%d muvaffaqiyatsiz: host=%s (%s). %.0fs dan "
                "keyin qayta urinaman.", attempt, attempts, host, e, wait,
            )
            await asyncio.sleep(wait)

    logger.info("asyncpg pool initialized (host=%s)", host)
    return _pool


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("DB pool not initialized. Call init_pool() on startup.")
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
