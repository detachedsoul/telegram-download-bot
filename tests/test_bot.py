import asyncio
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from app.bot import BatchBot
from app.config import Config
from app.core import Item

class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config = Config(123, "test-api-hash", "", Path(self.tmp.name), 10*1024**2, 1024**2, 100, 1000, 24)
        self.app = BatchBot(config)
        self.app.owner = 12345
        self.default_delivery = self.app.state['delivery']
        self.app.state['delivery'] = 'telegram' 
        self.app.lan.on_validate = AsyncMock()  # Separate tests exercise batched live metadata validation.
        self.original_user, self.original_bot = self.app.user, self.app.bot
        self.uploaded_parts = {}
        async def accept_part(request):
            self.uploaded_parts.setdefault(request.file_id, {})[request.file_part] = request.bytes
            return True
        self.app.bot = AsyncMock(side_effect=accept_part)
        self.app.bot.send_message = AsyncMock()
        self.app.bot.send_file = AsyncMock()
        self.app.state["source"] = {"id": -100123, "title": "Lessons"}
        self.app.state["items"] = [Item(1, 'one.pdf', 3, '2026-12-11').to_dict(), Item(2, 'two.pdf', 3, '2026-12-11').to_dict()]
        self.app.user = SimpleNamespace(get_entity=AsyncMock(return_value=SimpleNamespace(noforwards=False)),
                                        get_messages=AsyncMock(return_value=SimpleNamespace(file=True, noforwards=False, media="mock-media")))
        class Download:
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
            def __aiter__(self):
                async def chunks():
                    yield b'abc'
                return chunks()
        self.app.user.iter_download = lambda *args, **kwargs: Download()

    def file_bytes(self, handle):
        parts = self.uploaded_parts[handle.id]
        return b''.join(parts[n] for n in sorted(parts))

    async def asyncTearDown(self):
        self.app.ledger.close()
        self.original_user.session.close()
        self.original_bot.session.close()
        self.tmp.cleanup()

    def event(self, text, owner=12345):
        return SimpleNamespace(is_private=True, sender_id=owner, raw_text=text)

    async def test_zip_delivery_end_to_end_with_mocked_telegram(self):
        captures = []
        async def send(owner, path, **kwargs):
            with zipfile.ZipFile(io.BytesIO(self.file_bytes(path))) as z:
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

    async def test_single_zip_limit_requires_smaller_batch(self):
        object.__setattr__(self.app.cfg, 'max_file_bytes', 1000)
        for item in self.app.state['items']:
            item['size'] = 500
        with self.assertRaisesRegex(ValueError, 'One ZIP'):
            self.app.preflight()
        self.app.bot.assert_not_awaited()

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
            outputs.append(path.name)
        self.app.bot.send_file.side_effect = send
        await self.app.deliver()
        self.assertEqual(outputs, ['File_1', 'File_2'])

    async def test_sources_scan_both_folders_and_deduplicate(self):
        calls = []
        def dialog(id, title, protected=False, username=None):
            return SimpleNamespace(id=id, name=title, is_group=True, is_channel=False,
                entity=SimpleNamespace(noforwards=protected, username=username))
        async def dialogs(**kwargs):
            calls.append(kwargs)
            for d in ([dialog(-1, 'Main group'), dialog(-2, 'Overlap')]
                      if kwargs['folder'] == 0 else [dialog(-2, 'Overlap'), dialog(-3, 'Archived group')]):
                yield d
        self.app.user.iter_dialogs = dialogs
        await self.app.load_sources('')
        self.assertEqual({d['id'] for d in self.app.sources}, {-1, -2, -3})
        self.assertEqual([c['folder'] for c in calls], [0, 1])
        self.assertTrue(all(c['limit'] is None for c in calls))

    async def test_protected_sources_are_visible_but_not_selectable(self):
        async def dialogs(**kwargs):
            if kwargs['folder'] == 0:
                yield SimpleNamespace(id=-1, name='Protected group', is_group=True, is_channel=False,
                    entity=SimpleNamespace(noforwards=True, username=None))
        self.app.user.iter_dialogs = dialogs
        await self.app.load_sources('')
        self.assertEqual(len(self.app.sources), 1)
        with self.assertRaisesRegex(ValueError, 'content-protected'):
            await self.app.select_source(self.app.sources[0])

    async def test_sources_can_search_username(self):
        async def dialogs(**kwargs):
            if kwargs['folder'] == 0:
                yield SimpleNamespace(id=-1, name='Unrelated title', is_group=True, is_channel=False,
                    entity=SimpleNamespace(noforwards=False, username='SpecialGroup'))
        self.app.user.iter_dialogs = dialogs
        await self.app.load_sources('@special')
        self.assertEqual(len(self.app.sources), 1)

    def chat(self, **kwargs):
        from telethon import types
        return types.Channel(id=123, title='Selected group', photo=types.ChatPhotoEmpty(), date=None,
                             megagroup=True, access_hash=987, **kwargs)

    async def test_direct_public_source(self):
        self.app.user.get_entity.return_value = self.chat()
        await self.app.direct_source('https://t.me/GroupName/123')
        self.app.user.get_entity.assert_awaited_once_with('@GroupName')
        self.assertEqual(self.app.state['source']['id'], -1000000000123)
        self.assertEqual(self.app.state['items'], [])

    async def test_direct_private_invite_for_existing_member(self):
        from telethon import types, functions
        client = AsyncMock(return_value=types.ChatInviteAlready(self.chat()))
        client.session = self.original_user.session
        self.app.user = client
        await self.app.direct_source('https://t.me/+example_invite')
        self.assertIsInstance(client.call_args.args[0], functions.messages.CheckChatInviteRequest)
        self.assertEqual(client.await_count, 1)  # check only, never join
        self.assertEqual(self.app.state['source']['title'], 'Selected group')

    async def test_direct_invite_never_automatically_joins(self):
        client = AsyncMock(return_value=SimpleNamespace(title='Not joined'))
        self.app.user = client
        with self.assertRaisesRegex(ValueError, 'does not automatically join'):
            await self.app.direct_source('https://t.me/+example_invite')
        self.assertEqual(client.await_count, 1)

    async def test_direct_source_rejects_non_telegram_urls(self):
        with self.assertRaisesRegex(ValueError, 'Other websites'):
            await self.app.direct_source('https://example.org/mygroup')
        self.app.user.get_entity.assert_not_awaited()

    async def test_direct_source_rejects_non_member(self):
        self.app.user.get_entity.return_value = self.chat(left=True)
        with self.assertRaisesRegex(ValueError, 'not a member'):
            await self.app.direct_source('@groupname')

    async def test_direct_source_preserves_protection_checks(self):
        self.app.user.get_entity.return_value = self.chat(noforwards=True)
        with self.assertRaisesRegex(ValueError, 'content-protected'):
            await self.app.direct_source('@groupname')

    async def test_account_command_identifies_account_without_phone(self):
        self.app.user.get_me = AsyncMock(return_value=SimpleNamespace(id=12345, first_name='Test',
            last_name='Owner', username='testowner', phone='DO_NOT_DISPLAY'))
        await self.app.command(self.event('/account'))
        text = self.app.bot.send_message.call_args.args[1]
        self.assertIn('Test Owner', text)
        self.assertIn('@testowner', text)
        self.assertNotIn('DO_NOT_DISPLAY', text)

    async def test_bot_chats_are_listed_and_people_excluded(self):
        from telethon import types
        async def dialogs(**kwargs):
            if kwargs['folder'] == 0:
                for id, bot in ((100, True), (200, False)):
                    yield SimpleNamespace(id=id, name='FileBot' if bot else 'Person', is_group=False,
                        is_channel=False, entity=types.User(id=id, bot=bot, first_name='Name'))
        self.app.user.iter_dialogs = dialogs
        await self.app.load_sources('')
        self.assertEqual([s['id'] for s in self.app.sources], [100])
        self.assertEqual(self.app.sources[0]['kind'], 'bot')

    async def test_own_control_bot_is_not_listed(self):
        from telethon import types
        self.app.control_bot_id = 100
        async def dialogs(**kwargs):
            if kwargs['folder'] == 0:
                yield SimpleNamespace(id=100, name='Own bot', is_group=False, is_channel=False,
                    entity=types.User(id=100, bot=True, first_name='Own bot'))
        self.app.user.iter_dialogs = dialogs
        await self.app.load_sources('')
        self.assertEqual(self.app.sources, [])

    async def test_direct_other_bot_selection(self):
        from telethon import types
        self.app.user.get_entity.return_value = types.User(id=100, bot=True, first_name='File Bot', username='FileBot')
        await self.app.direct_source('https://t.me/FileBot?start=example')
        self.assertEqual(self.app.state['source'], {'id': 100, 'title': 'File Bot', 'kind': 'bot'})
        self.app.user.get_entity.assert_awaited_once_with('@FileBot')

    async def test_direct_control_bot_rejected(self):
        from telethon import types
        self.app.control_bot_id = 100
        self.app.user.get_entity.return_value = types.User(id=100, bot=True, first_name='Own Bot')
        with self.assertRaisesRegex(ValueError, 'own control bot'):
            await self.app.direct_source('@ownbot')

    async def test_bot_scan_collects_received_files_only(self):
        from datetime import datetime, timezone
        from telethon import types
        self.app.user.get_entity.return_value = types.User(id=100, bot=True, first_name='File Bot')
        self.app.state['source'] = {'id': 100, 'title': 'File Bot', 'kind': 'bot'}
        async def messages(entity, **kwargs):
            for id, outgoing in ((3, False), (2, True), (1, False)):
                yield SimpleNamespace(id=id, out=outgoing, date=datetime.now(timezone.utc),
                    file=SimpleNamespace(name=f'{id}.pdf', ext='.pdf', size=3))
        self.app.user.iter_messages = messages
        await self.app.scan('100')
        self.assertEqual([i['message_id'] for i in self.app.state['items']], [1, 3])

    async def test_direct_personal_chat_still_rejected(self):
        from telethon import types
        self.app.user.get_entity.return_value = types.User(id=200, bot=False, first_name='Person')
        with self.assertRaisesRegex(ValueError, 'Ordinary personal chats'):
            await self.app.direct_source('@someone')

    async def test_successful_delivery_records_all_files(self):
        await self.app.deliver()
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)
        self.assertTrue(all(self.app.was_delivered(item) for item in self.app.items()))

    async def test_repeat_save_skips_completed_without_downloading(self):
        await self.app.deliver()
        self.app.user.get_messages.reset_mock()
        self.app.bot.send_file.reset_mock()
        await self.app.deliver()
        self.app.user.get_messages.assert_not_awaited()
        self.app.bot.send_file.assert_not_awaited()

    async def test_download_failure_is_not_recorded_complete(self):
        self.app.state['items'][0]['size'] = 100
        with self.assertRaisesRegex(ValueError, 'Size check failed'):
            await self.app.deliver()
        self.assertEqual(self.app.ledger.count(self.app.owner), 0)

    async def test_partial_delivery_retry_skips_only_sent_file_and_keeps_name(self):
        self.app.state['zip'] = False
        self.app.bot.send_file.side_effect = [None, RuntimeError('test failure')]
        with self.assertRaises(RuntimeError):
            await self.app.deliver()
        self.assertEqual(self.app.ledger.count(self.app.owner), 1)
        self.app.bot.send_file.reset_mock(side_effect=True)
        await self.app.deliver()
        self.assertEqual(self.app.bot.send_file.await_count, 1)
        self.assertEqual(self.app.bot.send_file.call_args.args[1].name, 'Lessons_002_two.pdf')
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)

    async def test_skipdone_off_allows_intentional_redownload(self):
        await self.app.deliver()
        await self.app.command(self.event('/skipdone off'))
        self.app.bot.send_file.reset_mock()
        await self.app.deliver()
        self.app.bot.send_file.assert_awaited_once()
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)

    async def test_clear_preserves_completion_receipts(self):
        await self.app.deliver()
        await self.app.command(self.event('/clear'))
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)

    async def test_scan_filters_completed_before_file_cap(self):
        from datetime import datetime, timezone
        from app.core import message_item
        date = datetime(2026, 12, 11, tzinfo=timezone.utc)
        def message(n):
            return SimpleNamespace(id=n, date=date, document=SimpleNamespace(id=100+n),
                                   file=SimpleNamespace(name=f'{n}.pdf', size=3, ext='.pdf'))
        self.app.ledger.mark_delivered(self.app.owner, self.app.state['source']['id'], [message_item(message(3))])
        object.__setattr__(self.app.cfg, 'max_files', 2)
        async def history(entity, **kwargs):
            for n in (3, 2, 1):
                yield message(n)
        self.app.user.iter_messages = history
        await self.app.scan('all')
        self.assertEqual([i['message_id'] for i in self.app.state['items']], [1, 2])
        self.assertIn('Skipped 1', self.app.bot.send_message.call_args.args[1])

    async def test_downloadall_scans_and_offers_one_confirmation(self):
        self.app.scan = AsyncMock()
        await self.app.download_all('')
        self.app.scan.assert_awaited_once_with('all')
        kwargs = self.app.bot.send_message.call_args.kwargs
        self.assertEqual(kwargs['buttons'][0][0].text, 'Download all pending files')
        self.app.bot.send_file.assert_not_awaited()  # explicit confirmation still required

    async def test_changed_media_requires_rescan(self):
        self.app.state['items'][0]['media_key'] = 'document:123'
        self.app.user.get_messages.return_value = SimpleNamespace(file=True, document=SimpleNamespace(id=456), noforwards=False)
        with self.assertRaisesRegex(ValueError, 'changed after scanning'):
            await self.app.deliver()
        self.assertEqual(self.app.ledger.count(self.app.owner), 0)

    async def test_history_reports_current_source_counts(self):
        await self.app.deliver()
        await self.app.command(self.event('/history'))
        self.assertIn('2 total, 2 in the selected source', self.app.bot.send_message.call_args.args[1])

    async def test_batchsize_command_sets_persistent_file_count(self):
        import json
        await self.app.command(self.event('/batchsize 20'))
        self.assertEqual(self.app.state['batch_size'], 20)
        self.assertEqual(json.loads(self.app.state_path.read_text())['batch_size'], 20)

    async def test_batchsize_all_removes_count_limit(self):
        self.app.state['batch_size'] = 1
        await self.app.command(self.event('/batchsize all'))
        self.assertIsNone(self.app.state['batch_size'])
        self.assertEqual(len(self.app.batch_items()), 2)

    async def test_invalid_batch_sizes_leave_setting_unchanged(self):
        for argument in ('0', '-1', '1.5', 'abc', '101', '２０'):
            await self.app.command(self.event('/batchsize ' + argument))
            self.assertIsNone(self.app.state['batch_size'])
            self.assertIn('whole number', self.app.bot.send_message.call_args.args[1])

    async def test_batchsize_query_does_not_change_queue(self):
        await self.app.command(self.event('/batchsize'))
        self.assertEqual(len(self.app.state['items']), 2)
        self.assertIn('Files per download batch: all', self.app.bot.send_message.call_args.args[1])

    async def test_file_count_applies_to_actual_delivery(self):
        self.app.state['batch_size'] = 1
        delivered_names = []
        async def capture(owner, path, **kwargs):
            with zipfile.ZipFile(io.BytesIO(self.file_bytes(path))) as archive:
                delivered_names.extend(archive.namelist())
        self.app.bot.send_file.side_effect = capture
        await self.app.deliver()
        self.assertEqual(delivered_names, ['Lessons_001_one.pdf'])
        self.assertEqual(self.app.ledger.count(self.app.owner), 1)
        self.assertEqual(self.app.pending_count(), 1)
        self.assertEqual(len(self.app.state['items']), 2)  # remainder not truncated/discarded

    async def test_next_advances_queue_without_repeating_or_renumbering(self):
        self.app.state['batch_size'] = 1
        self.app.state['zip'] = False
        output = []
        async def capture(owner, path, **kwargs):
            output.append(path.name)
        self.app.bot.send_file.side_effect = capture
        await self.app.deliver()
        await self.app.command(self.event('/next'))
        self.assertEqual(len(self.app.state['items']), 1)
        self.assertEqual(self.app.plan(), ['Lessons_002_two.pdf'])
        await self.app.deliver()
        self.assertEqual(output, ['Lessons_001_one.pdf', 'Lessons_002_two.pdf'])
        self.assertEqual(self.app.pending_count(), 0)

    async def test_confirmation_shows_selected_and_remaining_counts(self):
        self.app.state['batch_size'] = 1
        await self.app.offer_save()
        call = self.app.bot.send_message.call_args
        self.assertIn('Ready: 1 files', call.args[1])
        self.assertIn('1 additional file(s) stay queued', call.args[1])
        self.assertEqual(call.kwargs['buttons'][0][0].text, 'Download next 1 file(s)')

    async def test_preflight_checks_only_active_batch(self):
        self.app.state['batch_size'] = 1
        self.app.state['items'][1]['size'] = self.app.cfg.max_file_bytes + 1
        self.assertEqual(self.app.preflight(), 3)
        self.app.state['batch_size'] = None
        with self.assertRaisesRegex(ValueError, 'MAX_FILE_MB'):
            self.app.preflight()

    async def test_next_requires_skipdone_on(self):
        self.app.state['skip_done'] = False
        await self.app.command(self.event('/next'))
        self.assertIn('Use /skipdone on', self.app.bot.send_message.call_args.args[1])
        self.assertNotIn('buttons', self.app.bot.send_message.call_args.kwargs)

    async def test_final_batch_can_have_fewer_than_limit(self):
        self.app.state['batch_size'] = 20
        self.app.state['zip'] = False
        await self.app.deliver()
        self.assertEqual(self.app.bot.send_file.await_count, 2)
        self.assertEqual(self.app.pending_count(), 0)

    async def test_changed_batchsize_invalidates_confirmation(self):
        revision = self.app.state['revision']
        await self.app.command(self.event('/batchsize 1'))
        event = SimpleNamespace(sender_id=12345, is_private=True,
            data=f'run:{revision}'.encode(), answer=AsyncMock())
        await self.app.callback(event)
        self.assertIn('Batch changed', self.app.bot.send_message.call_args.args[1])
        self.assertFalse(self.app.busy())

    async def test_clear_keeps_batchsize_preference(self):
        self.app.state['batch_size'] = 20
        await self.app.command(self.event('/clear'))
        self.assertEqual(self.app.state['batch_size'], 20)

    async def test_next_when_queue_exhausted_does_not_download(self):
        await self.app.deliver()
        self.app.bot.send_file.reset_mock()
        await self.app.command(self.event('/next'))
        self.assertIn('No pending files', self.app.bot.send_message.call_args.args[1])
        self.app.bot.send_file.assert_not_awaited()

    async def test_streaming_delivery_never_opens_media_files_or_makes_tempdir(self):
        with patch('pathlib.Path.open', side_effect=AssertionError('File content must not be opened on disk')), \
             patch('tempfile.mkdtemp', side_effect=AssertionError('No temp media directories')):
            await self.app.deliver()
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)
        self.assertEqual(list(self.app.work_root.iterdir()), [])

    async def test_zip_upload_rejection_records_no_completion(self):
        self.app.bot.side_effect = None
        self.app.bot.return_value = False
        with self.assertRaisesRegex(ValueError, 'rejected an upload part'):
            await self.app.deliver()
        self.assertEqual(self.app.ledger.count(self.app.owner), 0)
        self.app.bot.send_file.assert_not_awaited()

    async def test_zip_final_send_failure_records_no_completion(self):
        self.app.bot.send_file.side_effect = RuntimeError('network failure')
        with self.assertRaises(RuntimeError):
            await self.app.deliver()
        self.assertEqual(self.app.ledger.count(self.app.owner), 0)
        self.assertEqual(list(self.app.work_root.iterdir()), [])

    async def test_purgetemp_removes_legacy_media_without_clearing_queue(self):
        old = self.app.work_root / 'batch-legacy'
        old.mkdir()
        (old / 'old.zip').write_bytes(b'old content')
        await self.app.command(self.event('/purgetemp'))
        self.assertFalse(old.exists())
        self.assertEqual(len(self.app.state['items']), 2)
        self.assertIsNotNone(self.app.state['source'])

    async def test_purgetemp_preserves_completion_receipts(self):
        await self.app.deliver()
        await self.app.command(self.event('/purgetemp'))
        self.assertEqual(self.app.ledger.count(self.app.owner), 2)

    async def test_wifi_is_default_for_new_or_migrated_state(self):
        self.assertEqual(self.default_delivery, 'wifi')

    async def test_wifi_browser_stream_bypasses_telegram_media_upload(self):
        from aiohttp.test_utils import TestClient, TestServer
        self.app.state['delivery'] = 'wifi'
        object.__setattr__(self.app.cfg, 'lan_base_url', 'http://192.168.1.2:8765')
        self.app.lan.ready = True
        client = TestClient(TestServer(self.app.lan.app))
        await client.start_server()
        try:
            await self.app.create_wifi_link()
            job = next(iter(self.app.lan.jobs.values()))
            self.assertEqual(self.app.ledger.count(self.app.owner), 0)
            self.app.user.get_messages.assert_not_awaited()  # issuing the link fetches no files
            with patch('tempfile.mkdtemp', side_effect=AssertionError('No media directories')):
                response = await client.get('/download/' + job.token)
                payload = await response.read()
            self.assertEqual(response.status, 200)
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                self.assertEqual(archive.namelist(), ['Lessons_001_one.pdf', 'Lessons_002_two.pdf'])
                self.assertEqual(archive.read('Lessons_001_one.pdf'), b'abc')
                self.assertIsNone(archive.testzip())
            await asyncio.sleep(0)
            self.assertEqual(self.app.ledger.count(self.app.owner), 2)
            self.app.bot.assert_not_awaited()  # no SaveFilePart / media upload
            self.app.bot.send_file.assert_not_awaited()
            self.assertEqual(list(self.app.work_root.iterdir()), [])
        finally:
            await client.close()

    async def test_wifi_mode_uses_lan_zip_cap_not_telegram_upload_cap(self):
        self.app.state['delivery'] = 'wifi'
        for item in self.app.state['items']:
            item['size'] = 700000
        self.assertEqual(self.app.preflight(), 1400000)
        self.app.state['delivery'] = 'telegram'
        with self.assertRaisesRegex(ValueError, 'One ZIP'):
            self.app.preflight()

    async def test_delivery_wifi_enables_zip(self):
        self.app.state['zip'] = False
        await self.app.command(self.event('/delivery wifi'))
        self.assertEqual(self.app.state['delivery'], 'wifi')
        self.assertTrue(self.app.state['zip'])

    async def test_wifi_rejects_zip_off(self):
        self.app.state['delivery'] = 'wifi'
        await self.app.command(self.event('/zip off'))
        self.assertTrue(self.app.state['zip'])
        self.assertIn('Wi-Fi mode delivers one ZIP', self.app.bot.send_message.call_args.args[1])

    async def test_revokelinks_revokes_saved_wifi_link(self):
        from app.streaming import Member
        self.app.lan.ready = True
        self.app.lan.issue([Member(self.app.items()[0], 'one.pdf')], 'batch.zip', -100123, 0, self.app.owner)
        await self.app.command(self.event('/revokelinks'))
        self.assertEqual(self.app.lan.waiting, 0)
        self.assertIn('Revoked', self.app.bot.send_message.call_args.args[1])

    async def test_setting_change_keeps_wifi_link_snapshot(self):
        from app.streaming import Member
        self.app.lan.ready = True
        self.app.lan.issue([Member(self.app.items()[0], 'one.pdf')], 'batch.zip', -100123, 0, self.app.owner)
        await self.app.command(self.event('/batchsize 1'))
        self.assertEqual(self.app.lan.waiting, 1)

    async def test_old_revision_wifi_snapshot_can_start(self):
        from app.streaming import Member
        self.app.state['delivery'] = 'wifi'
        self.app.lan.ready = True
        job = self.app.lan.issue([Member(self.app.items()[0], 'one.pdf')], 'batch.zip', -100123, 999, self.app.owner)
        await self.app.lan_start(job)
        self.assertIs(self.app.task, asyncio.current_task())
        self.app.task = None

    async def test_prefix_rename_preserves_episode_digits_suffix_and_extension(self):
        self.app.state['items'] = [Item(1, 'naruto_episode_10_1080p.mkv', 3, '2026-12-11').to_dict(),
                                   Item(2, 'naruto_episode_011_[sub].mkv', 3, '2026-12-11').to_dict()]
        self.app.state['pattern'] = '{stem}{ext}'
        await self.app.command(self.event('/prefix "naruto_episode_" | "naruto episode "'))
        self.assertEqual(self.app.plan(), ['naruto episode 10_1080p.mkv', 'naruto episode 011_[sub].mkv'])

    async def test_prefix_only_matches_start(self):
        self.app.state['items'][0]['original'] = 'bonus_naruto_episode_10.mp4'
        self.app.state['pattern'] = '{stem}{ext}'
        await self.app.command(self.event('/prefix "naruto_episode_" | "naruto episode "'))
        self.assertEqual(self.app.plan()[0], 'bonus_naruto_episode_10.mp4')

    async def test_replace_underscore_with_space_preserves_other_characters(self):
        self.app.state['items'][0]['original'] = 'naruto_episode_10-[1080p].mkv'
        self.app.state['pattern'] = '{stem}{ext}'
        await self.app.command(self.event('/replace "_" | " "'))
        self.assertEqual(self.app.plan()[0], 'naruto episode 10-[1080p].mkv')

    async def test_bulk_replacement_does_not_edit_file_extension(self):
        self.app.state['items'][0]['original'] = 'pdf_lesson.pdf'
        self.app.state['pattern'] = '{stem}{ext}'
        await self.app.command(self.event('/replace "pdf" | "notes"'))
        self.assertEqual(self.app.plan()[0], 'notes_lesson.pdf')

    async def test_bulk_edits_only_selected_files(self):
        self.app.state['pattern'] = '{stem}{ext}'
        await self.app.command(self.event('/select 2'))
        await self.app.command(self.event('/prefix "two" | "Chapter 2"'))
        self.assertEqual(self.app.plan(), ['one.pdf', 'Chapter 2.pdf'])
        self.assertEqual(self.app.batch_names(), ['Chapter 2.pdf'])

    async def test_selection_download_uses_matching_name_not_queue_prefix(self):
        self.app.state['zip'] = False
        await self.app.command(self.event('/select 2'))
        await self.app.deliver()
        self.assertEqual(self.app.bot.send_file.await_count, 1)
        self.assertEqual(self.app.bot.send_file.call_args.args[1].name, 'Lessons_002_two.pdf')
        self.assertFalse(self.app.was_delivered(self.app.items()[0]))
        self.assertTrue(self.app.was_delivered(self.app.items()[1]))

    async def test_batchsize_caps_explicit_selection_without_losing_rest(self):
        self.app.state['items'].append(Item(3, 'three.pdf', 3, '2026-12-11').to_dict())
        await self.app.command(self.event('/select 2-3'))
        self.app.state['batch_size'] = 1
        self.assertEqual([i.message_id for i in self.app.batch_items()], [2])
        self.assertEqual(len(self.app.eligible_items()), 2)
        await self.app.deliver()
        await self.app.offer_save()
        self.assertEqual([i.message_id for i in self.app.batch_items()], [3])
        self.assertEqual(self.app.batch_names(), ['Lessons_003_three.pdf'])

    async def test_select_all_restores_unselected_files(self):
        await self.app.command(self.event('/select 2'))
        await self.app.command(self.event('/select all'))
        self.assertEqual(len(self.app.batch_items()), 2)

    async def test_invalid_selection_does_not_change_current_selection(self):
        await self.app.command(self.event('/select 2'))
        await self.app.command(self.event('/select 1-999'))
        self.assertEqual(self.app.state['selected_ids'], [2])

    async def test_persistent_link_keeps_names_after_rename_and_queue_clear(self):
        self.app.state['delivery'] = 'wifi'
        self.app.lan.ready = True
        object.__setattr__(self.app.cfg, 'lan_base_url', 'http://192.168.1.2:8765')
        await self.app.create_wifi_link()
        job = next(iter(self.app.lan.jobs.values()))
        old_names = [m.name for m in job.members]
        await self.app.command(self.event('/replace "Lessons" | "Course"'))
        self.assertEqual([m.name for m in job.members], old_names)
        await self.app.command(self.event('/clear'))
        self.assertIn(job.token, self.app.lan.jobs)
        self.assertEqual(len(job.members), 2)

    async def test_receipts_do_not_prevent_reusing_existing_link(self):
        from app.streaming import Member
        self.app.lan.ready = True
        items = self.app.items()
        job = self.app.lan.issue([Member(items[0], 'one.pdf')], 'batch.zip', -100123, 0, self.app.owner)
        self.app.ledger.mark_delivered(self.app.owner, -100123, items)
        await self.app.lan_start(job)
        self.assertIs(self.app.task, asyncio.current_task())
        self.app.task = None

    async def test_selected_renamed_zip_can_be_downloaded_twice_with_same_link(self):
        from aiohttp.test_utils import TestClient, TestServer
        self.app.state['delivery'] = 'wifi'
        self.app.state['pattern'] = '{stem}{ext}'
        self.app.state['items'][0]['original'] = 'naruto_episode_10_[sub].mkv'
        self.app.state['items'][1]['original'] = 'naruto_episode_11_[sub].mkv'
        self.app.lan.ready = True
        object.__setattr__(self.app.cfg, 'lan_base_url', 'http://192.168.1.2:8765')
        await self.app.command(self.event('/select 2'))
        await self.app.command(self.event('/prefix "naruto_episode_" | "naruto episode "'))
        await self.app.create_wifi_link()
        job = next(iter(self.app.lan.jobs.values()))
        await self.app.command(self.event('/replace "_" | " "'))  # old link retains underscore after episode
        client = TestClient(TestServer(self.app.lan.app))
        await client.start_server()
        try:
            for _ in range(2):
                response = await client.get('/download/'+job.token)
                self.assertEqual(response.status, 200)
                payload = await response.read()
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    self.assertEqual(archive.namelist(), ['naruto episode 11_[sub].mkv'])
                    self.assertEqual(archive.read(archive.namelist()[0]), b'abc')
                await asyncio.sleep(0)
            self.assertEqual(self.app.ledger.count(self.app.owner), 1)
            self.app.bot.send_file.assert_not_awaited()
        finally:
            await client.close()

    async def test_lan_source_validation_checks_all_member_metadata(self):
        from app.streaming import Member
        self.app.state['items'][0]['media_key'] = 'document:111'
        self.app.state['items'][1]['media_key'] = 'document:222'
        messages = [SimpleNamespace(id=1, file=SimpleNamespace(size=3), document=SimpleNamespace(id=111), noforwards=False),
                    SimpleNamespace(id=2, file=SimpleNamespace(size=3), document=SimpleNamespace(id=222), noforwards=False)]
        self.app.user.get_messages = AsyncMock(return_value=messages)
        job = SimpleNamespace(source_id=-100123, members=[Member(item, item.original) for item in self.app.items()], entity=None)
        await self.app.lan_validate(job)
        self.app.user.get_messages.assert_awaited_once_with(job.entity, ids=[1,2])

    async def test_lan_source_change_blocks_resume_before_reading(self):
        from app.streaming import Member
        item = self.app.items()[0]
        item.media_key = 'document:111'
        self.app.user.get_messages = AsyncMock(return_value=[SimpleNamespace(id=1, file=SimpleNamespace(size=3),
            document=SimpleNamespace(id=999), noforwards=False)])
        job = SimpleNamespace(source_id=-100123, members=[Member(item, item.original)], entity=None)
        with self.assertRaisesRegex(ValueError, 'Resume refused'):
            await self.app.lan_validate(job)

    async def test_lan_missing_member_blocks_resume(self):
        from app.streaming import Member
        self.app.user.get_messages = AsyncMock(return_value=[None])
        item = self.app.items()[0]
        item.media_key = 'document:111'
        job = SimpleNamespace(source_id=-100123, members=[Member(item, 'one.pdf')], entity=None)
        with self.assertRaisesRegex(ValueError, 'unavailable/protected'):
            await self.app.lan_validate(job)

    async def test_lan_source_protection_blocks_resume(self):
        self.app.user.get_entity.return_value = SimpleNamespace(noforwards=True)
        with self.assertRaisesRegex(ValueError, 'protected'):
            await self.app.lan_validate(SimpleNamespace(source_id=-100123, entity=None))
        self.app.user.get_messages.assert_not_awaited()

    async def test_telegram_source_reader_starts_at_requested_resume_offset(self):
        from app.streaming import Member, PART_SIZE
        item = Item(1, 'large.mkv', PART_SIZE+3, '2026-12-11')
        calls = []
        class Download:
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
            def __aiter__(self):
                async def chunks():
                    yield b'abc'
                return chunks()
        def download(*args, **kwargs):
            calls.append(kwargs)
            return Download()
        self.app.user.iter_download = download
        value = b''.join([chunk async for chunk in self.app.read_member(object(), Member(item, item.original),
                            1, 1, offset=PART_SIZE)])
        self.assertEqual(value, b'abc')
        self.assertEqual(calls[0]['offset'], PART_SIZE)
        self.assertEqual(calls[0]['file_size'], PART_SIZE+3)

    async def test_lan_metadata_validation_batches_more_than_100_messages(self):
        from app.streaming import Member
        members = [Member(Item(n, f'{n}.pdf', 3, '2026-12-11', f'document:{n}'), f'{n}.pdf') for n in range(1, 206)]
        async def get(entity, ids):
            return [SimpleNamespace(id=n, file=SimpleNamespace(size=3), document=SimpleNamespace(id=n), noforwards=False) for n in ids]
        self.app.user.get_messages = AsyncMock(side_effect=get)
        await self.app.lan_validate(SimpleNamespace(source_id=-100123, members=members, entity=None))
        self.assertEqual(self.app.user.get_messages.await_count, 3)

    async def test_resume_refuses_legacy_item_without_stable_media_identity(self):
        from app.streaming import Member
        self.app.user.get_messages = AsyncMock(return_value=[SimpleNamespace(id=1, file=SimpleNamespace(size=3),
            document=SimpleNamespace(id=111), noforwards=False)])
        job = SimpleNamespace(source_id=-100123, members=[Member(self.app.items()[0], 'one.pdf')], entity=None)
        with self.assertRaisesRegex(ValueError, 'no stable Telegram media identity'):
            await self.app.lan_validate(job)

    async def test_production_lan_callbacks_resume_selected_zip_without_telegram_upload(self):
        from aiohttp.test_utils import TestClient, TestServer
        from app.streaming import PART_SIZE
        data = b'episode-content-'*(400000)
        self.app.state['items'] = [Item(1, 'naruto_episode_10.mkv', len(data), '2026-12-11', 'document:111').to_dict()]
        self.app.state['pattern'] = '{stem}{ext}'
        self.app.state['delivery'] = 'wifi'
        self.app.lan.on_validate = self.app.lan_validate  # Real production validator, not the fixture mock.
        message = SimpleNamespace(id=1, file=SimpleNamespace(size=len(data)), noforwards=False,
                                  document=SimpleNamespace(id=111), media='actual-mock-media')
        async def messages(entity, ids):
            return [message] if isinstance(ids, list) else message
        self.app.user.get_messages = AsyncMock(side_effect=messages)
        offsets = []
        class Download:
            def __init__(self, offset):
                self.offset = offset
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
            def __aiter__(self):
                async def chunks():
                    for index in range(self.offset, len(data), PART_SIZE):
                        yield data[index:index+PART_SIZE]
                return chunks()
        def download(media, **kwargs):
            offsets.append(kwargs['offset'])
            return Download(kwargs['offset'])
        self.app.user.iter_download = download
        self.app.lan.ready = True
        object.__setattr__(self.app.cfg, 'lan_base_url', 'http://192.168.1.2:8765')
        # The fixture's small byte caps are not representative of this payload.
        object.__setattr__(self.app.cfg, 'max_file_bytes', 10*1024**2)
        await self.app.command(self.event('/prefix "naruto_episode_" | "naruto episode "'))
        await self.app.create_wifi_link()
        job = next(iter(self.app.lan.jobs.values()))
        client = TestClient(TestServer(self.app.lan.app))
        await client.start_server()
        try:
            split = 5*1024**2+71
            response = await client.get('/download/'+job.token, headers={'Range':f'bytes=0-{split-1}'})
            first = await response.read()
            self.assertEqual(self.app.ledger.count(self.app.owner), 0)
            offsets.clear()
            response = await client.get('/download/'+job.token,
                headers={'Range':f'bytes={split}-', 'If-Range':response.headers['ETag']})
            suffix = await response.read()
            self.assertEqual(response.status, 206)
            self.assertEqual(offsets, [4*1024**2])
            await asyncio.sleep(0)
            self.assertEqual(self.app.ledger.count(self.app.owner), 1)
            with zipfile.ZipFile(io.BytesIO(first+suffix)) as archive:
                self.assertEqual(archive.namelist(), ['naruto episode 10.mkv'])
                self.assertEqual(archive.read(archive.namelist()[0]), data)
                self.assertIsNone(archive.testzip())
            self.app.bot.assert_not_awaited()
            self.app.bot.send_file.assert_not_awaited()
            self.assertEqual(list(self.app.work_root.iterdir()), [])
        finally:
            await client.close()

    async def test_csv_preview(self):
        await self.app.preview('full')
        data = self.app.bot.send_file.call_args.args[1]
        self.assertIn('Lessons_001_one.pdf', data.getvalue().decode('utf-8-sig'))

if __name__ == '__main__':
    unittest.main()
