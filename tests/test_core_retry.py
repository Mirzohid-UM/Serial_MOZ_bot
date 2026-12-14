"""db.core.init_pool: ulanish xatosida qayta urinish, logda faqat host."""

import unittest
from unittest.mock import AsyncMock, patch

import db.core as core

DSN = "postgresql://user:secret@postgres.railway.internal:5432/railway"


class InitPoolRetryTest(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        core._pool = None

    def tearDown(self):
        core._pool = None

    async def test_retries_then_succeeds(self):
        pool = object()
        create = AsyncMock(side_effect=[OSError("Name or service not known"),
                                        OSError("Name or service not known"), pool])
        with patch.object(core.asyncpg, "create_pool", create), \
             patch.object(core.asyncio, "sleep", AsyncMock()) as sleep, \
             self.assertLogs("db.core", "WARNING") as logs:
            self.assertIs(await core.init_pool(DSN, attempts=5), pool)
        self.assertEqual(create.await_count, 3)
        self.assertEqual([c.args[0] for c in sleep.await_args_list], [2.0, 4.0])
        text = "\n".join(logs.output)
        self.assertIn("host=postgres.railway.internal", text)
        self.assertNotIn("secret", text)

    async def test_gives_up_with_clear_error(self):
        create = AsyncMock(side_effect=OSError("Name or service not known"))
        with patch.object(core.asyncpg, "create_pool", create), \
             patch.object(core.asyncio, "sleep", AsyncMock()), \
             self.assertLogs("db.core", "ERROR") as logs:
            with self.assertRaises(OSError):
                await core.init_pool(DSN, attempts=3)
        self.assertEqual(create.await_count, 3)
        self.assertIn("Bazaga ulanib bo'lmadi: host=postgres.railway.internal",
                      "\n".join(logs.output))
        self.assertNotIn("secret", "\n".join(logs.output))
        self.assertIsNone(core._pool)

    async def test_single_attempt_by_default(self):
        create = AsyncMock(side_effect=OSError("x"))
        with patch.object(core.asyncpg, "create_pool", create), \
             self.assertLogs("db.core", "ERROR"):
            with self.assertRaises(OSError):
                await core.init_pool(DSN)
        self.assertEqual(create.await_count, 1)
