"""Deterministic ZIP byte ranges with small persistent CRC/offset checkpoints.

Only metadata is saved. No source bytes or archive fragments are retained.
The ZIP layout is byte-for-byte compatible with streaming.stream_zip (v1).
"""
from __future__ import annotations
import json
import os
import re
import struct
import zlib
from contextlib import aclosing
from pathlib import Path
from .streaming import Member, dos_timestamp, zip_size

CHECKPOINT_BYTES = 4 * 1024**2
FORMAT_VERSION = 1


class Checkpoints:
    def __init__(self, root=None):
        self.root = Path(root) if root else None
        self.cache = {}
        if self.root:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def state(self, token):
        if not re.fullmatch(r'[A-Za-z0-9_-]{10,100}', token):
            raise ValueError('Invalid checkpoint identity.')
        if token not in self.cache:
            path = self.root / (token + '.json') if self.root else None
            state = json.loads(path.read_text(encoding='utf-8')) if path and path.exists() else {
                'format': FORMAT_VERSION, 'files': {}, 'coverage': []}
            if state.get('format') != FORMAT_VERSION:
                raise ValueError('Unsupported ZIP checkpoint format. Use a new batch link.')
            self.cache[token] = state
        return self.cache[token]

    def save(self, token):
        if not self.root:
            return
        path = self.root / (token + '.json')
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state(token), separators=(',', ':')), encoding='utf-8')
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)

    def nearest(self, token, index, target):
        points = self.state(token)['files'].get(str(index), {})
        offsets = [int(offset) for offset in points if int(offset) <= target]
        offset = max(offsets, default=0)
        return offset, points.get(str(offset), 0)

    def put(self, token, index, offset, crc):
        points = self.state(token)['files'].setdefault(str(index), {})
        value = crc & 0xffffffff
        if str(offset) in points and points[str(offset)] != value:
            raise ValueError('Source bytes no longer match the saved ZIP checkpoint. Do not append to the old download; create a new link.')
        if str(offset) not in points:
            points[str(offset)] = value
            self.save(token)

    def record_written(self, token, first, last):
        if last < first:
            return
        intervals = self.state(token)['coverage'] + [[first, last]]
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        self.state(token)['coverage'] = merged
        self.save(token)

    def covered(self, token, total):
        return any(start == 0 and end >= total-1 for start, end in self.state(token)['coverage'])

    def clear(self):
        self.cache.clear()
        if self.root:
            for path in self.root.glob('*.json'):
                path.unlink()
            for path in self.root.glob('*.tmp'):
                path.unlink()


def parse_range(value, total):
    """One HTTP byte range; reject malformed/multiple/unsatisfiable requests."""
    match = re.fullmatch(r'bytes=([0-9]*)-([0-9]*)', value.strip())
    if not match or not any(match.groups()):
        raise ValueError('Use a single valid byte range.')
    left, right = match.groups()
    if left:
        start = int(left)
        end = min(int(right), total-1) if right else total-1
        if start >= total or start > end:
            raise ValueError('Requested bytes are outside this ZIP.')
    else:
        length = int(right)
        if length <= 0:
            raise ValueError('Suffix length must be positive.')
        start, end = max(0, total-length), total-1
    return start, end


def layout(members):
    zip_size(members)
    entries = []
    offset = 0
    for member in members:
        encoded = member.name.encode('utf-8')
        time, date = dos_timestamp(member.item.date)
        header = struct.pack('<IHHHHHIIIHH', 0x04034b50, 20, 0x0808, 0, time, date,
                             0, 0, 0, len(encoded), 0) + encoded
        data_start = offset + len(header)
        entries.append((member, offset, data_start, header, encoded, time, date))
        offset = data_start + member.item.size + 16
    return entries, offset


def intersect(data, position, start, end):
    first = max(0, start-position)
    last = min(len(data), end-position+1)
    return data[first:last] if first < last else b''


async def zip_range(members, reader, store, token, start=0, end=None):
    """reader(member, source_offset) must start at exactly the supplied offset.

    Ordinary interrupted sequential downloads replay less than ~4 MiB plus a
    source chunk. A first-ever arbitrary seek without CRC checkpoints may need
    earlier bytes to reconstruct ZIP CRC metadata. That is not byte caching.
    """
    total = zip_size(members)
    end = total-1 if end is None else end
    if not 0 <= start <= end < total:
        raise ValueError('Invalid archive range.')
    entries, directory_start = layout(members)
    need_directory = end >= directory_start
    directory = []
    for index, (member, local, data_start, header, encoded, time, date) in enumerate(entries):
        size = member.item.size
        descriptor_start = data_start + size
        if end < local:
            return
        piece = intersect(header, local, start, end)
        if piece:
            yield piece
        if end < data_start:
            return
        needs_data = size > 0 and start < descriptor_start and end >= data_start
        needs_descriptor = start < descriptor_start+16 and end >= descriptor_start
        if not (needs_data or needs_descriptor or need_directory):
            continue
        target = min(size, max(0, start-data_start))
        # A completed earlier file may be skipped using its final CRC alone.
        if start >= descriptor_start:
            target = size
        actual, crc = store.nearest(token, index, target)
        checkpoint_at = actual
        if actual < size:
            async with aclosing(reader(member, actual)) as source:
                async for chunk in source:
                    if not chunk:
                        continue
                    previous = actual
                    actual += len(chunk)
                    if actual > size:
                        raise ValueError(f'Size check failed for {member.name}. Source changed.')
                    crc = zlib.crc32(chunk, crc)
                    if actual == size or actual-checkpoint_at >= CHECKPOINT_BYTES:
                        store.put(token, index, actual, crc)
                        checkpoint_at = actual
                    piece = intersect(chunk, data_start+previous, start, end)
                    if piece:
                        yield piece
                    if end < data_start+actual:
                        return
            if actual != size:
                raise ValueError(f'Size check failed for {member.name}. Source ended early.')
        else:
            store.put(token, index, actual, crc)  # Also records empty-file CRC.
        if actual != size:
            raise ValueError('ZIP source size verification failed.')
        descriptor = struct.pack('<IIII', 0x08074b50, crc & 0xffffffff, size, size)
        piece = intersect(descriptor, descriptor_start, start, end)
        if piece:
            yield piece
        if need_directory:
            directory.append(struct.pack('<IHHHHHHIIIHHHHHII', 0x02014b50, (3 << 8) | 20,
                20, 0x0808, 0, time, date, crc & 0xffffffff, size, size, len(encoded),
                0, 0, 0, 0, 0o100600 << 16, local) + encoded)
        if end < descriptor_start+16:
            return
    position = directory_start
    for entry in directory:
        piece = intersect(entry, position, start, end)
        if piece:
            yield piece
        position += len(entry)
    trailer = struct.pack('<IHHHHIIH', 0x06054b50, 0, 0, len(members), len(members),
                          position-directory_start, directory_start, 0)
    piece = intersect(trailer, position, start, end)
    if piece:
        yield piece
