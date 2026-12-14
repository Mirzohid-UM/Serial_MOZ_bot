"""Handlerlar: kanal posti, qidiruv -> fasl -> qism, ban, admin (lokal PostgreSQL).

Telegram obyektlari SimpleNamespace + AsyncMock bilan almashtirilgan.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

import handlers.admin as adm
import handlers.channel as ch
import handlers.search as hs
from tests.pg_helpers import PgTestCase

CHANNEL = -100
ADMIN = 42
USER = 7


def user(uid=USER):
    return SimpleNamespace(id=uid, username="u", full_name="User")


def text_message(text, uid=USER):
    return SimpleNamespace(text=text, from_user=user(uid), answer=AsyncMock(),
                           reply_to_message=None, chat=SimpleNamespace(id=uid))


def channel_post(caption, mid, *, chat=CHANNEL, video=True):
    return SimpleNamespace(chat=SimpleNamespace(id=chat), message_id=mid,
                           caption=caption, video=object() if video else None,
                           document=None)


def callback(data, uid=USER):
    return SimpleNamespace(
        data=data, from_user=user(uid),
        message=SimpleNamespace(edit_text=AsyncMock(), edit_reply_markup=AsyncMock(),
                                chat=SimpleNamespace(id=uid)),
        bot=SimpleNamespace(copy_message=AsyncMock(), send_message=AsyncMock()),
        answer=AsyncMock(),
    )


def buttons(markup):
    return [(b.text, b.callback_data) for row in markup.inline_keyboard for b in row]


class HandlerTest(PgTestCase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.patches = [patch.object(ch, "CHANNEL_IDS", {CHANNEL}),
                        patch.object(adm, "ADMIN_IDS", {ADMIN})]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for p in self.patches:
            p.stop()
        await super().asyncTearDown()

    async def seed(self):
        for n in (2, 1, 3):
            await ch.channel_post_handler(channel_post(f"Jigar {n}", 100 + n))
        await ch.channel_post_handler(channel_post("Jigar\n2-mavsum 1-qism", 200))
        await ch.channel_post_handler(channel_post("Lyuter 1", 300))

    # -------------------------------------------------- kanal
    async def test_channel_filters(self):
        await ch.channel_post_handler(channel_post("Jigar 1", 1, chat=-999))  # boshqa kanal
        await ch.channel_post_handler(channel_post("Jigar 1", 2, video=False))  # matn post
        await ch.channel_post_handler(channel_post("random", 3))                # reklama
        await ch.channel_post_handler(channel_post("Jigar 1", 4))
        async with self.pool.acquire() as conn:
            self.assertEqual(await conn.fetchval("SELECT count(*) FROM episodes"), 1)

        # Tahrir: boshqa qism raqami
        await ch.edited_channel_post_handler(channel_post("Jigar 5", 4))
        # Tahrirda nom yo'qolsa eski yozuv qoladi
        await ch.edited_channel_post_handler(channel_post("🔥", 4))
        async with self.pool.acquire() as conn:
            self.assertEqual(await conn.fetchval("SELECT episode FROM episodes"), 5)

    # -------------------------------------------------- qidiruv oqimi
    async def test_search_seasons_episodes_send(self):
        await self.seed()
        msg = text_message("jigar")
        await hs.search_handler(msg)
        text = msg.answer.call_args.args[0]
        kb = buttons(msg.answer.call_args.kwargs["reply_markup"])
        self.assertIn("2 ta fasl", text)
        self.assertEqual([t for t, _ in kb], ["1-fasl (3 qism)", "2-fasl (1 qism)"])

        call = callback(kb[0][1])
        await hs.series_callback(call)
        text = call.message.edit_text.call_args.args[0]
        kb = buttons(call.message.edit_text.call_args.kwargs["reply_markup"])
        self.assertIn("1-fasl", text)
        self.assertEqual([t for t, _ in kb], ["1", "2", "3", "🔙 Fasllar"])

        call = callback(kb[1][1])          # 2-qism
        await hs.series_callback(call)
        call.bot.copy_message.assert_awaited_once()
        kw = call.bot.copy_message.call_args.kwargs
        self.assertEqual((kw["chat_id"], kw["from_chat_id"], kw["message_id"],
                          kw["protect_content"]), (USER, CHANNEL, 102, True))

    async def test_single_season_goes_straight_to_episodes(self):
        await self.seed()
        msg = text_message("lyuter")
        await hs.search_handler(msg)
        kb = buttons(msg.answer.call_args.kwargs["reply_markup"])
        self.assertEqual([t for t, _ in kb], ["1"])        # orqaga tugmasi yo'q

    async def test_many_results_and_not_found(self):
        await ch.channel_post_handler(channel_post("Biz 1", 1))
        await ch.channel_post_handler(channel_post("Biz barchamiz o'likmiz 1", 2))
        msg = text_message("biz")
        await hs.search_handler(msg)
        kb = buttons(msg.answer.call_args.kwargs["reply_markup"])
        self.assertEqual(kb[0][0], "📺 Biz (1)")
        self.assertTrue(kb[0][1].startswith("sr:"))

        msg = text_message("zzzzqqq")
        await hs.search_handler(msg)
        self.assertIn("topilmadi", msg.answer.call_args.args[0])

    async def test_pagination(self):
        for n in range(1, 31):
            await ch.channel_post_handler(channel_post(f"Uzun serial {n}", n))
        msg = text_message("uzun serial")
        await hs.search_handler(msg)
        kb = buttons(msg.answer.call_args.kwargs["reply_markup"])
        self.assertEqual(len(kb), 26)                      # 25 qism + ➡️
        self.assertEqual(kb[-1][0], "➡️")
        call = callback(kb[-1][1])
        await hs.series_callback(call)
        kb2 = buttons(call.message.edit_text.call_args.kwargs["reply_markup"])
        self.assertEqual([t for t, _ in kb2], ["26", "27", "28", "29", "30", "⬅️"])

    async def test_deleted_post_is_removed(self):
        await self.seed()
        msg = text_message("lyuter")
        await hs.search_handler(msg)
        ep_cb = buttons(msg.answer.call_args.kwargs["reply_markup"])[0][1]
        call = callback(ep_cb)
        call.bot.copy_message.side_effect = TelegramBadRequest(
            method=None, message="Bad Request: message to copy not found")
        await hs.series_callback(call)
        self.assertIn("o'chirilgan", call.answer.call_args.args[0])
        msg = text_message("lyuter")
        await hs.search_handler(msg)
        self.assertIn("topilmadi", msg.answer.call_args.args[0])

    async def test_bad_callback_data(self):
        for data in ("ss:x:1:0", "sr:", "ep:1:2", "sr:999999"):
            call = callback(data)
            await hs.series_callback(call)
            self.assertTrue(call.answer.await_count, data)
            call.bot.copy_message.assert_not_called()

    # -------------------------------------------------- ban va admin
    async def test_ban_blocks_search_and_callbacks(self):
        await self.seed()
        msg = text_message(f"/ban {USER}", uid=ADMIN)
        await adm.ban_cmd(msg, SimpleNamespace(args=str(USER)))
        self.assertIn("ban qilindi", msg.answer.call_args.args[0])

        msg = text_message("jigar")
        await hs.search_handler(msg)
        self.assertIn("bloklangansiz", msg.answer.call_args.args[0])
        call = callback("ep:1")
        await hs.series_callback(call)
        call.bot.copy_message.assert_not_called()

        await adm.unban_cmd(text_message("", uid=ADMIN), SimpleNamespace(args=str(USER)))
        msg = text_message("jigar")
        await hs.search_handler(msg)
        self.assertIn("fasl", msg.answer.call_args.args[0])

    async def test_ban_guards(self):
        msg = text_message("", uid=ADMIN)
        await adm.ban_cmd(msg, SimpleNamespace(args="abc"))
        self.assertIn("Format", msg.answer.call_args.args[0])
        await adm.ban_cmd(msg, SimpleNamespace(args=str(ADMIN)))
        self.assertIn("Adminni", msg.answer.call_args.args[0])
        stranger = text_message("", uid=USER)
        await adm.ban_cmd(stranger, SimpleNamespace(args="5"))
        stranger.answer.assert_not_called()

    async def test_admin_stats(self):
        await self.seed()
        await hs.search_handler(text_message("jigar"))
        msg = text_message("/admin", uid=ADMIN)
        await adm.admin_stats(msg)
        text = msg.answer.call_args.args[0]
        self.assertIn("Foydalanuvchilar: 1", text)
        self.assertIn("Seriallar: 2", text)
        self.assertIn("Qismlar: 5", text)
        stranger = text_message("/admin")
        await adm.admin_stats(stranger)
        stranger.answer.assert_not_called()

    async def test_broadcast_with_confirm(self):
        for uid in (1, 2, 3):
            await hs.search_handler(text_message("x", uid=uid))
        await adm.set_banned(3, True, admin_id=ADMIN)

        msg = text_message("/post", uid=ADMIN)
        msg.reply_to_message = SimpleNamespace(chat=SimpleNamespace(id=ADMIN), message_id=55)
        await adm.post_cmd(msg)
        kb = buttons(msg.answer.call_args.kwargs["reply_markup"])
        self.assertIn("~2 ta", msg.answer.call_args.args[0])

        call = callback(kb[0][1], uid=ADMIN)
        call.bot.send_message.return_value = SimpleNamespace(edit_text=AsyncMock())
        call.bot.copy_message.side_effect = [None, TelegramForbiddenError(
            method=None, message="Forbidden: bot was blocked by the user")]
        with patch.object(adm, "SEND_DELAY", 0):
            await adm.broadcast_confirm(call)
        self.assertEqual(
            [c.kwargs["chat_id"] for c in call.bot.copy_message.call_args_list], [1, 2])
        self.assertEqual(await adm.list_broadcast_user_ids(), [1])   # 2 bloklagan

        # Ikkinchi bosish - eskirgan
        call2 = callback(kb[0][1], uid=ADMIN)
        await adm.broadcast_confirm(call2)
        self.assertIn("eskirgan", call2.answer.call_args.args[0])
        call2.bot.copy_message.assert_not_called()
