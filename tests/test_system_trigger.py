import asyncio
from dataclasses import replace
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory

import discord

import bot
import cards
import database as db
import settings
import directory_guide as guide


class StoreFixture:
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.path_patch = patch.object(db, "DATABASE_PATH", Path(self.temp.name) / "test.db")
        self.path_patch.start()
        self.settings_patch = patch.object(bot, "settings", replace(bot.settings, entries_per_page=8, card_layout="inline"))
        self.settings_patch.start()
        db.initialize_database()
        db.add_system(100, "First System")

    def tearDown(self):
        self.settings_patch.stop()
        self.path_patch.stop()
        self.temp.cleanup()

    def add_rows(self, count=19):
        for number in range(count):
            db.add_trigger(100, "A", f"Trigger {number + 1}", f"Member {number + 1}", f"Sub {number + 1}" if number % 2 else None)


class StoreCase(StoreFixture, unittest.TestCase):

    def test_numbering_survives_pages_edits_and_deletes(self):
        self.add_rows()
        db.set_page(100, db.page_key("A"), 1)
        embed, page = bot.system_card(100, "A")
        self.assertEqual(page.index, 1)
        self.assertTrue(embed.fields[0].value.startswith("`A9` · "))
        db.remove_trigger(100, "A2")
        db.edit_trigger(100, "A9", member="Updated member")
        self.assertEqual(db.get_trigger(100, "A9")["member"], "Updated member")
        self.assertEqual(db.add_trigger(100, "A", "New", "New member"), "A20")
        self.assertEqual(db.get_trigger(100, "A3")["trigger"], "Trigger 3")

    def test_guilds_are_isolated(self):
        db.add_system(200, "Other server")
        db.add_trigger(200, "A", "Other", "Other member")
        self.assertEqual(db.get_triggers(100, "A"), [])
        db.add_trigger(100, "A", "Local", "Local member")
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Local")
        self.assertEqual(db.get_trigger(200, "A1")["trigger"], "Other")
        db.set_page(100, db.page_key("A"), 7)
        self.assertEqual(db.get_page(200, db.page_key("A")), 0)
        db.set_dashboard_message(100, db.page_key("A"), 111, 222)
        self.assertIsNone(db.get_dashboard_message(200, db.page_key("A")))

    def test_card_letters_extend_after_z_and_rename_keeps_reference(self):
        for index in range(2, 29):
            db.add_system(100, f"System {index}")
        self.assertEqual(db.card_letter(27), "AA")
        self.assertEqual(db.card_number("ab"), 28)
        self.assertEqual(db.add_trigger(100, "AA", "Test", "Member"), "AA1")
        db.rename_system(100, "AA", "Renamed")
        self.assertEqual(db.get_trigger(100, "AA1")["system_name"], "Renamed")

    def test_duplicate_system_names_are_rejected(self):
        with self.assertRaises(ValueError):
            db.add_system(100, "  FIRST System  ")

    def test_invalid_reference_and_text_are_rejected(self):
        for reference in ["A0", "A-1", "1", "A1 OR 1=1", "A1\nA2", "A9999999999"]:
            with self.subTest(reference=reference), self.assertRaises(ValueError):
                db.get_trigger(100, reference)
        for trigger in ["  ", "X" * 301]:
            with self.assertRaises(ValueError):
                db.add_trigger(100, "A", trigger, "Member")
        with self.assertRaises(ValueError):
            db.get_trigger(100, "B1")

    def test_undo_preserves_original_reference_and_monotonic_allocation(self):
        db.add_trigger(100, "A", "First", "Member", "Sub")
        db.edit_trigger(100, "A1", trigger="Changed", subsystem="None")
        self.assertIsNone(db.get_trigger(100, "A1")["subsystem"])
        db.undo_last_action(100)
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "First")
        self.assertEqual(db.get_trigger(100, "A1")["subsystem"], "Sub")
        db.remove_trigger(100, "A1")
        db.undo_last_action(100)
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "First")
        db.undo_last_action(100)
        self.assertEqual(db.get_triggers(100, "A"), [])
        self.assertEqual(db.add_trigger(100, "A", "Second", "Member"), "A2")

    def test_undo_is_per_server(self):
        db.add_trigger(100, "A", "First", "Member")
        with self.assertRaises(ValueError):
            db.undo_last_action(200)
        self.assertEqual(len(db.get_triggers(100, "A")), 1)

    def test_concurrent_allocations_are_unique(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            references = list(executor.map(lambda index: db.add_trigger(100, "A", str(index), "Member"), range(16)))
        self.assertEqual(len(set(references)), 16)
        self.assertEqual({row["reference_number"] for row in db.get_triggers(100, "A")}, set(range(1, 17)))

    def test_columns_keep_order_and_none_placeholders(self):
        self.add_rows(3)
        embed, _ = bot.system_card(100, "A")
        self.assertEqual([field.name for field in embed.fields], ["Trigger", "Member", "SubSystem"])
        self.assertTrue(all(field.inline for field in embed.fields))
        values = [field.value.splitlines() for field in embed.fields]
        self.assertEqual(values[0], ["`A1` · Trigger 1", "`A2` · Trigger 2", "`A3` · Trigger 3"])
        self.assertEqual(values[1], ["Member 1", "Member 2", "Member 3"])
        self.assertEqual(values[2], ["None", "Sub 2", "None"])
        self.assertEqual(embed.title, "🖥️ First System")
        self.assertIn("(Card A)\nPage 1 of 1", embed.footer.text)
        self.assertIn(cards.DIVIDER, embed.description)
        self.assertIn("Page 1 of 1 | 3 Entries", embed.footer.text)

    def test_page_deletion_clamps_and_previous_next_wrap(self):
        self.add_rows(9)
        db.set_page(100, db.page_key("A"), 1)
        db.remove_trigger(100, "A9")
        _, page = bot.system_card(100, "A")
        self.assertEqual((page.index, page.count), (0, 1))
        self.assertEqual(db.get_page(100, db.page_key("A")), 0)
        self.assertEqual(db.move_page(100, db.page_key("A"), -1, 3), 2)
        self.assertEqual(db.move_page(100, db.page_key("A"), 1, 3), 0)

    def test_empty_system_retains_headers_and_page_count(self):
        embed, page = bot.system_card(100, "A")
        self.assertEqual(len(embed.fields), 3)
        self.assertEqual((page.index, page.count, page.total), (0, 1, 0))
        self.assertIn("Page 1 of 1 | 0 Entries", embed.footer.text)

    def test_long_unicode_and_markdown_values_fit_embed_limits(self):
        text = "*" * 300
        for index in range(12):
            db.add_trigger(100, "A", text, "界" * 300, "😀" * 300)
        system = db.get_system(100, "A")
        for layout in ("inline", "table"):
            with self.subTest(layout=layout):
                rows = db.get_triggers(100, "A")
                first = cards.paginate(rows, entries_per_page=12, layout=layout)
                found = []
                for index in range(first.count):
                    page = cards.paginate(rows, index, entries_per_page=12, layout=layout)
                    embed = cards.build_card(system, page, layout)
                    self.assertLessEqual(len(embed), 6000)
                    self.assertLessEqual(cards.text_length(embed.description), 4096)
                    self.assertTrue(all(cards.text_length(field.value) <= 1024 for field in embed.fields))
                    if layout == "inline":
                        self.assertTrue(all(len(field.value.splitlines()) == len(page.rows) for field in embed.fields))
                    found.extend(row["reference_number"] for row in page.rows)
                self.assertEqual(found, list(range(1, 13)))

    def test_full_record_retains_unshortened_values_horizontally(self):
        db.add_trigger(100, "A", "Trigger " * 35, "Member " * 40, "Sub " * 60)
        row = db.get_trigger(100, "A1")
        embed = cards.build_card(db.get_system(100, "A"), cards.CardPage([row], 0, 1, 1))
        self.assertIn(row["trigger"], embed.description)
        self.assertIn("`A1`", embed.description)
        self.assertEqual(len(embed.fields), 0)

    def test_table_fallback_is_explicit_horizontal_and_sanitizes_rows(self):
        db.add_trigger(100, "A", "One\n```|Two", "Member|One", None)
        db.set_layout(100, "A", "table")
        embed, _ = bot.system_card(100, "A")
        self.assertIn("```text", embed.description)
        self.assertEqual(embed.description.count("```"), 2)
        lines = embed.description.split("```text\n")[1].split("\n```")[0].splitlines()
        self.assertEqual([value.strip() for value in lines[0].split("|")], list(cards.HEADERS))
        self.assertEqual(len(lines[2].split(" | ")), 3)
        self.assertIn("None", lines[2])

    def test_data_and_message_positions_survive_reinitialization(self):
        self.add_rows(10)
        db.set_dashboard_channel(100, 333)
        db.set_dashboard_message(100, db.page_key("A"), 333, 444)
        db.set_page(100, db.page_key("A"), 1)
        db.initialize_database()
        self.assertEqual(tuple(db.get_dashboard_message(100, db.page_key("A"))), (333, 444))
        self.assertEqual(db.get_page(100, db.page_key("A")), 1)
        self.assertEqual(len(db.get_triggers(100, "A")), 10)

    def test_entry_id_selects_the_record_independently_of_its_text_or_system_name(self):
        db.add_system(100, "Second System")
        db.add_trigger(100, "A", "Identical trigger", "Identical member")
        db.add_trigger(100, "B", "Identical trigger", "Identical member")
        db.rename_system(100, "A", "Renamed System")
        db.edit_trigger(100, "a1", trigger="Changed using ID")
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Changed using ID")
        self.assertEqual(db.get_trigger(100, "B1")["trigger"], "Identical trigger")

    def test_edit_form_snapshot_prevents_overwriting_a_later_change(self):
        db.add_trigger(100, "A", "Original", "Member")
        snapshot = dict(db.get_trigger(100, "A1"))
        db.edit_trigger(100, "A1", member="Updated by another editor")
        with self.assertRaisesRegex(ValueError, "changed after you opened"):
            db.edit_trigger(100, "A1", trigger="Old form contents", expected_record=snapshot)
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Original")
        self.assertEqual(db.get_trigger(100, "A1")["member"], "Updated by another editor")

    def test_non_system_database_is_rejected_without_migration(self):
        other_path = Path(self.temp.name) / "movie.db"
        with sqlite3.connect(other_path) as connection:
            connection.execute("CREATE TABLE media (title TEXT)")
            connection.execute("INSERT INTO media VALUES ('Keep me')")
        with patch.object(db, "DATABASE_PATH", other_path), self.assertRaises(ValueError):
            db.initialize_database()
        with sqlite3.connect(other_path) as connection:
            self.assertEqual(connection.execute("SELECT title FROM media").fetchone()[0], "Keep me")
            self.assertEqual(connection.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0], 1)


