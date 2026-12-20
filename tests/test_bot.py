import asyncio
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from app.bot import BatchBot
from app.config import Config
from app.core import Item

class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config = Config(123, "test-api-hash", "", Path(self.tmp.name), 10*1024**2, 1024**2, 100, 1000, 24)
        self.app = BatchBot(config)
        self.app.owner = 12345
        self.original_user, self.original_bot = self.app.user, self.app.bot
        self.app.bot = SimpleNamespace(send_message=AsyncMock(), send_file=AsyncMock())
        self.app.state["source"] = {"id": -100123, "title": "Lessons"}
        self.app.state["items"] = [Item(1, 'one.pdf', 3, '2026-12-11').to_dict(), Item(2, 'two.pdf', 3, '2026-12-11').to_dict()]
        self.app.user = SimpleNamespace(get_entity=AsyncMock(return_value=SimpleNamespace(noforwards=False)),
                                        get_messages=AsyncMock(return_value=SimpleNamespace(file=True, noforwards=False)))
        async def download(message, file, progress_callback):
            Path(file).write_bytes(b'abc')
            await progress_callback(3, 3)
            return file
        self.app.user.download_media = download

    async def asyncTearDown(self):
        self.original_user.session.close()
        self.original_bot.session.close()
        self.tmp.cleanup()

    def event(self, text, owner=12345):
        return SimpleNamespace(is_private=True, sender_id=owner, raw_text=text)

    async def test_zip_delivery_end_to_end_with_mocked_telegram(self):
        captures = []
        async def send(owner, path, **kwargs):
            with zipfile.ZipFile(path) as z:
                captures.append((z.namelist(), [z.read(n) for n in z.namelist()]))
        self.app.bot.send_file.side_effect = send
        await self.app.deliver()
        self.assertEqual(captures, [(['Lessons_001_one.pdf', 'Lessons_002_two.pdf'], [b'abc', b'abc'])])
        self.assertEqual(list(self.app.work_root.iterdir()), [])
        self.assertEqual(len(self.app.state['items']), 2)

    async def test_separate_files_delivery(self):
        self.app.state['zip'] = False
        await self.app.deliver()
        self.assertEqual(self.app.bot.send_file.await_count, 2)

    async def test_unauthorized_user_is_ignored(self):
        await self.app.command(self.event('/clear', owner=999))
        self.assertEqual(len(self.app.state['items']), 2)
        self.app.bot.send_message.assert_not_awaited()

    async def test_individual_rename(self):
        await self.app.command(self.event('/rename 2 New name.pdf'))
        self.assertEqual(self.app.plan(), ['Lessons_001_one.pdf', 'New name.pdf'])

    async def test_bulk_pattern_resets_overrides(self):
        self.app.state['overrides'] = {'1': 'custom.pdf'}
        await self.app.command(self.event('/pattern Course_{n:02d}{ext}'))
        self.assertEqual(self.app.plan(), ['Course_01.pdf', 'Course_02.pdf'])

    async def test_replace(self):
        await self.app.command(self.event('/replace Lessons | Course'))
        self.assertEqual(self.app.plan()[0], 'Course_001_one.pdf')

    async def test_clear_preserves_preferences(self):
        await self.app.command(self.event('/clear'))
        self.assertEqual(self.app.state['items'], [])
        self.assertTrue(self.app.state['zip'])
        self.assertEqual(self.app.state['source']['title'], 'Lessons')

    async def test_protected_source_is_rejected(self):
        self.app.user.get_entity.return_value = SimpleNamespace(noforwards=True)
        with self.assertRaisesRegex(ValueError, 'protects'):
            await self.app.deliver()
        self.app.bot.send_file.assert_not_awaited()

    async def test_oversize_preflight(self):
        self.app.state['items'][0]['size'] = 2*1024**2
        with self.assertRaisesRegex(ValueError, 'MAX_FILE_MB'):
            self.app.preflight()

    async def test_size_mismatch_no_output(self):
        self.app.state['items'][0]['size'] = 12
        with self.assertRaisesRegex(ValueError, 'Size check failed'):
            await self.app.deliver()
        self.app.bot.send_file.assert_not_awaited()

    async def test_zip_partition(self):
        object.__setattr__(self.app.cfg, 'max_file_bytes', 1000)
        folder = Path(self.tmp.name)
        files = [folder / 'a.pdf', folder / 'b.pdf']
        for f in files:
            f.write_bytes(b'x'*500)
        output = await self.app.make_zips(files, folder)
        self.assertEqual(len(output), 2)
        for f in output:
            self.assertLessEqual(f.stat().st_size, 1000)
            with zipfile.ZipFile(f) as z:
                self.assertIsNone(z.testzip())

    async def test_empty_batch_rejected(self):
        self.app.state['items'] = []
        with self.assertRaisesRegex(ValueError, 'No files'):
            self.app.preflight()

    async def test_state_persisted(self):
        self.app.persist()
        import json
        state = json.loads(self.app.state_path.read_text())
        self.assertEqual(state['revision'], 1)
        self.assertEqual(len(state['items']), 2)

    async def test_scan_collects_all_media_without_individual_selection(self):
        from datetime import datetime, timezone
        async def history(entity, **kwargs):
            for n in (3, 2, 1):
                yield SimpleNamespace(id=n, date=datetime(2026, 12, 11, tzinfo=timezone.utc),
                    file=SimpleNamespace(name=f"file{n}.pdf", ext=".pdf", size=3) if n != 2 else None)
        self.app.user.iter_messages = history
        await self.app.scan("1000")
        self.assertEqual([i["message_id"] for i in self.app.state["items"]], [1, 3])

    async def test_date_scan_stops_before_requested_window(self):
        from datetime import datetime, timezone
        seen_options = []
        async def history(entity, **kwargs):
            seen_options.append(kwargs)
            for n, day in ((3, 11), (2, 10), (1, 9)):
                yield SimpleNamespace(id=n, date=datetime(2026, 12, day, tzinfo=timezone.utc),
                    file=SimpleNamespace(name=f"file{n}.pdf", ext=".pdf", size=3))
        self.app.user.iter_messages = history
        await self.app.scan("2026-12-10 2026-12-11")
        self.assertEqual([i["message_id"] for i in self.app.state["items"]], [2, 3])
        self.assertEqual(seen_options[0]["offset_date"].day, 12)

    async def test_scan_file_cap_warns(self):
        from datetime import datetime, timezone
        object.__setattr__(self.app.cfg, 'max_files', 1)
        async def history(entity, **kwargs):
            for n in (3, 2):
                yield SimpleNamespace(id=n, date=datetime.now(timezone.utc),
                    file=SimpleNamespace(name=f"file{n}.pdf", ext=".pdf", size=3))
        self.app.user.iter_messages = history
        await self.app.scan("all")
        self.assertEqual(len(self.app.state["items"]), 1)
        self.assertIn('incomplete', self.app.bot.send_message.call_args.args[1])

    async def test_stale_confirmation_rejected(self):
        event = SimpleNamespace(sender_id=12345, is_private=True, data=b"run:999", answer=AsyncMock())
        await self.app.callback(event)
        self.assertFalse(self.app.busy())
        self.assertIn('Batch changed', self.app.bot.send_message.call_args.args[1])

    async def test_extensionless_output_preserved(self):
        self.app.state['pattern'] = 'File_{n}'
        self.app.state['zip'] = False
        outputs = []
        async def send(owner, path, **kwargs):
            outputs.append(Path(path).name)
        self.app.bot.send_file.side_effect = send
        await self.app.deliver()
        self.assertEqual(outputs, ['File_1', 'File_2'])

    async def test_csv_preview(self):
        await self.app.preview('full')
        data = self.app.bot.send_file.call_args.args[1]
        self.assertIn('Lessons_001_one.pdf', data.getvalue().decode('utf-8-sig'))

if __name__ == '__main__':
    unittest.main()
