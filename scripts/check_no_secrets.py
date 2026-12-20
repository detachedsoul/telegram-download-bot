"""Offline guard against publishing common Telegram credentials/runtime data.

Checks the Git index by default, or every reachable commit with --history.
Never prints matched values. Heuristic only: not a substitute for human review,
GitHub secret scanning, or rotating credentials that have been disclosed.
"""
from __future__ import annotations
import argparse
from pathlib import PurePosixPath
import re
import subprocess
import sys

PATTERNS = (
    ('Telegram bot token', re.compile(rb'(?<![A-Za-z0-9_])\d{6,12}:[A-Za-z0-9_-]{30,}(?![A-Za-z0-9_])')),
    ('configured API hash', re.compile(rb'(?im)^\s*(?:TELEGRAM_API_HASH|API_HASH|api_hash)\s*=\s*[\x22\x27]?[0-9a-f]{32}(?:[\x22\x27\s#]|$)')),
    ('embedded account StringSession', re.compile(rb'StringSession\(\s*[\x22\x27][A-Za-z0-9_+=/\-]{100,}')),
    ('private key block', re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----')),
)


def forbidden_path(value: str) -> bool:
    path = PurePosixPath(value)
    name = path.name.lower()
    if name in {'.env.example', '.env.template'}:
        return False
    return (name == '.env' or name.startswith('.env.') or '.session' in name
            or any(part.lower() in {'data', 'downloads', 'zip-checkpoints', '.venv'} for part in path.parts)
            or path.suffix.lower() in {'.sqlite', '.sqlite3', '.db', '.pem', '.key', '.p12', '.pfx'})


def git(*args: str) -> bytes:
    return subprocess.check_output(['git', *args], stderr=subprocess.PIPE)


def index_entries():
    for record in git('ls-files', '--stage', '-z').split(b'\0'):
        if not record:
            continue
        metadata, path = record.split(b'\t', 1)
        mode, oid, stage = metadata.decode().split()
        yield path.decode('utf-8', 'surrogateescape'), oid


def history_entries():
    # Tree checks catch a forbidden name even if its blob appears elsewhere too.
    for commit in git('rev-list', '--all').decode().splitlines():
        for record in git('ls-tree', '-r', '-z', '--full-tree', commit).split(b'\0'):
            if not record:
                continue
            metadata, path = record.split(b'\t', 1)
            mode, kind, oid = metadata.decode().split()
            if kind == 'blob':
                yield path.decode('utf-8', 'surrogateescape'), oid


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', action='store_true', help='scan all reachable commits, including tags')
    args = parser.parse_args()
    seen_blobs, seen_paths, problems = set(), set(), set()
    try:
        for path, oid in history_entries() if args.history else index_entries():
            seen_paths.add(path)
            if forbidden_path(path):
                problems.add((path, 'sensitive runtime/credential path'))
            if oid in seen_blobs:
                continue
            seen_blobs.add(oid)
            data = git('cat-file', 'blob', oid)
            for label, pattern in PATTERNS:
                if pattern.search(data):
                    problems.add((path, label))
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f'Cannot inspect Git data ({type(exc).__name__}); run inside a Git checkout with Git installed.', file=sys.stderr)
        return 2
    if problems:
        for path, rule in sorted(problems):
            print(f'BLOCKED: {path!r} — {rule}', file=sys.stderr)
        print('Matched secret values are intentionally not displayed. Remove/rotate secrets before publishing.', file=sys.stderr)
        return 1
    print(f'No matching secret patterns or forbidden paths in {len(seen_blobs)} unique blobs / {len(seen_paths)} paths.')
    print('This is a heuristic source check, not a security audit or guarantee.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
