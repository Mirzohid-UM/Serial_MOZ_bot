"""scripts.import_from_kino_moz (lokal PostgreSQL: ikkita *_test baza).

KINO_TEST_DATABASE_URL - Kino MOZ sxemasidagi manba baza (testda yaratiladi).
"""

import asyncio
import os
import subprocess
import sys

import asyncpg

from tests.pg_helpers import TEST_DSN, PgTestCase, is_safe_test_dsn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KINO_DSN = os.getenv("KINO_TEST_DATABASE_URL", "").strip()

KINO_SCHEMA = """
DROP TABLE IF EXISTS movie_aliases, movies;
CREATE TABLE movies (
    id BIGSERIAL PRIMARY KEY, channel_id BIGINT NOT NULL, message_id BIGINT NOT NULL,
    title TEXT, title_raw TEXT, title_norm TEXT, created_at BIGINT,
    kind TEXT NOT NULL DEFAULT 'film', kind_source TEXT NOT NULL DEFAULT 'auto',
    series_key TEXT, season INTEGER, episode INTEGER,
    UNIQUE (channel_id, message_id)
);
CREATE TABLE movie_aliases (
    id BIGSERIAL PRIMARY KEY, channel_id BIGINT NOT NULL, message_id BIGINT NOT NULL,
    alias_raw TEXT NOT NULL, alias_norm TEXT NOT NULL, created_at BIGINT DEFAULT 0
);
"""


def run_script(*args, dst=TEST_DSN, src=KINO_DSN):
    env = dict(os.environ, DATABASE_URL=dst, KINO_DATABASE_URL=src)
    return subprocess.run([sys.executable, "-m", "scripts.import_from_kino_moz", *args],
                          cwd=ROOT, env=env, capture_output=True, text=True)


class ImportTest(PgTestCase):

    async def asyncSetUp(self):
        if not KINO_DSN or not is_safe_test_dsn(KINO_DSN):
            self.skipTest("KINO_TEST_DATABASE_URL (localhost *_test) berilmagan")
        await super().asyncSetUp()
        self.kino = await asyncpg.connect(KINO_DSN)
        await self.kino.execute(KINO_SCHEMA)
        rows = [
            (1, "Wonder Man - S01E03 - Pacoima.mkv", "series", 1, 3),
            (2, "Wonder Man - S01E04 - Doorman.mkv", "series", 1, 4),
            (3, "Biz Barchamiz O'likmiz 2", "series", None, 2),
            (4, "Biz barchamiz o'likmiz", "series", 1, 8),
            (5, "Avatar 3", "film", None, None),
            (6, "random", "junk", None, None),
            (7, "🔥", "series", None, None),        # nomsiz: o'tkaziladi
        ]
        for mid, title, kind, s, e in rows:
            await self.kino.execute(
                "INSERT INTO movies (channel_id, message_id, title, title_raw, kind, "
                "season, episode) VALUES (-500, $1, $2, $2, $3, $4, $5)",
                mid, title, kind, s, e,
            )
        await self.kino.execute(
            "INSERT INTO movie_aliases (channel_id, message_id, alias_raw, alias_norm) "
            "VALUES (-500, 3, 'All of Us Are Dead 2', 'all of us are dead 2')"
        )

    async def asyncTearDown(self):
        if hasattr(self, "kino"):
            await self.kino.close()
        await super().asyncTearDown()

    async def snapshot(self):
        async with self.pool.acquire() as conn:
            return [tuple(r) for r in await conn.fetch(
                """
                SELECT s.name, se.number, e.episode, e.message_id, e.source
                FROM episodes e JOIN seasons se ON se.id = e.season_id
                JOIN series s ON s.id = e.series_id ORDER BY e.message_id
                """
            )]

    async def test_dry_run_then_apply(self):
        kino_before = await self.kino.fetch("SELECT * FROM movies ORDER BY id")

        res = await asyncio.to_thread(run_script)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Ko'chiriladi: 4 ta qism, 2 ta serial", res.stdout)
        self.assertIn("Nomi aniqlanmadi (o'tkazildi): 1", res.stdout)
        self.assertIn("DRY-RUN", res.stdout)
        self.assertEqual(await self.snapshot(), [])
        for secret in (TEST_DSN, KINO_DSN):
            self.assertNotIn(secret, res.stdout + res.stderr)

        res = await asyncio.to_thread(run_script, "--apply")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(await self.snapshot(), [
            ("Wonder Man", 1, 3, 1, "kino_import"),
            ("Wonder Man", 1, 4, 2, "kino_import"),
            ("Biz Barchamiz O'likmiz", 1, 2, 3, "kino_import"),
            ("Biz Barchamiz O'likmiz", 1, 8, 4, "kino_import"),
        ])
        async with self.pool.acquire() as conn:
            aliases = await conn.fetchval("SELECT array_agg(alias) FROM series_aliases")
        self.assertEqual(aliases, ["All of Us Are Dead"])

        # Qayta ishga tushirish: hammasi allaqachon bor
        res = await asyncio.to_thread(run_script, "--apply")
        self.assertIn("allaqachon bor: 4", res.stdout)
        self.assertIn("Ko'chiriladi: 0 ta qism", res.stdout)

        # Manba o'zgarmagan
        self.assertEqual(await self.kino.fetch("SELECT * FROM movies ORDER BY id"),
                         kino_before)

    async def test_channel_post_wins(self):
        await self.post("Wonder Man\nS01E03 (kanaldan)", 1, channel=-500)
        res = await asyncio.to_thread(run_script, "--apply")
        self.assertIn("allaqachon bor: 1", res.stdout)
        rows = await self.snapshot()
        self.assertEqual(rows[0][3:], (1, "channel"))

    async def test_guards(self):
        res = await asyncio.to_thread(
            run_script, "--apply", dst="postgresql://u:p@db.example.invalid/serial")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("--i-know-this-is-prod", res.stderr)
        self.assertNotIn("u:p@", res.stdout + res.stderr)

        res = await asyncio.to_thread(run_script, dst=KINO_DSN)
        self.assertIn("bir xil baza", res.stderr)

        await self.kino.execute("ALTER TABLE movies DROP COLUMN kind")
        res = await asyncio.to_thread(run_script)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("kind ustunlari yo'q", res.stderr)
