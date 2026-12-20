import io
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from app.core import Item
from app.lan import LanServer, lan_base_url, private_ipv4
from app.streaming import Member, zip_size


class AddressTests(unittest.TestCase):
    def test_private_ipv4_only(self):
        for address in ('192.168.1.2', '10.0.0.2', '172.20.10.2'):
            self.assertTrue(private_ipv4(address))
        for address in ('8.8.8.8', 'example.com', '127.0.0.1', '::1', '169.254.1.2', '172.32.0.1'):
            self.assertFalse(private_ipv4(address))

    def test_explicit_url_is_local_and_matches_port(self):
        self.assertEqual(lan_base_url('http://192.168.1.2:8765/', 8765), 'http://192.168.1.2:8765')
        for value in ('https://192.168.1.2:8765', 'http://8.8.8.8:8765', 'http://127.0.0.1:8765',
                      'http://192.168.1.2:8000', 'http://user:pass@192.168.1.2:8765',
                      'http://192.168.1.2:8765/?token=bad', 'http://192.168.1.2:8765/path'):
            with self.subTest(url=value), self.assertRaises(ValueError):
                lan_base_url(value, 8765)

    def test_autodetect_rejects_multiple_interfaces(self):
        with patch('socket.getaddrinfo', return_value=[(None,None,None,None,('192.168.1.2',0)),
                                                       (None,None,None,None,('172.18.0.2',0))]):
            with self.assertRaisesRegex(ValueError, 'LAN_BASE_URL'):
                lan_base_url('', 8765)

    def test_autodetect_single_address(self):
        with patch('socket.getaddrinfo', return_value=[(None,None,None,None,('192.168.1.2',0))]):
            self.assertEqual(lan_base_url('', 8765), 'http://192.168.1.2:8765')


class LanHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def reader(job, member, offset=0):
            yield b'hello'[offset:]
        self.started, self.progress, self.complete, self.failed = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
        self.lan = LanServer(self.started, reader, self.progress, self.complete, self.failed)
        self.client = TestClient(TestServer(self.lan.app))
        await self.client.start_server()
        self.lan.ready = True
        self.members = [Member(Item(1, 'file.txt', 5, '2026-12-11'), 'file.txt')]
        self.job = self.lan.issue(self.members, 'My batch.zip', -100123, 1, 123)

    async def asyncTearDown(self):
        await self.client.close()

    async def test_complete_browser_download_is_valid_single_zip(self):
        response = await self.client.get('/download/' + self.job.token)
        self.assertEqual(response.status, 200)
        payload = await response.read()
        self.assertEqual(len(payload), zip_size(self.members))
        self.assertEqual(response.headers['Content-Type'], 'application/zip')
        self.assertIn('filename*=', response.headers['Content-Disposition'])
        with __import__('zipfile').ZipFile(io.BytesIO(payload)) as archive:
            self.assertEqual(archive.read('file.txt'), b'hello')
        # Yield so the server can finish the completion callback after writing EOF.
        import asyncio
        await asyncio.sleep(0)
        self.complete.assert_awaited_once_with(self.job)
        self.failed.assert_not_awaited()
        self.assertTrue(self.job.used)

    async def test_landing_page_does_not_start_or_consume_transfer(self):
        for _ in range(2):
            response = await self.client.get('/batch/' + self.job.token)
            self.assertEqual(response.status, 200)
            self.assertIn('Download ZIP over Wi-Fi', await response.text())
        self.started.assert_not_awaited()
        self.assertFalse(self.job.used)

    async def test_persistent_link_can_be_downloaded_twice(self):
        response = await self.client.get('/download/' + self.job.token)
        await response.read()
        again = await self.client.get('/download/' + self.job.token)
        self.assertEqual(again.status, 200)
        await again.read()
        self.assertEqual(self.started.await_count, 2)

    async def test_expired_and_unknown_links_fail(self):
        self.job.expires = time.time()-1
        for token in (self.job.token, 'not-a-real-token'):
            response = await self.client.get('/batch/' + token)
            self.assertEqual(response.status, 410)
        self.started.assert_not_awaited()

    async def test_new_link_keeps_old_snapshot_available(self):
        self.lan.issue(self.members, 'New.zip', -100123, 1, 123)
        response = await self.client.get('/batch/' + self.job.token)
        self.assertEqual(response.status, 200)

    async def test_busy_or_changed_batch_does_not_consume_link(self):
        self.started.side_effect = ValueError('Operation already running')
        response = await self.client.get('/download/' + self.job.token)
        self.assertEqual(response.status, 409)
        self.assertFalse(self.job.used)
        self.complete.assert_not_awaited()

    async def test_head_request_does_not_trigger_download(self):
        response = await self.client.head('/download/' + self.job.token)
        self.assertEqual(response.status, 200)
        self.started.assert_not_awaited()
        self.assertFalse(self.job.used)

    async def test_partial_range_returns_exact_requested_bytes(self):
        full = await self.client.get('/download/' + self.job.token)
        expected = await full.read()
        response = await self.client.get('/download/' + self.job.token, headers={'Range':'bytes=100-'})
        self.assertEqual(response.status, 206)
        self.assertEqual(await response.read(), expected[100:])
        self.assertEqual(response.headers['Content-Range'], f'bytes 100-{len(expected)-1}/{len(expected)}')

    async def test_public_peers_and_forwarded_header_spoofing_rejected(self):
        request = SimpleNamespace(remote='8.8.8.8', headers={'X-Forwarded-For':'192.168.1.2'})
        with self.assertRaises(web.HTTPForbidden):
            self.lan.check_peer(request)

    async def test_health_does_not_disclose_accounts_or_links(self):
        response = await self.client.get('/health')
        text = await response.text()
        self.assertEqual(response.status, 200)
        self.assertNotIn(self.job.token, text)
        self.assertNotIn('123', text)

    async def test_landing_escapes_metadata_and_never_loads_external_resources(self):
        self.job.name = '<script>alert(1)</script>.zip'
        response = await self.client.get('/batch/' + self.job.token)
        text = await response.text()
        self.assertNotIn('<script>', text)
        self.assertIn('&lt;script&gt;', text)
        self.assertIn("default-src 'none'", response.headers['Content-Security-Policy'])
        self.assertEqual(response.headers['Cache-Control'], 'no-store')

    async def test_invalidate_revokes_waiting_links(self):
        self.assertEqual(self.lan.waiting, 1)
        self.lan.invalidate()
        self.assertEqual(self.lan.waiting, 0)
        response = await self.client.get('/batch/' + self.job.token)
        self.assertEqual(response.status, 410)

