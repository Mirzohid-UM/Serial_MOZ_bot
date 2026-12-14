"""Foydalanuvchilar: bot bepul, faqat ban va "botni bloklagan" holati bor."""

from __future__ import annotations

import json
import time
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from db.core import get_pool

TZ = ZoneInfo("Asia/Tashkent")


async def upsert_user(user_id: int, username: str | None, full_name: str | None) -> None:
    now = int(time.time())
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            INSERT INTO users (user_id, username, full_name, joined_at, last_seen)
            VALUES ($1, $2, $3, $4, $4)
            ON CONFLICT (user_id) DO UPDATE SET
                username = EXCLUDED.username,
                full_name = EXCLUDED.full_name,
                last_seen = EXCLUDED.last_seen,
                is_bot_blocked = FALSE
            """,
            int(user_id), username, (full_name or "")[:200], now,
        )


async def is_banned(user_id: int) -> bool:
    async with get_pool().acquire() as conn:
        return bool(await conn.fetchval(
            "SELECT is_banned FROM users WHERE user_id = $1", int(user_id)
        ))


async def set_banned(user_id: int, banned: bool, *, admin_id: int) -> None:
    """Ban/unban. Foydalanuvchi hali botga yozmagan bo'lsa ham yoziladi."""
    now = int(time.time())
    async with get_pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                """
                INSERT INTO users (user_id, joined_at, last_seen, is_banned)
                VALUES ($1, $2, $2, $3)
                ON CONFLICT (user_id) DO UPDATE SET is_banned = EXCLUDED.is_banned
                """,
                int(user_id), now, bool(banned),
            )
            await conn.execute(
                """
                INSERT INTO audit_log (actor_id, action, target_id, meta, created_at)
                VALUES ($1, $2, $3, $4::jsonb, $5)
                """,
                int(admin_id), "ban" if banned else "unban", int(user_id),
                json.dumps({}), now,
            )


async def set_bot_blocked(user_id: int) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            "UPDATE users SET is_bot_blocked = TRUE WHERE user_id = $1", int(user_id)
        )


async def list_broadcast_user_ids() -> list[int]:
    """Ban qilinmagan va botni bloklamagan foydalanuvchilar."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT user_id FROM users "
            "WHERE NOT is_banned AND NOT is_bot_blocked ORDER BY user_id"
        )
    return [int(r["user_id"]) for r in rows]


async def user_counts() -> dict:
    today = int(datetime.combine(datetime.now(TZ).date(), dtime.min, tzinfo=TZ).timestamp())
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT COUNT(*)                                   AS total,
                   COUNT(*) FILTER (WHERE joined_at >= $1)    AS new_today,
                   COUNT(*) FILTER (WHERE last_seen >= $1)    AS active_today,
                   COUNT(*) FILTER (WHERE is_banned)          AS banned,
                   COUNT(*) FILTER (WHERE is_bot_blocked)     AS blocked
            FROM users
            """,
            today,
        )
    return {k: int(v) for k, v in dict(row).items()}