class RowLayoutCase(StoreFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.rows_patch = patch.object(bot, "settings", replace(bot.settings, entries_per_page=40, card_layout="rows"))
        self.rows_patch.start()

    def tearDown(self):
        self.rows_patch.stop()
        super().tearDown()

    def test_short_records_fill_forty_entry_pages_without_loss(self):
        self.add_rows(47)
        expected = [f"A{number}" for number in range(1, 48)]
        found = []
        for index, count in enumerate((40, 7)):
            embed, page = bot.system_card(100, "A", index)
            self.assertEqual((page.index, page.count, page.total), (index, 2, 47))
            self.assertEqual(len(page.rows), count)
            lines = [line for line in embed.description.splitlines() if line.startswith("`A")]
            found.extend(line.split("`", 2)[1] for line in lines)
            self.assertEqual(len(embed.fields), 0)
            self.assertNotIn("```", embed.description)
            self.assertIn("**Trigger ┃ Member ┃ SubSystem**", embed.description)
        self.assertEqual(found, expected)
        db.set_page(100, db.page_key("A"), 9)
        _, page = bot.system_card(100, "A")
        self.assertEqual((page.index, db.get_page(100, db.page_key("A"))), (1, 1))

    def test_forty_medium_length_entries_fit_without_the_old_readability_budget(self):
        for number in range(40):
            db.add_trigger(100, "A", f"Trigger with some extra context {number + 1}", "Member Name", "SubSystem Name")
        embed, page = bot.system_card(100, "A")
        self.assertEqual((len(page.rows), page.count, page.total), (40, 1, 40))
        self.assertGreater(cards.text_length(embed.description), 1800)
        self.assertLessEqual(cards.text_length(embed.description), 4096)
        self.assertIn("`A40`", embed.description)

    def test_forty_target_still_splits_at_payload_limits_without_losing_text(self):
        for number in range(83):
            db.add_trigger(100, "A", "*" * 50, "😀" * 20, "界" * 10)
        rows = db.get_triggers(100, "A")
        first = cards.paginate(rows, entries_per_page=40)
        self.assertGreater(first.count, 3)
        found = []
        for index in range(first.count):
            page = cards.paginate(rows, index, entries_per_page=40)
            embed = cards.build_card(db.get_system(100, "A"), page)
            self.assertLessEqual(len(page.rows), 40)
            self.assertLessEqual(cards.text_length(embed.description), 4096)
            self.assertLessEqual(cards.text_length(embed.title + embed.description + embed.footer.text), 6000)
            self.assertNotIn("…", embed.description)
            self.assertIn("😀" * 20, embed.description)
            self.assertIn("界" * 10, embed.description)
            found.extend(row["reference_number"] for row in page.rows)
            if index + 1 < first.count and len(page.rows) < 40:
                following = cards.paginate(rows, index + 1, entries_per_page=40).rows[0]
                overflowing, _ = cards.card_body("A", page.rows + [following], "rows")
                self.assertGreater(cards.text_length(overflowing), 4096)
        self.assertEqual(found, list(range(1, 84)))

    def test_each_full_width_row_keeps_its_member_and_subsystem(self):
        self.add_rows(3)
        embed, _ = bot.system_card(100, "A")
        lines = [line for line in embed.description.splitlines() if line.startswith("`A")]
        self.assertEqual(lines, [
            "`A1` · Trigger 1 ┃ Member 1 ┃ None",
            "`A2` · Trigger 2 ┃ Member 2 ┃ Sub 2",
            "`A3` · Trigger 3 ┃ Member 3 ┃ None",
        ])

    def test_long_unicode_and_markdown_records_split_pages_and_keep_all_references(self):
        for index in range(47):
            db.add_trigger(100, "A", "*" * 300, "界" * 300, "😀" * 300)
        _, initial = bot.system_card(100, "A")
        self.assertGreater(initial.count, 3)
        found = []
        for index in range(initial.count):
            embed, page = bot.system_card(100, "A", index)
            self.assertLessEqual(len(page.rows), 40)
            self.assertLessEqual(cards.text_length(embed.description), 4096)
            self.assertLessEqual(cards.text_length(embed.title + embed.description + embed.footer.text), 6000)
            self.assertNotIn("…", embed.description)
            self.assertIn("界" * 300, embed.description)
            self.assertIn("😀" * 300, embed.description)
            found.extend(row["reference_number"] for row in page.rows)
        self.assertEqual(found, list(range(1, 48)))
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "*" * 300)

    def test_empty_rows_card_keeps_header_and_correct_counts(self):
        embed, page = bot.system_card(100, "A")
        self.assertEqual((page.index, page.count, page.total), (0, 1, 0))
        self.assertIn("Trigger ┃ Member ┃ SubSystem", embed.description)
        self.assertIn("No triggers", embed.description)
        self.assertEqual(embed.fields, [])

    def test_row_text_cannot_inject_entries_or_extra_separators(self):
        db.add_trigger(100, "A", "First\n```|Second", "Member┃One", "Sub\nSystem")
        embed, _ = bot.system_card(100, "A")
        lines = [line for line in embed.description.splitlines() if line.startswith("`A")]
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(lines[0].split(cards.ROW_SEPARATOR)), 3)
        self.assertNotIn("```", embed.description)

    def test_full_details_use_the_card_width_without_shortening_values(self):
        db.add_trigger(100, "A", "Trigger " * 35, "Member " * 40, "Sub " * 60)
        row = db.get_trigger(100, "A1")
        embed = cards.build_card(db.get_system(100, "A"), cards.CardPage([row], 0, 1, 1))
        self.assertEqual(embed.fields, [])
        for key in ("trigger", "member", "subsystem"):
            self.assertIn(row[key], embed.description)
        self.assertIn("`A1`", embed.description)
        self.assertNotIn("…", embed.description)
        self.assertNotIn("/trigger", embed.footer.text)

    def test_phone_keyboard_emojis_survive_storage_and_rendering(self):
        for index, emoji in enumerate(("🌙", "👩🏽‍💻", "🏳️‍🌈", "🇨🇦", "👨‍👩‍👧‍👦")):
            system = db.add_system(100, f"Emoji System {index}", emoji)
            letter = db.card_letter(system["card_number"])
            embed, _ = bot.system_card(100, letter)
            self.assertTrue(embed.title.startswith(emoji + " "))
            self.assertEqual(db.get_system(100, letter)["emoji"], emoji)
        db.add_trigger(100, "A", "Original", "Member")
        db.rename_system(100, "A", emoji="🌸")
        self.assertEqual(db.get_system(100, "A")["name"], "First System")
        self.assertEqual(db.get_system(100, "A")["emoji"], "🌸")
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Original")
        db.rename_system(100, "A", name="Renamed", emoji="none")
        embed, _ = bot.system_card(100, "A")
        self.assertEqual(embed.title, "Renamed")
        self.assertIn("(Card A)\nPage ", embed.footer.text)

    def test_version_two_upgrade_adds_default_emoji_without_changing_entry_data(self):
        db.add_trigger(100, "A", "Original", "Member")
        before = dict(db.get_trigger(100, "A1"))
        with db.transaction(write=True) as connection:
            connection.execute("ALTER TABLE systems DROP COLUMN emoji")
            connection.execute("UPDATE system_trigger_schema SET version=2")
        db.initialize_database()
        self.assertEqual(db.get_system(100, "A")["emoji"], "🖥️")
        self.assertEqual(dict(db.get_trigger(100, "A1")), before)

    def test_version_one_migration_keeps_data_references_history_pages_and_messages(self):
        self.add_rows(3)
        db.add_system(100, "Second")
        db.set_layout(100, "A", "inline")
        db.set_layout(100, "B", "table")
        db.set_dashboard_message(100, db.page_key("A"), 333, 444)
        db.set_page(100, db.page_key("A"), 1)
        before = [dict(row) for row in db.get_triggers(100, "A")]
        with db.transaction(write=True) as connection:
            connection.execute("UPDATE system_trigger_schema SET version=1")
        db.initialize_database()
        self.assertEqual([dict(row) for row in db.get_triggers(100, "A")], before)
        self.assertEqual([row["layout"] for row in db.get_systems(100)], ["rows", "rows"])
        self.assertEqual(tuple(db.get_dashboard_message(100, db.page_key("A"))), (333, 444))
        self.assertEqual(db.get_page(100, db.page_key("A")), 1)
        db.undo_last_action(100)
        self.assertEqual(len(db.get_triggers(100, "A")), 2)
        self.assertEqual(db.add_trigger(100, "A", "Next", "Member"), "A4")
        # Explicit legacy choices after the migration are not reset on restart.
        db.set_layout(100, "A", "table")
        db.initialize_database()
        self.assertEqual(db.get_system(100, "A")["layout"], "table")

    def test_unknown_schema_is_rejected_before_changing_records(self):
        db.add_trigger(100, "A", "Original", "Member")
        with db.transaction(write=True) as connection:
            connection.execute("UPDATE system_trigger_schema SET version=999")
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            db.initialize_database()
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Original")


