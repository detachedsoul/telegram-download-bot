import asyncio
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.bot import BatchBot
from app.config import Config
from app.core import Item


class LaptopDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.data_tmp = tempfile.TemporaryDirectory()
        self.downloads_tmp = tempfile.TemporaryDirectory()
        config = Config(123, "test-api-hash", "", Path(self.data_tmp.name),
                        10 * 1024**2, 1024**2, 100, 1000, 24,
                        local_download_dir=Path(self.downloads_tmp.name))
        self.app = BatchBot(config)
        self.app.owner = 12345
        self.app.control_bot_id = 999
        self.original_user, self.original_bot = self.app.user, self.app.bot
        self.app.bot = AsyncMock()
        self.app.bot.send_message = AsyncMock()
        self.app.bot.send_file = AsyncMock()

        self.blobs = {1: b"first-file-bytes", 2: b"second-file-data!"}
        self.stream_override = {}
        self.protected_ids = set()
        self.download_calls = []
        self.app.state["source"] = {"id": -100123, "title": "Lessons", "kind": "chat"}
        self.app.state["items"] = [
            Item(1, "one.pdf", len(self.blobs[1]), "2026-12-11", "document:101").to_dict(),
            Item(2, "two.pdf", len(self.blobs[2]), "2026-12-11", "document:102").to_dict(),
        ]
        outer = self

        async def get_entity(source_id):
            return SimpleNamespace(noforwards=False)

        async def get_messages(entity, ids, **kwargs):
            def build(mid):
                blob = outer.blobs.get(mid)
                if blob is None:
                    return None
                return SimpleNamespace(id=mid, file=SimpleNamespace(size=len(blob)),
                                       document=SimpleNamespace(id=100 + mid),
                                       media=f"media-{mid}", noforwards=mid in outer.protected_ids)
            if isinstance(ids, (list, tuple, set)):
                return [build(mid) for mid in ids]
            return build(ids)

        class Download:
            def __init__(self, payload, offset):
                self.payload = payload[offset:]

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def __aiter__(self):
                async def chunks():
                    step = 4
                    for index in range(0, len(self.payload), step):
                        yield self.payload[index:index + step]
                return chunks()

        def iter_download(media, offset=0, **kwargs):
            outer.download_calls.append((media, offset))
            payload = outer.stream_override.get(media, outer.blobs.get(int(str(media).split("-")[-1]), b""))
            return Download(payload, offset)

        self.app.user = SimpleNamespace(get_entity=AsyncMock(side_effect=get_entity),
                                        get_messages=AsyncMock(side_effect=get_messages),
                                        iter_download=iter_download)

    async def asyncTearDown(self):
        self.app.ledger.close()
        self.original_user.session.close()
        self.original_bot.session.close()
        self.data_tmp.cleanup()
        self.downloads_tmp.cleanup()

    def event(self, text, owner=12345):
        return SimpleNamespace(is_private=True, sender_id=owner, raw_text=text)

    @property
    def dl_dir(self):
        return Path(self.downloads_tmp.name).resolve()

    async def use_laptop(self, zip_enabled=True):
        await self.app.command(self.event("/delivery laptop"))
        await self.app.command(self.event(f"/zip {'on' if zip_enabled else 'off'}"))

    async def test_wifi_remains_default_and_no_media_dir_created_for_other_modes(self):
        fresh_dir = Path(self.data_tmp.name) / "other-data"
        fresh_dir.mkdir()
        fresh = BatchBot(Config(1, "h", "", fresh_dir, 1024**2, 1024**2, 10, 10, 24))
        try:
            self.assertEqual(fresh.state["delivery"], "wifi")
        finally:
            fresh.ledger.close()
            fresh.user.session.close()
            fresh.bot.session.close()
        unused = self.dl_dir / "not-for-streaming-modes"
        object.__setattr__(self.app.cfg, "local_download_dir", unused)
        for mode in ("wifi", "telegram"):
            self.app.state["delivery"] = mode
            self.app.state["zip"] = True
            self.app.preflight()
        self.assertFalse(unused.exists())
        self.assertEqual(list(self.app.work_root.iterdir()), [])

    async def test_laptop_zip_saved_and_verified_without_telegram_upload(self):
        await self.use_laptop(zip_enabled=True)
        self.app.bot.reset_mock()
        await self.app.deliver()
        files = list(self.dl_dir.iterdir())
        self.assertEqual(len(files), 1)
        archive_path = files[0]
        self.assertEqual(archive_path.name, "Lessons_1-2.zip")
        self.assertFalse(list(self.dl_dir.glob("*.part")))
        self.assertFalse(list(self.dl_dir.glob(".*.part")))
        with zipfile.ZipFile(archive_path) as archive:
            self.assertEqual(archive.namelist(), ["Lessons_001_one.pdf", "Lessons_002_two.pdf"])
            self.assertEqual(archive.read("Lessons_001_one.pdf"), self.blobs[1])
            self.assertEqual(archive.read("Lessons_002_two.pdf"), self.blobs[2])
            self.assertIsNone(archive.testzip())
        self.app.bot.send_file.assert_not_awaited()
        self.app.bot.assert_not_awaited()  # bot client never uploads SaveFilePart calls
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)
        self.assertEqual(self.app.pending_count(), 0)
        self.assertEqual(list(self.app.work_root.iterdir()), [])

    async def test_laptop_separate_files_support_planned_names_and_zero_byte_files(self):
        self.app.state["items"].append(Item(3, "empty.txt", 0, "2026-12-11", "document:103").to_dict())
        self.blobs[3] = b""
        await self.use_laptop(zip_enabled=False)
        await self.app.command(self.event("/rename 2 My Notes.pdf"))
        await self.app.deliver()
        names = sorted(p.name for p in self.dl_dir.iterdir())
        self.assertEqual(names, ["Lessons_001_one.pdf", "Lessons_003_empty.txt", "My Notes.pdf"])
        self.assertEqual((self.dl_dir / "Lessons_001_one.pdf").read_bytes(), self.blobs[1])
        self.assertEqual((self.dl_dir / "My Notes.pdf").read_bytes(), self.blobs[2])
        self.assertEqual((self.dl_dir / "Lessons_003_empty.txt").read_bytes(), b"")
        self.assertEqual(self.app.ledger.count(self.app.owner), 3)
        self.assertIn("Lessons_003_empty.txt", self.app.bot.send_message.call_args_list[-1].args[1])

    async def test_saved_files_survive_clear_purgetemp_and_keep_hours_cleanup(self):
        await self.use_laptop(zip_enabled=False)
        await self.app.deliver()
        saved = {p.name: p.read_bytes() for p in self.dl_dir.iterdir()}
        self.assertEqual(len(saved), 2)
        # Age files beyond KEEP_HOURS and try every cleanup path.
        for path in self.dl_dir.iterdir():
            old = 1
            os.utime(path, (old, old))
        self.app.cleanup_expired()
        await self.app.command(self.event("/purgetemp"))
        await self.app.command(self.event("/clear"))
        after = {p.name: p.read_bytes() for p in self.dl_dir.iterdir()}
        self.assertEqual(after, saved)
        self.assertEqual(len(self.app.state["items"]), 0)  # /clear cleared queue, not saved files

    async def test_existing_files_are_never_overwritten(self):
        archive_name = "Lessons_1-2.zip"
        existing = self.dl_dir / archive_name
        existing.write_bytes(b"DO NOT TOUCH")
        await self.use_laptop(zip_enabled=True)
        await self.app.command(self.event("/skipdone off"))
        await self.app.deliver()
        await self.app.deliver()
        self.assertEqual(existing.read_bytes(), b"DO NOT TOUCH")
        others = sorted(p.name for p in self.dl_dir.glob("*.zip") if p != existing)
        self.assertEqual(others, ["Lessons_1-2 (2).zip", "Lessons_1-2 (3).zip"])
        for name in others:
            with zipfile.ZipFile(self.dl_dir / name) as archive:
                self.assertIsNone(archive.testzip())

        single_existing = self.dl_dir / "Lessons_001_one.pdf"
        single_existing.write_bytes(b"ORIGINAL")
        await self.app.command(self.event("/zip off"))
        await self.app.deliver()
        self.assertEqual(single_existing.read_bytes(), b"ORIGINAL")
        self.assertTrue((self.dl_dir / "Lessons_001_one (2).pdf").exists())

    async def test_zip_failure_removes_part_and_records_no_receipts(self):
        self.stream_override["media-2"] = b"xy"  # Short read for a 16-byte item.
        await self.use_laptop(zip_enabled=True)
        with self.assertRaisesRegex(ValueError, "Laptop download stopped"):
            await self.app.deliver()
        self.assertEqual(list(self.dl_dir.iterdir()), [])
        self.assertEqual(self.app.ledger.count(self.app.owner), 0)

    async def test_separate_partial_failure_keeps_finished_item_and_retries_only_pending(self):
        self.stream_override["media-2"] = b"broken"
        await self.use_laptop(zip_enabled=False)
        with self.assertRaisesRegex(ValueError, "Completed item\\(s\\) marked complete before stopping: 1"):
            await self.app.deliver()
        self.assertEqual((self.dl_dir / "Lessons_001_one.pdf").read_bytes(), self.blobs[1])
        self.assertFalse((self.dl_dir / "Lessons_002_two.pdf").exists())
        self.assertEqual(list(self.dl_dir.glob("*.part")), [])
        self.assertEqual(list(self.dl_dir.glob(".*")), [])  # Hidden .part files also cleaned up.
        self.assertEqual(self.app.ledger.count(self.app.owner), 1)

        self.stream_override.clear()
        self.download_calls.clear()
        await self.app.deliver()
        self.assertEqual([call[0] for call in self.download_calls], ["media-2"])
        self.assertEqual((self.dl_dir / "Lessons_002_two.pdf").read_bytes(), self.blobs[2])
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)

    async def test_cancellation_mid_stream_removes_part_files(self):
        calls = 0
        original_progress = self.app.progress

        async def cancel_progress(text, force=False):
            nonlocal calls
            calls += 1
            if calls >= 2:
                raise asyncio.CancelledError()
            await original_progress(text, force)

        self.app.progress = cancel_progress
        await self.use_laptop(zip_enabled=True)
        # Reset counter after setup progress calls above.
        calls = 0
        with self.assertRaises(asyncio.CancelledError):
            await self.app.deliver()
        self.assertEqual(list(self.dl_dir.iterdir()), [])
        self.assertEqual(self.app.ledger.count(self.app.owner), 0)

    async def test_preflight_checks_disk_space_only_for_laptop_mode(self):
        await self.use_laptop(zip_enabled=False)
        needed = len(self.blobs[1]) + len(self.blobs[2])
        with patch("app.bot.shutil.disk_usage", return_value=SimpleNamespace(free=needed - 1)):
            with self.assertRaisesRegex(ValueError, "Laptop download needs"):
                self.app.preflight()
        with patch("app.bot.shutil.disk_usage", return_value=SimpleNamespace(free=needed)):
            self.assertEqual(self.app.preflight(), needed)

        self.app.state["delivery"] = "telegram"
        with patch("app.bot.shutil.disk_usage", side_effect=AssertionError("Streaming modes do not use laptop disk space")):
            self.assertEqual(self.app.preflight(), needed)

    async def test_savedir_sets_quoted_paths_resets_and_blocks_data_dir_and_root(self):
        custom_root = Path(self.downloads_tmp.name) / "My Laptop Downloads"
        quoted = f'"{custom_root}"'
        await self.app.command(self.event(f"/savedir {quoted}"))
        self.assertEqual(self.app.local_dir(), custom_root.resolve())
        self.assertTrue(custom_root.is_dir())
        saved_state = json.loads(self.app.state_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_state["local_dir"], str(custom_root.resolve()))

        await self.app.command(self.event("/delivery laptop"))
        await self.app.command(self.event("/savedir"))
        self.assertIn(str(custom_root.resolve()), self.app.bot.send_message.call_args.args[1])

        for bad in (str(Path(self.data_tmp.name) / "downloads"), str(Path(self.data_tmp.name).anchor)):
            self.app.bot.send_message.reset_mock()
            await self.app.command(self.event(f"/savedir {bad}"))
            self.assertEqual(self.app.local_dir(), custom_root.resolve())
            self.assertTrue(self.app.bot.send_message.await_args_list[-1].args[1].startswith(
                ("Laptop downloads must be saved outside", "Choose a specific folder")))

        await self.app.command(self.event("/savedir default"))
        self.assertIsNone(self.app.state["local_dir"])
        self.assertEqual(self.app.local_dir(), self.dl_dir)

    async def test_savedir_change_invalidates_prior_confirmation(self):
        await self.use_laptop(zip_enabled=True)
        await self.app.offer_save()
        old_revision = self.app.state["revision"]
        new_folder = self.dl_dir / "different-folder"
        await self.app.command(self.event(f"/savedir {new_folder}"))
        event = SimpleNamespace(sender_id=self.app.owner, is_private=True,
                                data=f"run:{old_revision}".encode(), answer=AsyncMock())
        await self.app.callback(event)
        self.assertFalse(self.app.busy())
        self.assertIn("Batch changed", self.app.bot.send_message.call_args.args[1])
        self.assertFalse(new_folder.exists() and list(new_folder.iterdir()))

    async def test_laptop_delivery_outside_data_dir_is_required_even_from_env(self):
        object.__setattr__(self.app.cfg, "local_download_dir", Path(self.data_tmp.name) / "inside-data")
        await self.app.command(self.event("/delivery laptop"))
        self.assertNotEqual(self.app.state["delivery"], "laptop")
        self.assertIn("outside DATA_DIR", self.app.bot.send_message.call_args.args[1])

    async def test_protected_content_and_changed_media_not_written(self):
        await self.use_laptop(zip_enabled=True)
        self.protected_ids.add(2)
        with self.assertRaises(ValueError):
            await self.app.deliver()
        self.assertEqual(list(self.dl_dir.iterdir()), [])
        self.assertEqual(self.app.ledger.count(self.app.owner), 0)

        self.protected_ids.clear()
        self.app.user.get_entity = AsyncMock(return_value=SimpleNamespace(noforwards=True))
        with self.assertRaisesRegex(ValueError, "protects"):
            await self.app.deliver()
        self.assertEqual(list(self.dl_dir.iterdir()), [])

    async def test_confirmation_message_names_destination_folder(self):
        await self.use_laptop(zip_enabled=True)
        await self.app.offer_save()
        message = self.app.bot.send_message.call_args.args[1]
        buttons = self.app.bot.send_message.call_args.kwargs["buttons"]
        self.assertIn(str(self.dl_dir), message)
        self.assertIn("never overwritten", message)
        self.assertEqual(buttons[0][0].text, "Save ZIP to laptop (2 files)")

    async def test_filenames_cannot_escape_target_folder(self):
        self.app.state["items"] = [Item(1, "../../outside.pdf", len(self.blobs[1]), "2026-12-11", "document:101").to_dict()]
        self.app.state["pattern"] = "{stem}{ext}"
        await self.use_laptop(zip_enabled=False)
        await self.app.deliver()
        files = list(self.dl_dir.iterdir())
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].parent.resolve(), self.dl_dir)
        self.assertFalse((self.dl_dir.parent / "outside.pdf").exists())

    async def test_non_owner_cannot_choose_laptop_or_set_savedir(self):
        folder = self.dl_dir / "other-user-folder"
        await self.app.command(self.event("/delivery laptop", owner=99999))
        await self.app.command(self.event(f"/savedir {folder}", owner=99999))
        self.assertEqual(self.app.state["delivery"], "wifi")
        self.assertIsNone(self.app.state["local_dir"])
        self.assertFalse(folder.exists())
        self.app.bot.send_message.assert_not_awaited()

    async def test_large_laptop_zip_streams_to_disk_with_bounded_memory(self):
        import tracemalloc
        from app.streaming import Member, stream_zip, zip_size, PART_SIZE
        total_bytes = 32 * 1024**2
        item = Item(50, "big.bin", total_bytes, "2026-12-11", "document:999")
        members = [Member(item, "big.bin")]

        async def reader(member):
            chunk = b"Q" * PART_SIZE
            remaining = total_bytes
            while remaining > 0:
                part = chunk[:min(remaining, len(chunk))]
                yield part
                remaining -= len(part)

        expected_size = zip_size(members)
        tracemalloc.start()
        try:
            out = await self.app.write_local_file(self.dl_dir, "big-batch.zip",
                                                 stream_zip(members, reader), expected_size)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 8 * 1024**2)
        self.assertEqual(out.stat().st_size, expected_size)
        with zipfile.ZipFile(out) as archive:
            self.assertEqual(archive.namelist(), ["big.bin"])
            self.assertIsNone(archive.testzip())
        self.assertEqual(list(self.dl_dir.glob("*.part")), [])

    def test_config_local_download_dir_env_loading_is_lazy(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "env-chosen" / "files"
            env = {
                "TELEGRAM_API_ID": "12345",
                "TELEGRAM_API_HASH": "hash-value",
                "TELEGRAM_BOT_TOKEN": "token-value",
                "DATA_DIR": str(Path(tmp) / "data"),
                "LOCAL_DOWNLOAD_DIR": str(target),
            }
            with patch("app.config.load_dotenv", return_value=None), patch.dict(os.environ, env, clear=True):
                cfg = Config.load()
            self.assertEqual(cfg.local_download_dir, target.resolve())
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
