"""Migratsiya, qism saqlash, qidiruv va ro'yxatlar (lokal PostgreSQL)."""

import asyncpg

from tests.pg_helpers import PgTestCase


class MigrationTest(PgTestCase):

    async def test_idempotent_and_constraints(self):
        from db.migrations import init_db

        await init_db()
        await init_db()
        async with self.pool.acquire() as conn:
            tables = {
                r["tablename"] for r in await conn.fetch(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                )
            }
            self.assertTrue({"series", "series_aliases", "seasons", "episodes",
                             "users", "audit_log"} <= tables)
            idx = {r["indexname"] for r in await conn.fetch("SELECT indexname FROM pg_indexes")}
            self.assertIn("idx_series_name_trgm", idx)

            await conn.execute(
                "INSERT INTO series (name, name_norm, created_at, updated_at) "
                "VALUES ('A', 'a', 0, 0)"
            )
            with self.assertRaises(asyncpg.UniqueViolationError):
                await conn.execute(
                    "INSERT INTO series (name, name_norm, created_at, updated_at) "
                    "VALUES ('A2', 'a', 0, 0)"
                )


class EpisodeStoreTest(PgTestCase):

    async def test_grouping_and_order(self):
        from db.series import get_series, list_episodes, list_seasons, search_series

        await self.post("Jigar 2", 11)
        await self.post("Jigar 1", 10)
        await self.post("Jigar\n2-mavsum 1-qism", 12)
        await self.post("Jigar", 13)            # raqamsiz qism
        await self.post("Wonder Man - S01E03 - Pacoima.mkv", 3)

        found = await search_series("jigar")
        self.assertEqual([(f["name"], f["episodes"]) for f in found], [("Jigar", 4)])
        sid = found[0]["id"]

        self.assertEqual(await list_seasons(sid), [
            {"number": 1, "episodes": 3}, {"number": 2, "episodes": 1},
        ])
        eps, total = await list_episodes(sid, 1)
        self.assertEqual(total, 3)
        # Raqamlilar tartib bilan, raqamsiz oxirida
        self.assertEqual([e["episode"] for e in eps], [1, 2, None])
        self.assertEqual((await get_series(sid))["episodes"], 4)

    async def test_edit_moves_episode_and_cleans_up(self):
        from db.series import search_series

        await self.post("Lyuter 1", 1)
        await self.post("Lyuter 2", 1)          # bir xil post tahrirlandi
        res = await search_series("lyuter")
        self.assertEqual(res[0]["episodes"], 1)

        await self.post("Bardosh 1", 1)         # boshqa serialga ko'chdi
        self.assertEqual(await search_series("lyuter"), [])
        async with self.pool.acquire() as conn:
            self.assertEqual(await conn.fetchval("SELECT count(*) FROM series"), 1)
            self.assertEqual(await conn.fetchval("SELECT count(*) FROM seasons"), 1)

    async def test_delete_episode(self):
        from db.series import delete_episode_by_post, search_series

        await self.post("Lyuter 1", 1)
        self.assertTrue(await delete_episode_by_post(channel_id=-100, message_id=1))
        self.assertFalse(await delete_episode_by_post(channel_id=-100, message_id=1))
        self.assertEqual(await search_series("lyuter"), [])


class SearchTest(PgTestCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.post("Uyin | Squid Game | Игра в кальмара 1", 1)
        await self.post("Derryga xush kelibsiz 1", 2)
        await self.post("Biz barchamiz o'likmiz 1", 3)
        await self.post("Biz 1", 4)

    async def test_alias_and_cyrillic(self):
        from db.series import search_series

        for q in ("squid", "squid game", "игра в кальмара", "uyin"):
            res = await search_series(q)
            self.assertEqual([r["name"] for r in res], ["Uyin"], q)

    async def test_typos(self):
        from db.series import search_series

        self.assertEqual([r["name"] for r in await search_series("deryga xush")],
                         ["Derryga xush kelibsiz"])
        self.assertEqual([r["name"] for r in await search_series("squd gam")], ["Uyin"])

    async def test_exact_first_and_nothing(self):
        from db.series import search_series

        self.assertEqual([r["name"] for r in await search_series("biz")][0], "Biz")
        self.assertEqual(await search_series("zzzzqqq"), [])
        self.assertEqual(await search_series("🔥"), [])
