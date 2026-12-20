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
        async def reader(job, member):
            yield b'hello'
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

    async def test_used_link_cannot_be_downloaded_twice(self):
        response = await self.client.get('/download/' + self.job.token)
        await response.read()
        again = await self.client.get('/download/' + self.job.token)
        self.assertEqual(again.status, 410)
        self.started.assert_awaited_once()

    async def test_expired_and_unknown_links_fail(self):
        self.job.expires = time.time()-1
        for token in (self.job.token, 'not-a-real-token'):
            response = await self.client.get('/batch/' + token)
            self.assertEqual(response.status, 410)
        self.started.assert_not_awaited()

    async def test_new_link_invalidates_old_one(self):
        self.lan.issue(self.members, 'New.zip', -100123, 1, 123)
        response = await self.client.get('/batch/' + self.job.token)
        self.assertEqual(response.status, 410)

    async def test_busy_or_changed_batch_does_not_consume_link(self):
        self.started.side_effect = ValueError('Operation already running')
        response = await self.client.get('/download/' + self.job.token)
        self.assertEqual(response.status, 409)
        self.assertFalse(self.job.used)
        self.complete.assert_not_awaited()

    async def test_head_request_does_not_trigger_download(self):
        response = await self.client.head('/download/' + self.job.token)
        self.assertEqual(response.status, 405)
        self.started.assert_not_awaited()
        self.assertFalse(self.job.used)

    async def test_partial_range_is_not_supported_or_consumed(self):
        response = await self.client.get('/download/' + self.job.token, headers={'Range':'bytes=100-'})
        self.assertEqual(response.status, 416)
        self.assertFalse(self.job.used)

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

if __name__ == '__main__':
    unittest.main()
