import asyncio
import hashlib
import io
import tracemalloc
import unittest
import zipfile
from types import SimpleNamespace
from telethon import functions, types
from app.core import Item
from app.streaming import Member, PART_SIZE, MAX_UPLOAD_BYTES, stream_zip, upload_stream, zip_size


class StreamingTests(unittest.IsolatedAsyncioTestCase):
    def members(self, payloads):
        return [Member(Item(i, name, len(data), '2026-12-11T12:34:56+00:00'), name)
                for i, (name, data) in enumerate(payloads.items(), 1)]

    async def archive(self, payloads):
        members = self.members(payloads)
        async def reader(member):
            data = payloads[member.name]
            for i in range(0, len(data), 7):
                yield data[i:i+7]
        result = b''.join([chunk async for chunk in stream_zip(members, reader)])
        self.assertEqual(len(result), zip_size(members))
        return result

    async def test_standard_zip_reader_accepts_streamed_archive(self):
        payloads = {'Lesson 1.pdf': b'content here', 'Notes.txt': b'hello world'}
        result = await self.archive(payloads)
        with zipfile.ZipFile(io.BytesIO(result)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), list(payloads))
            for name, data in payloads.items():
                self.assertEqual(z.read(name), data)
                self.assertEqual(z.getinfo(name).compress_type, zipfile.ZIP_STORED)

    async def test_unicode_and_empty_file_inside_zip(self):
        payloads = {'📚_Résumé.pdf': b'example', 'empty.txt': b''}
        result = await self.archive(payloads)
        with zipfile.ZipFile(io.BytesIO(result)) as z:
            self.assertEqual(z.read('📚_Résumé.pdf'), b'example')
            self.assertEqual(z.read('empty.txt'), b'')
            self.assertIsNone(z.testzip())

    async def test_short_source_is_rejected(self):
        members = [Member(Item(1, 'a.pdf', 5, '2026-12-11'), 'a.pdf')]
        async def reader(member):
            yield b'abc'
        with self.assertRaisesRegex(ValueError, 'Size check failed'):
            _ = [chunk async for chunk in stream_zip(members, reader)]

    async def test_long_source_is_rejected(self):
        members = [Member(Item(1, 'a.pdf', 2, '2026-12-11'), 'a.pdf')]
        async def reader(member):
            yield b'abc'
        with self.assertRaisesRegex(ValueError, 'Size check failed'):
            _ = [chunk async for chunk in stream_zip(members, reader)]

    async def test_small_upload_md5_order_and_tail(self):
        data = b'a' * PART_SIZE + b'bc' * 13
        requests = []
        async def client(request):
            requests.append(request)
            return True
        async def chunks():
            for i in range(0, len(data), 1024):
                yield data[i:i+1024]
        handle = await upload_stream(client, chunks(), len(data), 'archive.zip')
        self.assertIsInstance(handle, types.InputFile)
        self.assertEqual(handle.parts, 2)
        self.assertEqual(handle.md5_checksum, hashlib.md5(data, usedforsecurity=False).hexdigest())
        self.assertEqual(b''.join(request.bytes for request in requests), data)
        self.assertEqual([r.file_part for r in requests], [0, 1])
        self.assertTrue(all(isinstance(r, functions.upload.SaveFilePartRequest) for r in requests))

    async def test_exact_multiple_has_no_empty_part(self):
        requests = []
        async def client(request):
            requests.append(request)
            return True
        async def chunks():
            yield b'x' * PART_SIZE
        handle = await upload_stream(client, chunks(), PART_SIZE, 'file.bin')
        self.assertEqual(handle.parts, 1)
        self.assertEqual(len(requests), 1)

    async def test_upload_rejects_wrong_length(self):
        async def client(request):
            return True
        for expected, value in ((5, b'a'), (1, b'abc')):
            async def chunks():
                yield value
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, 'bytes than expected'):
                await upload_stream(client, chunks(), expected, 'bad.bin')

    async def test_rejected_part_closes_source(self):
        closed = []
        async def client(request):
            return False
        async def chunks():
            try:
                yield b'a' * PART_SIZE
            finally:
                closed.append(True)
        with self.assertRaisesRegex(ValueError, 'rejected an upload part'):
            await upload_stream(client, chunks(), PART_SIZE, 'bad.bin')
        self.assertEqual(closed, [True])

    async def test_cancellation_closes_nested_zip_reader(self):
        closed = []
        members = [Member(Item(1, 'large.bin', PART_SIZE * 2, '2026-12-11'), 'large.bin')]
        async def reader(member):
            try:
                yield b'a' * PART_SIZE
                yield b'b' * PART_SIZE
            finally:
                closed.append(True)
        async def client(request):
            raise asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await upload_stream(client, stream_zip(members, reader), zip_size(members), 'archive.zip')
        self.assertEqual(closed, [True])

    async def test_synthetic_64_mib_zip_uses_bounded_python_buffer_memory(self):
        # The sink deliberately does NOT keep upload bodies; a real network client
        # similarly sends each part before reading the next one.
        source_size = 64 * 1024**2
        members = [Member(Item(1, 'large.bin', source_size, '2026-12-11'), 'large.bin')]
        total = zip_size(members)
        counters = {'bytes': 0, 'parts': 0}
        async def reader(member):
            chunk = b'x' * PART_SIZE
            for _ in range(source_size // PART_SIZE):
                yield chunk
        async def client(request):
            self.assertIsInstance(request, functions.upload.SaveBigFilePartRequest)
            self.assertEqual(request.file_part, counters['parts'])
            self.assertLessEqual(len(request.bytes), PART_SIZE)
            counters['bytes'] += len(request.bytes)
            counters['parts'] += 1
            return True
        tracemalloc.start()
        try:
            handle = await upload_stream(client, stream_zip(members, reader), total, 'large.zip')
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertIsInstance(handle, types.InputFileBig)
        self.assertEqual(counters['bytes'], total)
        self.assertEqual(counters['parts'], handle.parts)
        self.assertLess(peak, 8*1024**2)  # Generator/uploader Python memory, not whole-process RSS.

    async def test_unsafe_duplicate_and_empty_archives_rejected(self):
        for members in ([], [Member(Item(1, 'a', 1, '2026-12-11'), '../a')],
                        [Member(Item(1, 'a', 1, '2026-12-11'), 'a'), Member(Item(2, 'a', 1, '2026-12-11'), 'A')]):
            with self.assertRaises(ValueError):
                zip_size(members)

    async def test_upload_size_cap_is_checked_before_consuming(self):
        consumed = []
        async def chunks():
            consumed.append(True)
            yield b'a'
        async def client(request):
            return True
        iterator = chunks()
        with self.assertRaisesRegex(ValueError, 'upload limit'):
            await upload_stream(client, iterator, MAX_UPLOAD_BYTES+1, 'large.zip')
        await iterator.aclose()
        self.assertEqual(consumed, [])

if __name__ == '__main__':
    unittest.main()
