"""Lokal PostgreSQL integratsion testlari uchun yordamchi.

TEST_DATABASE_URL berilmasa, testlar o'tkazib yuboriladi. Faqat localhost
dagi, nomi "_test" bilan tugaydigan baza qabul qilinadi: testlar
jadvallarni o'chirib qayta yaratadi.

    TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/serial_test \\
        python -m unittest discover -s tests -t .
"""

from __future__ import annotations

import os
import unittest
from urllib.parse import urlsplit

TEST_DSN = os.getenv("TEST_DATABASE_URL", "").strip()


def is_safe_test_dsn(dsn: str) -> bool:
    parts = urlsplit(dsn)
    return (parts.hostname or "") in ("localhost", "127.0.0.1", "::1") and \
        (parts.path or "").lstrip("/").endswith("_test")


def skip_reason() -> str | None:
    if not TEST_DSN:
        return "TEST_DATABASE_URL berilmagan"
    if not is_safe_test_dsn(TEST_DSN):
        return "TEST_DATABASE_URL localhost dagi *_test baza emas"
    return None


TABLES = ("episodes", "seasons", "series_aliases", "series", "users", "audit_log")


class PgTestCase(unittest.IsolatedAsyncioTestCase):
    """Har bir test toza sxemada: jadvallar o'chiriladi va init_db() ishlaydi."""

    migrate = True

    async def asyncSetUp(self):
        reason = skip_reason()
        if reason:
            self.skipTest(reason)

        import db.core as core
        from db.migrations import init_db

        core._pool = None
        self.pool = await core.init_pool(dsn=TEST_DSN, min_size=1, max_size=4)
        async with self.pool.acquire() as conn:
            await conn.execute("DROP TABLE IF EXISTS " + ", ".join(TABLES) + " CASCADE")
        if self.migrate:
            await init_db()

    async def asyncTearDown(self):
        from db.core import close_pool

        await close_pool()

    async def post(self, caption, mid, *, channel=-100):
        """Kanal posti kabi qism qo'shadi."""
        from db.series import upsert_episode
        from service.episodes import parse_episode_post

        info = parse_episode_post(caption)
        assert info is not None, caption
        return await upsert_episode(info, channel_id=channel, message_id=mid)