class InteractionCase(StoreFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        bot.guild_locks.clear()
        bot.pending_clears.clear()

    def interaction(self, user_id=7, message_id=555):
        response = SimpleNamespace(done=False)

        async def finish_response(*args, **kwargs):
            response.done = True

        response.is_done = lambda: response.done
        response.defer = AsyncMock(side_effect=finish_response)
        response.edit_message = AsyncMock(side_effect=finish_response)
        response.send_message = AsyncMock(side_effect=finish_response)
        response.send_modal = AsyncMock(side_effect=finish_response)
        return SimpleNamespace(guild_id=100, user=SimpleNamespace(id=user_id), permissions=SimpleNamespace(manage_guild=True), message=SimpleNamespace(id=message_id), response=response, followup=SimpleNamespace(send=AsyncMock()))

    def directory_channel(self):
        messages = {}

        def make_message(message_id):
            message = SimpleNamespace(id=message_id, embed=None, view=None, embeds=[], components=[], content="")

            async def edit(**kwargs):
                message.embed = kwargs["embed"]
                message.view = kwargs["view"]
                message.embeds = [kwargs["embed"]]
                message.components = kwargs["view"].to_components() if kwargs["view"] is not None else []
                message.content = kwargs.get("content") or ""

            message.edit = AsyncMock(side_effect=edit)
            message.delete = AsyncMock(side_effect=lambda: messages.pop(message_id, None))
            message.author = SimpleNamespace(id=999)
            messages[message_id] = message
            return message

        async def fetch(message_id):
            if message_id not in messages:
                raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Deleted")
            return messages[message_id]

        async def send(**kwargs):
            message = make_message(max(messages, default=0) + 100)
            message.embed, message.view = kwargs["embed"], kwargs["view"]
            message.embeds = [kwargs["embed"]]
            message.components = kwargs["view"].to_components() if kwargs["view"] is not None else []
            return message

        channel = SimpleNamespace(id=333, guild=SimpleNamespace(id=100), fetch_message=AsyncMock(side_effect=fetch), send=AsyncMock(side_effect=send))
        db.set_dashboard_channel(100, channel.id)

        def seed(key, message_id):
            message = make_message(message_id)
            db.set_dashboard_message(100, key, channel.id, message_id)
            return message

        return channel, messages, seed

    def assert_directory_order(self, messages, letters):
        stored = db.get_dashboard_messages(100)
        ordered = sorted(stored, key=lambda row: row[2])
        self.assertEqual([row[0] for row in ordered], [guide.HEADER_KEY] + [db.page_key(letter) for letter in letters] + [guide.COMMANDS_KEY])
        header = messages[ordered[0][2]]
        self.assertEqual(header.embed.description, "## Basic Command List At Bottom - Or Use /help")
        self.assertIsNone(header.view)
        commands = messages[ordered[-1][2]]
        self.assertEqual(commands.embed.to_dict(), guide.build_commands_embed().to_dict())
        self.assertIsNone(commands.view)
        for row, letter in zip(ordered[1:-1], letters):
            message = messages[row[2]]
            self.assertNotIn(f"(Card {letter})", message.embed.title)
            self.assertIn(f"(Card {letter})\nPage ", message.embed.footer.text)
            self.assertTrue(message.view.is_persistent())
        self.assertFalse(any(row[0].startswith("directory:slot:") for row in stored))

    async def test_guide_cards_surround_systems_and_repeat_posts_edit_same_messages(self):
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            counts = await bot.refresh_dashboard_for_guild(100)
            self.assertEqual(counts["created"], 3)
            self.assert_directory_order(messages, ["A"])
            ids = set(messages)
            counts = await bot.refresh_dashboard_for_guild(100)
        self.assertEqual((counts["created"], counts["updated"], counts["unchanged"]), (0, 0, 3))
        self.assertEqual(set(messages), ids)
        self.assertEqual(channel.send.await_count, 3)
        self.assertTrue(all(message.edit.await_count == 0 for message in messages.values()))

    async def test_refresh_edits_only_the_changed_card_and_skips_current_guides(self):
        db.add_system(100, "Second")
        db.add_trigger(100, "A", "Original", "Member")
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            db.edit_trigger(100, "A1", trigger="Changed")
            counts = await bot.refresh_dashboard_for_guild(100)
        self.assertEqual((counts["updated"], counts["unchanged"], counts["created"]), (1, 3, 0))
        edited = [message.id for message in messages.values() if message.edit.await_count]
        self.assertEqual(edited, [db.get_dashboard_message(100, db.page_key("A"))[1]])
        self.assert_directory_order(messages, ["A", "B"])

    async def test_server_metadata_does_not_force_duplicate_edits_and_handlers_are_restored(self):
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            message = messages[db.get_dashboard_message(100, db.page_key("A"))[1]]
            payload = message.embeds[0].to_dict()
            payload["flags"] = 0
            payload["type"] = "rich"
            message.embeds = [discord.Embed.from_dict(payload)]
            for row in message.components:
                row["id"] = 10
                for index, component in enumerate(row["components"]):
                    component["id"] = index + 20
                    component.pop("disabled", None)
            with patch.object(bot.client, "add_view") as register:
                status = await bot.refresh_dashboard_message(100, "A")
        self.assertEqual(status, "unchanged")
        message.edit.assert_not_awaited()
        self.assertEqual(register.call_args.kwargs["message_id"], message.id)
        self.assertTrue(register.call_args.args[0].is_persistent())

    async def test_refresh_repairs_missing_buttons_even_when_the_embed_matches(self):
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            message = messages[db.get_dashboard_message(100, db.page_key("A"))[1]]
            message.components = []
            status = await bot.refresh_dashboard_message(100, "A")
        self.assertEqual(status, "updated")
        message.edit.assert_awaited_once()
        self.assertTrue(message.view.is_persistent())

    async def test_existing_directory_is_reused_in_order_without_changing_references(self):
        self.add_rows(3)
        db.add_system(100, "Second")
        db.add_trigger(100, "B", "Other trigger", "Other member")
        channel, messages, seed = self.directory_channel()
        seed(db.page_key("A"), 100)
        seed(db.page_key("B"), 200)
        before = dict(db.get_trigger(100, "A1"))
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            counts = await bot.refresh_dashboard_for_guild(100)
        self.assertEqual((counts["created"], counts["updated"]), (2, 2))
        self.assertEqual(sorted(messages), [100, 200, 300, 400])
        self.assert_directory_order(messages, ["A", "B"])
        self.assertEqual(dict(db.get_trigger(100, "A1")), before)
        self.assertEqual(db.get_trigger(100, "B1")["trigger"], "Other trigger")

    async def test_adding_a_system_moves_the_command_guide_to_the_end(self):
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            original_a = tuple(db.get_dashboard_message(100, db.page_key("A")))
            db.add_system(100, "Second", "🌙")
            counts = await bot.refresh_dashboard_for_guild(100)
        self.assertEqual(counts["created"], 1)
        self.assertEqual(tuple(db.get_dashboard_message(100, db.page_key("A"))), original_a)
        self.assert_directory_order(messages, ["A", "B"])

    async def test_missing_guide_is_repaired_without_duplicate_system_cards(self):
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            header_id = db.get_dashboard_message(100, guide.HEADER_KEY)[1]
            del messages[header_id]
            counts = await bot.refresh_dashboard_for_guild(100)
        self.assertEqual(counts["created"], 1)
        self.assertEqual(len(messages), 3)
        self.assert_directory_order(messages, ["A"])

    async def test_interrupted_reordering_recovers_saved_slots_without_duplicates(self):
        db.add_system(100, "Second")
        channel, messages, seed = self.directory_channel()
        seed(db.page_key("A"), 100)
        seed(db.page_key("B"), 200)
        original_send = channel.send.side_effect
        calls = 0

        async def fail_second_send(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise discord.HTTPException(SimpleNamespace(status=500, reason="Server Error"), "Try again")
            return await original_send(**kwargs)

        channel.send.side_effect = fail_second_send
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            with self.assertRaises(discord.HTTPException):
                await bot.refresh_dashboard_for_guild(100)
            self.assertEqual(len(messages), 3)
            channel.send.side_effect = original_send
            await bot.refresh_dashboard_for_guild(100)
        self.assertEqual(len(messages), 4)
        self.assert_directory_order(messages, ["A", "B"])

    async def test_help_lists_current_commands_and_emoji_inputs_are_free_text(self):
        self.assertIsNone(bot.tree.get_command("trigger"))
        self.assertIsNone(bot.tree.get_command("card_layout"))
        self.assertEqual({command.name for command in bot.tree.get_commands()}, {name for name, *_ in guide.COMMANDS})
        for command in (bot.add_system, bot.rename_system):
            parameter = next(parameter for parameter in command.parameters if parameter.name == "emoji")
            self.assertFalse(parameter.required)
            self.assertFalse(parameter.choices)
            self.assertEqual(parameter.type, discord.AppCommandOptionType.string)
        interaction = self.interaction()
        await bot.help_command.callback(interaction)
        payload = interaction.response.send_message.call_args.kwargs
        self.assertTrue(payload["ephemeral"])
        self.assertEqual(payload["embed"].to_dict(), guide.build_commands_embed().to_dict())
        self.assertLessEqual(cards.text_length(payload["embed"].description), 4096)

    async def test_card_edit_form_updates_only_its_system_and_preserves_entries(self):
        db.add_trigger(100, "A", "Keep this entry", "Member")
        db.add_system(100, "Second", "🌙")
        interaction = self.interaction()
        await bot.edit_card.callback(interaction, "A")
        modal = interaction.response.send_modal.call_args.args[0]
        self.assertEqual(modal.title, "Edit Card A")
        self.assertEqual(modal.name_input.default, "First System")
        self.assertEqual(modal.emoji_input.default, "🖥️")
        with patch.object(modal, "name_input", SimpleNamespace(value="Renamed Card")), patch.object(modal, "emoji_input", SimpleNamespace(value="👩🏽‍💻")), patch.object(bot, "refresh_dashboard_for_guild", AsyncMock(return_value={"missing": 0})) as refresh:
            await modal.on_submit(self.interaction())
        self.assertEqual(db.get_system(100, "A")["name"], "Renamed Card")
        self.assertEqual(db.get_system(100, "A")["emoji"], "👩🏽‍💻")
        self.assertEqual(db.get_system(100, "B")["name"], "Second")
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Keep this entry")
        refresh.assert_awaited_once_with(100)

    async def test_card_edit_form_rejects_other_users_servers_and_removed_permissions(self):
        modal = bot.CardEditModal(100, 7, db.get_system(100, "A"))
        for user_id, guild_id, permitted in [(8, 100, True), (7, 200, True), (7, 100, False)]:
            interaction = self.interaction(user_id=user_id)
            interaction.guild_id = guild_id
            interaction.permissions.manage_guild = permitted
            self.assertFalse(await modal.interaction_check(interaction))
            self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])
        self.assertTrue(await modal.interaction_check(self.interaction()))

    async def test_old_card_edit_form_cannot_overwrite_a_later_edit(self):
        modal = bot.CardEditModal(100, 7, db.get_system(100, "A"))
        db.rename_system(100, "A", name="Changed elsewhere")
        interaction = self.interaction()
        with patch.object(modal, "name_input", SimpleNamespace(value="Stale name")), patch.object(modal, "emoji_input", SimpleNamespace(value="🌸")), patch.object(bot, "refresh_dashboard_for_guild", AsyncMock()) as refresh:
            await modal.on_submit(interaction)
        self.assertEqual(db.get_system(100, "A")["name"], "Changed elsewhere")
        self.assertIn("changed after you opened", interaction.followup.send.call_args.args[0])
        refresh.assert_not_awaited()

    async def test_clear_request_is_ephemeral_and_does_not_change_anything(self):
        self.add_rows(3)
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
        before = db.directory_snapshot(100)
        interaction = self.interaction()
        with patch.object(bot, "delete_directory_posts", AsyncMock()) as remove:
            await bot.clear_directory.callback(interaction)
        self.assertEqual(db.directory_snapshot(100), before)
        self.assertEqual(len(messages), 3)
        remove.assert_not_awaited()
        challenge = bot.pending_clears[(100, 7)]
        self.assertTrue(challenge.code.startswith("CLEAR-"))
        self.assertTrue(interaction.followup.send.call_args.kwargs["ephemeral"])
        self.assertIn(challenge.code, interaction.followup.send.call_args.args[0])
        self.assertIn("cannot be undone", interaction.followup.send.call_args.args[0])

    async def test_bad_missing_expired_and_other_user_codes_never_delete_data(self):
        db.add_trigger(100, "A", "Original", "Member")
        with patch.object(bot, "delete_directory_posts", AsyncMock()) as remove:
            await bot.clear_directory.callback(self.interaction(), "NO-CODE")
            await bot.clear_directory.callback(self.interaction())
            challenge = bot.pending_clears[(100, 7)]
            for code in ("WRONG", "❌", challenge.code.lower()):
                await bot.clear_directory.callback(self.interaction(), code)
            await bot.clear_directory.callback(self.interaction(user_id=8), challenge.code)
            other_server = self.interaction()
            other_server.guild_id = 200
            await bot.clear_directory.callback(other_server, challenge.code)
            with patch.object(bot.time, "monotonic", return_value=challenge.expires + 1):
                await bot.clear_directory.callback(self.interaction(), challenge.code)
        remove.assert_not_awaited()
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Original")
        self.assertNotIn((100, 7), bot.pending_clears)

    async def test_clear_refuses_a_directory_changed_since_the_code_was_issued(self):
        await bot.clear_directory.callback(self.interaction())
        code = bot.pending_clears[(100, 7)].code
        db.add_trigger(100, "A", "Added after confirmation", "Member")
        interaction = self.interaction()
        with patch.object(bot, "delete_directory_posts", AsyncMock()) as remove:
            await bot.clear_directory.callback(interaction, code)
        remove.assert_not_awaited()
        self.assertIn("changed since", interaction.followup.send.call_args.args[0])
        self.assertEqual(len(db.get_triggers(100, "A")), 1)

    async def test_confirmed_clear_resets_only_the_selected_guild_and_stays_cleared(self):
        self.add_rows(3)
        db.add_system(200, "Other server")
        db.add_trigger(200, "A", "Keep other server", "Member")
        db.set_dashboard_channel(200, 888)
        db.set_dashboard_message(200, db.page_key("A"), 888, 777)
        db.set_page(100, db.page_key("A"), 3)
        channel, messages, seed = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            # Unrelated messages are never fetched or deleted by the clear.
            unrelated = SimpleNamespace(id=9999)
            messages[unrelated.id] = unrelated
            await bot.clear_directory.callback(self.interaction())
            code = bot.pending_clears[(100, 7)].code
            await bot.clear_directory.callback(self.interaction(), code)
            self.assertEqual(set(messages), {9999})
            self.assertEqual(db.get_systems(100), [])
            self.assertEqual(db.get_dashboard_messages(100), [])
            self.assertIsNone(db.get_dashboard_channel(100))
            self.assertEqual(db.get_page(100, db.page_key("A")), 0)
            with self.assertRaisesRegex(ValueError, "nothing to undo"):
                db.undo_last_action(100)
            send_count = channel.send.await_count
            await bot.refresh_dashboard_for_guild(100)
            self.assertEqual(channel.send.await_count, send_count)
            await bot.clear_directory.callback(self.interaction(), code)
            self.assertEqual(set(messages), {9999})
        self.assertEqual(db.get_trigger(200, "A1")["trigger"], "Keep other server")
        self.assertEqual(tuple(db.get_dashboard_message(200, db.page_key("A"))), (888, 777))
        # Card letters start again, while internal IDs remain monotonic so old
        # forms cannot target a newly created record after a reset.
        db.add_system(100, "Fresh")
        self.assertEqual(db.add_trigger(100, "A", "Fresh entry", "Member"), "A1")

    async def test_clear_preflights_permissions_and_preserves_data_on_failure(self):
        db.add_trigger(100, "A", "Keep on failure", "Member")
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            await bot.clear_directory.callback(self.interaction())
            code = bot.pending_clears[(100, 7)].code
            forbidden = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "No access")
            channel.fetch_message.side_effect = forbidden
            with self.assertLogs("system_trigger", level="ERROR"):
                await bot.clear_directory.callback(self.interaction(), code)
        self.assertEqual(len(messages), 3)
        self.assertTrue(all(message.delete.await_count == 0 for message in messages.values()))
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Keep on failure")

    async def test_partial_delete_failure_keeps_data_and_refresh_can_restore_cards(self):
        db.add_trigger(100, "A", "Keep on failure", "Member")
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            await bot.clear_directory.callback(self.interaction())
            code = bot.pending_clears[(100, 7)].code
            second = messages[db.get_dashboard_messages(100)[1][2]]
            second.delete.side_effect = discord.HTTPException(SimpleNamespace(status=500, reason="Error"), "Failed")
            with self.assertLogs("system_trigger", level="ERROR"):
                await bot.clear_directory.callback(self.interaction(), code)
            self.assertEqual(len(messages), 2)
            self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Keep on failure")
            await bot.refresh_dashboard_for_guild(100)
        self.assertEqual(len(messages), 3)
        self.assert_directory_order(messages, ["A"])

    async def test_clear_refuses_registered_messages_owned_by_another_user(self):
        channel, messages, _ = self.directory_channel()
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            await bot.refresh_dashboard_for_guild(100)
            await bot.clear_directory.callback(self.interaction())
            code = bot.pending_clears[(100, 7)].code
            messages[sorted(messages)[0]].author = SimpleNamespace(id=111)
            with patch.object(bot.client._connection, "user", SimpleNamespace(id=999)), self.assertLogs("system_trigger", level="ERROR"):
                await bot.clear_directory.callback(self.interaction(), code)
        self.assertEqual(len(messages), 3)
        self.assertTrue(all(message.delete.await_count == 0 for message in messages.values()))
        self.assertEqual(len(db.get_systems(100)), 1)

    async def test_clear_and_card_edit_require_manage_server_permission(self):
        interaction = self.interaction()
        interaction.permissions.manage_guild = False
        for command in (bot.clear_directory, bot.edit_card):
            self.assertTrue(command.default_permissions.manage_guild)
            with self.assertRaises(discord.app_commands.MissingPermissions):
                await command.checks[0](interaction)

    async def test_old_card_form_cannot_edit_a_new_system_after_full_clear(self):
        modal = bot.CardEditModal(100, 7, db.get_system(100, "A"))
        snapshot = db.directory_snapshot(100)
        db.clear_directory(100, expected_revision=snapshot["revision"])
        db.add_system(100, "Fresh system")
        interaction = self.interaction()
        with patch.object(modal, "name_input", SimpleNamespace(value="Old form name")), patch.object(modal, "emoji_input", SimpleNamespace(value="🌙")), patch.object(bot, "refresh_dashboard_for_guild", AsyncMock()) as refresh:
            await modal.on_submit(interaction)
        self.assertEqual(db.get_system(100, "A")["name"], "Fresh system")
        refresh.assert_not_awaited()

    async def test_system_command_accepts_a_phone_emoji_without_changing_the_name(self):
        interaction = self.interaction()
        with patch.object(bot, "refresh_dashboard_for_guild", AsyncMock(return_value={"missing": 0})):
            await bot.add_system.callback(interaction, "Phone emoji", "👩🏽‍💻")
            await bot.rename_system.callback(self.interaction(), "B", emoji="🇨🇦")
        system = db.get_system(100, "B")
        self.assertEqual((system["name"], system["emoji"]), ("Phone emoji", "🇨🇦"))

    async def test_existing_message_is_edited_without_reposting(self):
        self.add_rows(2)
        db.set_dashboard_channel(100, 333)
        db.set_dashboard_message(100, db.page_key("A"), 333, 555)
        message = SimpleNamespace(edit=AsyncMock())
        channel = SimpleNamespace(fetch_message=AsyncMock(return_value=message), send=AsyncMock())
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            result = await bot.refresh_dashboard_message(100, "A", True)
        self.assertEqual(result, "updated")
        message.edit.assert_awaited_once()
        channel.send.assert_not_awaited()
        self.assertTrue(message.edit.call_args.kwargs["view"].is_persistent())
        self.assertEqual(tuple(db.get_dashboard_message(100, db.page_key("A"))), (333, 555))

    async def test_repeated_publish_creates_only_one_card(self):
        db.set_dashboard_channel(100, 333)
        message = SimpleNamespace(id=555, edit=AsyncMock())
        channel = SimpleNamespace(id=333, guild=SimpleNamespace(id=100), fetch_message=AsyncMock(return_value=message), send=AsyncMock(return_value=message))
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            self.assertEqual(await bot.refresh_dashboard_message(100, "A", True), "created")
            self.assertEqual(await bot.refresh_dashboard_message(100, "A", True), "updated")
        channel.send.assert_awaited_once()
        message.edit.assert_awaited_once()

    async def test_deleted_message_is_recreated_and_new_id_saved(self):
        db.set_dashboard_channel(100, 333)
        db.set_dashboard_message(100, db.page_key("A"), 333, 444)
        not_found = discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Deleted")
        channel = SimpleNamespace(id=333, guild=SimpleNamespace(id=100), fetch_message=AsyncMock(side_effect=not_found), send=AsyncMock(return_value=SimpleNamespace(id=666)))
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            self.assertEqual(await bot.refresh_dashboard_message(100, "A", True), "created")
        self.assertEqual(tuple(db.get_dashboard_message(100, db.page_key("A"))), (333, 666))

    async def test_forbidden_fetch_never_creates_duplicate(self):
        db.set_dashboard_message(100, db.page_key("A"), 333, 444)
        forbidden = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "No access")
        channel = SimpleNamespace(fetch_message=AsyncMock(side_effect=forbidden), send=AsyncMock())
        with patch.object(bot, "get_channel", AsyncMock(return_value=channel)), self.assertRaises(discord.Forbidden):
            await bot.refresh_dashboard_message(100, "A", True)
        channel.send.assert_not_awaited()

    async def test_public_pagination_saves_page_then_updates_existing_card(self):
        self.add_rows(10)
        db.set_dashboard_message(100, db.page_key("A"), 333, 555)
        view = bot.DashboardPageView(100, "A")
        interaction = self.interaction()
        with patch.object(bot, "refresh_dashboard_message", AsyncMock()) as refresh:
            await view.children[1].callback(interaction)
        self.assertEqual(db.get_page(100, db.page_key("A")), 1)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True)
        refresh.assert_awaited_once_with(100, "A")

    async def test_public_row_pagination_uses_variable_page_sizes_and_edits_saved_message(self):
        for index in range(25):
            db.add_trigger(100, "A", "Long trigger " * 20, "Long member " * 20, "Long subsystem " * 20)
        db.set_dashboard_message(100, db.page_key("A"), 333, 555)
        message = SimpleNamespace(edit=AsyncMock())
        channel = SimpleNamespace(fetch_message=AsyncMock(return_value=message), send=AsyncMock())
        view = bot.DashboardPageView(100, "A")
        with patch.object(bot, "settings", replace(bot.settings, entries_per_page=40, card_layout="rows")), patch.object(bot, "get_channel", AsyncMock(return_value=channel)):
            _, first = bot.system_card(100, "A", 0)
            self.assertLess(len(first.rows), 40)
            await view.children[1].callback(self.interaction())
            second = message.edit.call_args.kwargs["embed"]
            self.assertEqual(db.get_page(100, db.page_key("A")), 1)
            self.assertIn(f"`A{len(first.rows) + 1}`", second.description)
            self.assertIn("Page 2 of", second.footer.text)
            self.assertEqual(second.fields, [])
        channel.send.assert_not_awaited()
        self.assertEqual(tuple(db.get_dashboard_message(100, db.page_key("A"))), (333, 555))

    async def test_private_pagination_does_not_change_public_page(self):
        self.add_rows(10)
        view = bot.DashboardPageView(100, "A", owner_id=7)
        interaction = self.interaction()
        await view.children[1].callback(interaction)
        self.assertEqual(view.private_page, 1)
        self.assertEqual(db.get_page(100, db.page_key("A")), 0)
        interaction.response.edit_message.assert_awaited_once()
        self.assertTrue(interaction.response.edit_message.call_args.kwargs["embed"].fields[0].value.startswith("`A9` · "))

    async def test_private_command_reply_is_ephemeral(self):
        interaction = self.interaction()
        await bot.directory.callback(interaction, "A")
        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])
        self.assertEqual(interaction.response.send_message.call_args.kwargs["view"].owner_id, 7)

    async def test_mutation_reply_is_ephemeral_and_updates_cards(self):
        interaction = self.interaction()
        with patch.object(bot, "refresh_dashboard_for_guild", AsyncMock(return_value={"missing": 0})) as refresh:
            await bot.add_trigger.callback(interaction, "A", "Test", "Member")
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Test")
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        interaction.followup.send.assert_awaited_once_with("Added trigger A1.", ephemeral=True)
        refresh.assert_awaited_once_with(100)

    async def test_private_card_rejects_other_user(self):
        view = bot.DashboardPageView(100, "A", owner_id=7)
        interaction = self.interaction(user_id=8)
        await view.children[1].callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])
        interaction.response.edit_message.assert_not_awaited()

    async def test_edit_command_requires_only_the_reference_and_prefills_a_separate_form(self):
        db.add_trigger(100, "A", "Original trigger", "Original member", "Original subsystem")
        interaction = self.interaction()
        await bot.edit_trigger.callback(interaction, "a1")
        modal = interaction.response.send_modal.call_args.args[0]
        self.assertEqual(modal.title, "Edit entry A1")
        self.assertEqual(modal.trigger_input.default, "Original trigger")
        self.assertEqual(modal.member_input.default, "Original member")
        self.assertEqual(modal.subsystem_input.default, "Original subsystem")
        self.assertEqual(len(modal.children), 3)
        self.assertEqual([p.name for p in bot.edit_trigger.parameters if p.required], ["reference"])
        # Opening and cancelling the form must not edit stored data.
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Original trigger")

    async def test_form_submission_saves_data_preserves_id_and_refreshes_cards_privately(self):
        db.add_trigger(100, "A", "Original", "Member", "Sub")
        modal = bot.TriggerEditModal(100, 7, db.get_trigger(100, "A1"))
        interaction = self.interaction()
        with patch.object(modal, "trigger_input", SimpleNamespace(value="Edited trigger")), patch.object(modal, "member_input", SimpleNamespace(value="Edited member")), patch.object(modal, "subsystem_input", SimpleNamespace(value="")), patch.object(bot, "refresh_dashboard_for_guild", AsyncMock(return_value={"missing": 0})) as refresh:
            await modal.on_submit(interaction)
        row = db.get_trigger(100, "A1")
        self.assertEqual((row["trigger"], row["member"], row["subsystem"]), ("Edited trigger", "Edited member", None))
        interaction.followup.send.assert_awaited_once_with("Updated A1.", ephemeral=True)
        refresh.assert_awaited_once_with(100)
        db.undo_last_action(100)
        self.assertEqual(db.get_trigger(100, "A1")["trigger"], "Original")

    async def test_edit_form_rechecks_permissions_owner_and_server(self):
        db.add_trigger(100, "A", "Original", "Member")
        modal = bot.TriggerEditModal(100, 7, db.get_trigger(100, "A1"))
        for user_id, guild_id, permitted in [(8, 100, True), (7, 200, True), (7, 100, False)]:
            interaction = self.interaction(user_id=user_id)
            interaction.guild_id = guild_id
            interaction.permissions.manage_guild = permitted
            self.assertFalse(await modal.interaction_check(interaction))
            self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])
        self.assertTrue(await modal.interaction_check(self.interaction()))

    async def test_direct_edit_with_reference_and_a_changed_field_still_works(self):
        db.add_trigger(100, "A", "Original", "Member", "Sub")
        interaction = self.interaction()
        with patch.object(bot, "refresh_dashboard_for_guild", AsyncMock(return_value={"missing": 0})):
            await bot.edit_trigger.callback(interaction, "A1", member="New member")
        row = db.get_trigger(100, "A1")
        self.assertEqual((row["trigger"], row["member"], row["subsystem"]), ("Original", "New member", "Sub"))
        interaction.response.send_modal.assert_not_awaited()

    async def test_stale_public_card_is_rejected(self):
        db.set_dashboard_message(100, db.page_key("A"), 333, 444)
        view = bot.DashboardPageView(100, "A")
        interaction = self.interaction(message_id=555)
        await view.children[1].callback(interaction)
        interaction.response.send_message.assert_awaited_once()
        self.assertEqual(db.get_page(100, db.page_key("A")), 0)

    async def test_restart_registers_persistent_buttons_from_saved_messages(self):
        db.set_dashboard_message(100, db.page_key("A"), 333, 444)
        with patch.object(bot.client, "add_view") as add_view, patch.object(bot.tree, "sync", AsyncMock()), patch.object(bot.tree, "copy_global_to"):
            await bot.client.setup_hook()
        view = add_view.call_args.args[0]
        self.assertTrue(view.is_persistent())
        self.assertEqual(add_view.call_args.kwargs["message_id"], 444)
        self.assertEqual([button.label for button in view.children], ["Previous", "Next"])
        self.assertEqual([button.custom_id for button in view.children], ["system_trigger:100:A:prev", "system_trigger:100:A:next"])


