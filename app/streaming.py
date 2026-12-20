"""Bounded-buffer ZIP (STORE) generation and Telegram upload helpers.

The ZIP iterator never writes to disk itself; callers choose its sink (HTTP stream,
Telegram upload, or opt-in laptop-mode file writer). ZIP data descriptors allow CRCs to be written after file data. Sizes are known
from Telegram metadata, so the final archive size and upload part count are
computed before transfer. Classic ZIP limits are enforced before any I/O.
"""
from __future__ import annotations
import hashlib
import struct
import zlib
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime
from typing import AsyncIterator, Callable
from telethon import functions, helpers, types
from .core import Item, safe_name

PART_SIZE = 512 * 1024
# Conservative standard-account cap: 4,000 parts of 512 KiB.
MAX_UPLOAD_BYTES = PART_SIZE * 4000
SMALL_UPLOAD_LIMIT = 10 * 1024**2


@dataclass(frozen=True)
class Member:
    item: Item
    name: str


def zip_size(members: list[Member]) -> int:
    if not members or len(members) > 65535:
        raise ValueError("A ZIP needs 1–65,535 files. Reduce the batch size.")
    seen = set()
    total = 22
    for member in members:
        name = member.name
        encoded = name.encode("utf-8")
        if name != safe_name(name) or name.casefold() in seen:
            raise ValueError("Unsafe or duplicate output name. Rebuild the filename preview.")
        seen.add(name.casefold())
        if not 0 <= member.item.size < 0xffffffff or len(encoded) > 65535:
            raise ValueError("This file exceeds streaming ZIP format limits.")
        total += 92 + 2*len(encoded) + member.item.size
    if total >= 0xffffffff:
        raise ValueError("This archive exceeds classic ZIP limits; reduce /batchsize.")
    return total


def dos_timestamp(value: str):
    try:
        date = datetime.fromisoformat(value)
        if not 1980 <= date.year <= 2107:
            raise ValueError()
    except (ValueError, TypeError):
        date = datetime(1980, 1, 1)
    return (date.hour << 11) | (date.minute << 5) | (date.second // 2), ((date.year - 1980) << 9) | (date.month << 5) | date.day


async def stream_zip(members: list[Member], reader: Callable) -> AsyncIterator[bytes]:
    """Yield a standard, uncompressed UTF-8 ZIP without seeking or a temp file."""
    expected = zip_size(members)
    offset = 0
    directory = []  # Only metadata, never file data.
    flags = 0x0808  # UTF-8 filenames + trailing CRC/size data descriptor.
    for member in members:
        name = member.name.encode("utf-8")
        size = member.item.size
        time, date = dos_timestamp(member.item.date)
        local_offset = offset
        header = struct.pack("<IHHHHHIIIHH", 0x04034b50, 20, flags, 0, time, date, 0, 0, 0, len(name), 0) + name
        yield header
        offset += len(header)
        crc, actual = 0, 0
        async with aclosing(reader(member)) as data:
            async for chunk in data:
                if not chunk:
                    continue
                actual += len(chunk)
                if actual > size:
                    raise ValueError(f"Size check failed for {member.name}; re-scan before retrying.")
                crc = zlib.crc32(chunk, crc)
                offset += len(chunk)
                yield chunk
        if actual != size:
            raise ValueError(f"Size check failed for {member.name}; re-scan before retrying.")
        descriptor = struct.pack("<IIII", 0x08074b50, crc & 0xffffffff, size, size)
        yield descriptor
        offset += len(descriptor)
        entry = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014b50, (3 << 8) | 20, 20, flags, 0,
            time, date, crc & 0xffffffff, size, size, len(name), 0, 0, 0, 0, 0o100600 << 16, local_offset) + name
        directory.append(entry)
    directory_offset = offset
    for entry in directory:
        yield entry
        offset += len(entry)
    trailer = struct.pack("<IHHHHIIH", 0x06054b50, 0, 0, len(members), len(members), offset-directory_offset, directory_offset, 0)
    if offset + len(trailer) != expected:
        raise ValueError("Streaming archive length verification failed.")
    yield trailer


async def upload_stream(client, chunks: AsyncIterator[bytes], size: int, name: str, progress=None):
    """Upload ordered chunks with a bounded part buffer, not BytesIO/tempfile.

    Telegram needs size/part count up front. The complete archive is never
    materialized here. Network interruptions invalidate this attempt; retry
    starts a new upload. Unsent upload parts remain subject to Telegram expiry.
    """
    if not 0 < size <= MAX_UPLOAD_BYTES:
        raise ValueError("Streaming output exceeds the conservative Telegram upload limit; reduce /batchsize.")
    big = size > SMALL_UPLOAD_LIMIT
    part_count = (size + PART_SIZE - 1) // PART_SIZE
    file_id = helpers.generate_random_long()
    checksum = hashlib.md5(usedforsecurity=False)
    buffer = bytearray()
    read = sent = part = 0

    async def send(block):
        nonlocal sent, part
        if big:
            request = functions.upload.SaveBigFilePartRequest(file_id, part, part_count, block)
        else:
            checksum.update(block)
            request = functions.upload.SaveFilePartRequest(file_id, part, block)
        if not await client(request):
            raise ValueError("Telegram rejected an upload part. Retry later; no completion receipt was recorded.")
        sent += len(block)
        part += 1
        if progress:
            await progress(sent, size)

    async with aclosing(chunks) as source:
        async for chunk in source:
            if len(chunk) > PART_SIZE:
                raise ValueError("Input stream exceeded its bounded chunk size.")
            read += len(chunk)
            if read > size:
                raise ValueError("The source produced more bytes than expected; re-scan and retry.")
            buffer.extend(chunk)
            if len(buffer) >= PART_SIZE:
                block = bytes(buffer[:PART_SIZE])
                del buffer[:PART_SIZE]
                await send(block)
    if read != size:
        raise ValueError("The source produced fewer bytes than expected; re-scan and retry.")
    if buffer:
        await send(bytes(buffer))
    if part != part_count or sent != size:
        raise ValueError("Upload part-count verification failed.")
    if big:
        return types.InputFileBig(file_id, part_count, name)
    return types.InputFile(file_id, part_count, name, checksum.hexdigest())