class PersistentLinkTests(unittest.IsolatedAsyncioTestCase):
    async def test_snapshot_survives_server_restart_and_revocation_is_durable(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'wifi-links.json'
            members = [Member(Item(1, 'original.txt', 3, '2026-12-11'), 'renamed.txt')]
            args = (AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock())
            first = LanServer(*args, storage_path=path)
            first.ready = True
            job = first.issue(members, 'batch.zip', -100, 4, 123)
            self.assertEqual(job.expires, 0)
            await first.stop()
            second = LanServer(*args, storage_path=path)
            restored = second.jobs[job.token]
            self.assertEqual(restored.members[0].name, 'renamed.txt')
            self.assertEqual(restored.members[0].item.original, 'original.txt')
            self.assertFalse(restored.active)
            self.assertEqual(restored.source_id, -100)
            second.invalidate()
            third = LanServer(*args, storage_path=path)
            self.assertEqual(third.jobs, {})

    async def test_expiry_only_checked_before_start_not_during_stream(self):
        args = (AsyncMock(), None, AsyncMock(), AsyncMock(), AsyncMock())
        lan = None
        async def reader(job, member, offset=0):
            job.expires = time.time()-1  # Simulate expiring after transfer started.
            yield b'abc'[offset:]
        lan = LanServer(args[0], reader, args[2], args[3], args[4], ttl_seconds=60)
        client = TestClient(TestServer(lan.app))
        await client.start_server()
        lan.ready = True
        try:
            members = [Member(Item(1, 'a.txt', 3, '2026-12-11'), 'a.txt')]
            job = lan.issue(members, 'batch.zip', -100, 0, 123)
            response = await client.get('/download/'+job.token)
            payload = await response.read()
            self.assertEqual(response.status, 200)
            self.assertEqual(len(payload), zip_size(members))
            response = await client.get('/download/'+job.token)
            self.assertEqual(response.status, 410)
        finally:
            await client.close()

if __name__ == '__main__':
    unittest.main()


class ResumeHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import tempfile
        from pathlib import Path
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'wifi-links.json'
        self.data = b''.join(bytes([i % 251])*65536 for i in range(32))
        self.members = [Member(Item(1, 'Episode 10.mkv', len(self.data), '2026-12-11', 'document:123'), 'Episode 10.mkv')]
        self.offsets = []
        async def reader(job, member, offset):
            self.offsets.append(offset)
            from app.streaming import PART_SIZE
            for index in range(offset, len(self.data), PART_SIZE):
                yield self.data[index:index+PART_SIZE]
        self.reader = reader
        self.started, self.progress, self.complete, self.failed = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
        self.validator = AsyncMock()
        self.lan = LanServer(self.started, self.reader, self.progress, self.complete, self.failed,
            storage_path=self.path, on_validate=self.validator)
        self.client = TestClient(TestServer(self.lan.app))
        await self.client.start_server()
        self.lan.ready = True
        self.job = self.lan.issue(self.members, 'batch.zip', -100, 0, 123)
        self.url = '/download/'+self.job.token

    async def asyncTearDown(self):
        await self.client.close()
        self.temp.cleanup()

    async def test_bounded_prefix_and_if_range_tail_join_to_valid_zip(self):
        split = 1024*1024+73
        response = await self.client.get(self.url, headers={'Range':f'bytes=0-{split-1}'})
        first = await response.read()
        self.assertEqual(response.status, 206)
        self.assertEqual(len(first), split)
        self.assertEqual(response.headers['Accept-Ranges'], 'bytes')
        self.complete.assert_not_awaited()
        etag = response.headers['ETag']
        response = await self.client.get(self.url, headers={'Range':f'bytes={split}-', 'If-Range':etag})
        last = await response.read()
        self.assertEqual(response.status, 206)
        self.assertEqual(response.headers['Content-Range'], f'bytes {split}-{zip_size(self.members)-1}/{zip_size(self.members)}')
        import asyncio
        await asyncio.sleep(0)
        self.complete.assert_awaited_once()
        with __import__('zipfile').ZipFile(io.BytesIO(first+last)) as archive:
            self.assertEqual(archive.read('Episode 10.mkv'), self.data)
            self.assertIsNone(archive.testzip())

    async def test_resume_survives_service_restart(self):
        split = 1000051
        response = await self.client.get(self.url, headers={'Range':f'bytes=0-{split-1}'})
        first = await response.read()
        etag = response.headers['ETag']
        await self.client.close()
        second = LanServer(self.started, self.reader, self.progress, self.complete, self.failed,
            storage_path=self.path, on_validate=self.validator)
        self.client = TestClient(TestServer(second.app))
        await self.client.start_server()
        response = await self.client.get(self.url, headers={'Range':f'bytes={split}-','If-Range':etag})
        self.assertEqual(response.status, 206)
        self.assertEqual(response.headers['ETag'], etag)
        with __import__('zipfile').ZipFile(io.BytesIO(first+await response.read())) as archive:
            self.assertEqual(archive.read('Episode 10.mkv'), self.data)

    async def test_head_advertises_length_ranges_and_stable_validator_without_fetching(self):
        response = await self.client.head(self.url)
        self.assertEqual(response.status, 200)
        self.assertEqual(int(response.headers['Content-Length']), zip_size(self.members))
        self.assertEqual(response.headers['Accept-Ranges'], 'bytes')
        self.assertIn('zip-v1-', response.headers['ETag'])
        self.assertEqual(await response.read(), b'')
        self.started.assert_not_awaited()
        self.validator.assert_not_awaited()
        self.assertEqual(self.offsets, [])

    async def test_if_range_mismatch_returns_full_200_not_mixed_partial(self):
        response = await self.client.get(self.url, headers={'Range':'bytes=100-', 'If-Range':'"other-archive"'})
        self.assertEqual(response.status, 200)
        self.assertNotIn('Content-Range', response.headers)
        payload = await response.read()
        self.assertTrue(payload.startswith(b'PK\x03\x04'))
        self.assertEqual(len(payload), zip_size(self.members))

    async def test_invalid_and_multi_ranges_return_416_with_total(self):
        for value in ('bytes=999999999-', 'bytes=0-1,4-5', 'bytes=-0'):
            response = await self.client.get(self.url, headers={'Range':value})
            self.assertEqual(response.status, 416)
            self.assertEqual(response.headers['Content-Range'], f'bytes */{zip_size(self.members)}')
        self.assertEqual(self.offsets, [])

    async def test_suffix_only_probe_is_not_full_batch_completion(self):
        response = await self.client.get(self.url, headers={'Range':'bytes=-22'})
        self.assertEqual(response.status, 206)
        self.assertEqual(len(await response.read()), 22)
        self.complete.assert_not_awaited()

    async def test_changed_source_is_rejected_before_partial_response(self):
        self.validator.side_effect = ValueError('Source changed: do not append')
        response = await self.client.get(self.url, headers={'Range':'bytes=100-'})
        self.assertEqual(response.status, 409)
        self.assertIn('Source changed', await response.text())
        self.assertEqual(self.offsets, [])
        self.complete.assert_not_awaited()

    async def test_interrupted_response_then_resume_keeps_data_and_skips_prior_source_bytes(self):
        import asyncio
        from aiohttp import ClientPayloadError
        from app.resume import CHECKPOINT_BYTES
        # Large enough to persist a 4 MiB CRC checkpoint before the interruption.
        self.data = b'0123456789abcdef'*(1024*1024)
        self.members[0].item.size = len(self.data)
        first = bytearray()
        async def interrupt(job, current, total):
            if current > 7*1024**2:
                raise ConnectionResetError('Simulated interrupted Wi-Fi transfer')
        self.lan.on_progress = interrupt
        response = await self.client.get(self.url)
        try:
            while True:
                block = await response.content.read(128*1024)
                if not block:
                    break
                first.extend(block)
        except ClientPayloadError:
            pass
        finally:
            response.release()
        self.assertGreater(len(first), CHECKPOINT_BYTES)
        self.assertLess(len(first), zip_size(self.members))
        await asyncio.sleep(0)
        self.failed.assert_awaited_once()
        self.complete.assert_not_awaited()
        self.lan.on_progress = self.progress
        self.offsets.clear()
        response = await self.client.get(self.url, headers={'Range':f'bytes={len(first)}-'})
        self.assertEqual(response.status, 206)
        rest = await response.read()
        self.assertGreater(self.offsets[0], 0)
        self.assertLess(len(first)-self.offsets[0], CHECKPOINT_BYTES+1024**2)
        with __import__('zipfile').ZipFile(io.BytesIO(first+rest)) as archive:
            self.assertEqual(archive.read('Episode 10.mkv'), self.data)
            self.assertIsNone(archive.testzip())
        await asyncio.sleep(0)
        self.complete.assert_awaited_once()