class SettingsCase(unittest.TestCase):
    def test_movie_night_env_is_not_used(self):
        with patch.dict("os.environ", {"MOVIE_NIGHT_BOT_TOKEN": "original-token", "MOVIE_NIGHT_DATABASE_PATH": "original.db"}, clear=True), patch.object(settings, "load_local_env"):
            loaded = settings.load_settings()
        self.assertEqual(loaded.token, "")
        self.assertEqual(loaded.database_path, settings.PROJECT_ROOT / "database" / "system_trigger.db")

    def test_original_source_database_path_is_rejected(self):
        with patch.dict("os.environ", {"SYSTEM_TRIGGER_DATABASE_PATH": str(settings.SOURCE_ROOT / "database" / "movie_night.db")}), patch.object(settings, "load_local_env"), self.assertRaises(ValueError):
            settings.load_settings()

    def test_bad_page_size_and_layout_are_rejected(self):
        for variables in ({"SYSTEM_TRIGGER_ENTRIES_PER_PAGE": "0"}, {"SYSTEM_TRIGGER_ENTRIES_PER_PAGE": "41"}, {"SYSTEM_TRIGGER_CARD_LAYOUT": "stacked"}):
            with self.subTest(variables=variables), patch.dict("os.environ", variables, clear=True), patch.object(settings, "load_local_env"), self.assertRaises(ValueError):
                settings.load_settings()

    def test_rows_and_forty_entries_are_the_project_defaults(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(settings, "load_local_env"):
            configured = settings.load_settings()
        self.assertEqual((configured.card_layout, configured.entries_per_page), ("rows", 40))

    def test_paths_do_not_depend_on_launch_directory(self):
        with TemporaryDirectory() as folder, patch.object(Path, "cwd", return_value=Path(folder)), patch.object(settings, "load_local_env"), patch.dict("os.environ", {}, clear=True):
            self.assertTrue(settings.load_settings().database_path.is_relative_to(settings.PROJECT_ROOT))


if __name__ == "__main__":
    unittest.main()
