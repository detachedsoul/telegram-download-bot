import io
import random
import tempfile
import unittest
import zipfile
from pathlib import Path
from app.core import Item
from app.resume import Checkpoints, CHECKPOINT_BYTES, parse_range, zip_range, layout
from app.streaming import Member, PART_SIZE, stream_zip, zip_size


class RangeParsingTests(unittest.TestCase):
    def test_open_bounded_suffix_and_clipped_end(self):
        for header, expected in [('bytes=0-', (0, 99)), ('bytes=20-29', (20, 29)),
                                 ('bytes=-10', (90, 99)), ('bytes=-999', (0, 99)),
                                 ('bytes=90-999', (90, 99))]:
            self.assertEqual(parse_range(header, 100), expected)

    def test_bad_ranges_are_rejected(self):
        for header in ('bytes=', 'bytes=-', 'bytes=0-1,4-5', 'bytes=100-', 'bytes=5-2',
                       'bytes=-0', 'nibbles=0-', 'bytes=a-', 'bytes=1.5-2'):
            with self.subTest(header=header), self.assertRaises(ValueError):
                parse_range(header, 100)


class ResumeZipTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Checkpoints(Path(self.temp.name)/'checkpoints')
        self.token = 'test-resume-token-123456'
        self.payload = {'naruto episode 10_1080p.mkv': b'0123456789'*11, '📚 Notes.txt': b'hello world', 'empty.txt': b''}
        self.members = [Member(Item(n, name, len(value), '2026-12-11T12:34:56+00:00'), name)
                        for n, (name, value) in enumerate(self.payload.items(), 1)]
        self.calls = []

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def reader(self, member, offset=0):
        self.calls.append((member.name, offset))
        value = self.payload[member.name]
        for start in range(offset, len(value), PART_SIZE):
            yield value[start:start+PART_SIZE]

    async def collect(self, start=0, end=None, store=None):
        return b''.join([chunk async for chunk in zip_range(self.members, self.reader,
                             store or self.store, self.token, start, end)])

    async def test_full_archive_matches_previous_streamer_byte_for_byte(self):
        expected = b''.join([chunk async for chunk in stream_zip(self.members, lambda m: self.reader(m))])
        actual = await self.collect()
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual), zip_size(self.members))
        with zipfile.ZipFile(io.BytesIO(actual)) as archive:
            self.assertIsNone(archive.testzip())
            for name, data in self.payload.items():
                self.assertEqual(archive.read(name), data)

    async def test_all_start_offsets_match_expected_suffix(self):
        expected = await self.collect()
        for start in range(len(expected)):
            actual = await self.collect(start)
            self.assertEqual(actual, expected[start:], f'bad suffix at {start}')

    async def test_bounded_ranges_match_without_prior_checkpoints(self):
        expected = await self.collect()
        rng = random.Random(1234)
        for _ in range(120):
            start = rng.randrange(len(expected))
            end = rng.randrange(start, len(expected))
            actual = await self.collect(start, end, Checkpoints())
            self.assertEqual(actual, expected[start:end+1], (start, end))

    async def test_header_range_fetches_no_source_bytes(self):
        await self.collect(0, 10)
        self.assertEqual(self.calls, [])

    async def test_resumed_bytes_join_prefix_to_valid_zip(self):
        expected = await self.collect()
        for split in (1, 38, 70, 165, len(expected)-12):
            first = await self.collect(0, split-1)
            second = await self.collect(split, store=Checkpoints(self.store.root))
            joined = first+second
            self.assertEqual(joined, expected)
            with zipfile.ZipFile(io.BytesIO(joined)) as archive:
                self.assertIsNone(archive.testzip())

    async def test_mid_file_resume_replays_less_than_checkpoint_interval_plus_one_chunk(self):
        size = 11*1024**2
        self.payload = {'large.mkv': b'x'*size, 'next.txt': b'end'}
        self.members = [Member(Item(1,'large.mkv',size,'2026-12-11'),'large.mkv'),
                        Member(Item(2,'next.txt',3,'2026-12-11'),'next.txt')]
        entries, _ = layout(self.members)
        source_at_split = 7*1024**2+123
        split = entries[0][2]+source_at_split
        first = await self.collect(0, split-1)
        self.calls.clear()
        remaining = await self.collect(split, store=Checkpoints(self.store.root))
        self.assertEqual(self.calls[0], ('large.mkv', CHECKPOINT_BYTES))
        self.assertLess(source_at_split-self.calls[0][1], CHECKPOINT_BYTES+PART_SIZE)
        with zipfile.ZipFile(io.BytesIO(first+remaining)) as archive:
            self.assertEqual(archive.read('large.mkv'), self.payload['large.mkv'])
            self.assertIsNone(archive.testzip())

    async def test_finished_earlier_members_are_not_downloaded_again_on_resume(self):
        expected = await self.collect()
        entries, _ = layout(self.members)
        split = entries[1][2]+2
        self.calls.clear()
        suffix = await self.collect(split)
        self.assertEqual(suffix, expected[split:])
        self.assertNotIn(self.members[0].name, [name for name, offset in self.calls])

    async def test_central_directory_resume_needs_no_source_bytes_with_final_crcs(self):
        expected = await self.collect()
        _, start = layout(self.members)
        self.calls.clear()
        self.assertEqual(await self.collect(start), expected[start:])
        self.assertEqual(self.calls, [])

    async def test_checkpoint_storage_contains_no_source_payload(self):
        await self.collect()
        value = next(self.store.root.glob('*.json')).read_text()
        self.assertNotIn('hello world', value)
        self.assertNotIn('0123456789', value)
        self.assertLess(len(value), 1024)

    async def test_short_source_is_rejected(self):
        self.payload[self.members[0].name] = b'bad'
        with self.assertRaisesRegex(ValueError, 'ended early'):
            await self.collect()

    async def test_conflicting_crc_checkpoints_are_rejected(self):
        self.store.put(self.token, 0, 512, 123)
        with self.assertRaisesRegex(ValueError, 'no longer match'):
            self.store.put(self.token, 0, 512, 456)

    async def test_written_coverage_merges_and_survives_restart(self):
        self.store.record_written(self.token, 0, 10)
        self.store.record_written(self.token, 8, 20)
        self.assertFalse(self.store.covered(self.token, 30))
        self.store.record_written(self.token, 21, 29)
        restored = Checkpoints(self.store.root)
        self.assertTrue(restored.covered(self.token, 30))
        self.assertEqual(restored.state(self.token)['coverage'], [[0,29]])

    async def test_cancel_closes_source(self):
        closed = []
        async def reader(member, offset):
            try:
                yield b'0'*50
                yield b'0'*60
            finally:
                closed.append(True)
        iterator = zip_range(self.members, reader, self.store, self.token)
        await anext(iterator)
        await anext(iterator)
        await iterator.aclose()
        self.assertEqual(closed, [True])

    async def test_revocation_clears_small_checkpoint_metadata(self):
        await self.collect()
        self.assertTrue(list(self.store.root.iterdir()))
        self.store.clear()
        self.assertEqual(list(self.store.root.iterdir()), [])

class ResumeMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_64_mib_resumable_generator_has_bounded_content_memory(self):
        import tracemalloc
        size = 64*1024**2
        members = [Member(Item(1, 'large.mkv', size, '2026-12-11'), 'large.mkv')]
        store = Checkpoints()
        async def reader(member, offset):
            chunk = b'a'*PART_SIZE
            for _ in range(offset, size, PART_SIZE):
                yield chunk
        tracemalloc.start()
        try:
            written = 0
            async for chunk in zip_range(members, reader, store, 'memory-test-token-123'):
                written += len(chunk)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(written, zip_size(members))
        self.assertLess(peak, 8*1024**2)

if __name__ == '__main__':
    unittest.main()
