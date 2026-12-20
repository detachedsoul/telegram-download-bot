"""Private-LAN, persistent reusable bearer links for bounded-memory ZIP streaming."""
from __future__ import annotations
import asyncio
import html
import json
import os
from pathlib import Path
import ipaddress
import secrets
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import quote, urlparse
from aiohttp import web
from .streaming import Member, stream_zip, zip_size
from .core import Item
from .resume import Checkpoints, parse_range, zip_range

NETWORKS = tuple(ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def private_ipv4(value, allow_loopback=False):
    try:
        address = ipaddress.ip_address(value)
        return address.version == 4 and (any(address in net for net in NETWORKS) or (allow_loopback and address.is_loopback))
    except ValueError:
        return False


def lan_base_url(configured, port):
    if configured:
        parsed = urlparse(configured.strip())
        try:
            valid = (parsed.scheme == 'http' and private_ipv4(parsed.hostname or '') and parsed.port == port
                     and not parsed.username and not parsed.password and parsed.path in ('', '/')
                     and not parsed.query and not parsed.fragment)
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(f"LAN_BASE_URL must be http://YOUR_PRIVATE_IPV4:{port}, without a path, login, or query.")
        return configured.strip().rstrip('/')
    try:
        addresses = {entry[4][0] for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
                     if private_ipv4(entry[4][0])}
    except OSError:
        addresses = set()
    # Multiple interfaces (VPN, Docker, Hyper-V) are ambiguous; prefer manual config.
    if len(addresses) != 1:
        raise ValueError(f"Cannot reliably choose the Wi-Fi address. In .env set LAN_BASE_URL=http://YOUR_WIFI_IPV4:{port} (find IPv4 under Wireless LAN adapter Wi-Fi in ipconfig), then restart.")
    return f"http://{next(iter(addresses))}:{port}"


@dataclass
class LanJob:
    token: str
    members: list[Member]
    name: str
    source_id: int
    revision: int
    expires: float
    owner: int
    used: bool = False
    completed: bool = False
    active: bool = False
    entity: object = field(default=None, repr=False)


class LanServer:
    def __init__(self, on_start, reader, on_progress, on_complete, on_failure, ttl_seconds=0, storage_path=None, on_validate=None, on_partial=None):
        self.on_start = on_start
        self.reader = reader
        self.on_progress = on_progress
        self.on_complete = on_complete
        self.on_failure = on_failure
        self.ttl_seconds = ttl_seconds
        self.on_validate = on_validate
        self.on_partial = on_partial
        self.jobs = {}
        self.storage_path = Path(storage_path) if storage_path else None
        self.checkpoints = Checkpoints(self.storage_path.parent / 'zip-checkpoints' if self.storage_path else None)
        if self.storage_path and self.storage_path.exists():
            for record in json.loads(self.storage_path.read_text(encoding="utf-8")):
                record["members"] = [Member(Item(**member["item"]), member["name"]) for member in record["members"]]
                job = LanJob(**record)
                if not job.expires or job.expires > time.time():
                    self.jobs[job.token] = job
        self.ready = False
        self.runner = None
        self.app = web.Application(client_max_size=1024)
        self.app.add_routes([web.get('/health', self.health), web.get('/batch/{token}', self.landing),
                             web.get('/download/{token}', self.download)])

    def persist(self):
        if not self.storage_path:
            return
        records = [{"token": j.token, "members": [{"item": m.item.to_dict(), "name": m.name} for m in j.members],
            "name": j.name, "source_id": j.source_id, "revision": j.revision,
            "expires": j.expires, "owner": j.owner} for j in self.jobs.values()]
        tmp = self.storage_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(records, ensure_ascii=False), encoding='utf-8')
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.storage_path)

    def invalidate(self):
        self.jobs.clear()
        self.checkpoints.clear()
        self.persist()

    @property
    def waiting(self):
        return sum(not job.active and (not job.expires or job.expires > time.time()) for job in self.jobs.values())

    def issue(self, members, name, source_id, revision, owner):
        if not self.ready:
            raise ValueError("The local download server is not listening. Check the bot terminal, then restart it.")
        zip_size(members)
        self.jobs = {token: job for token, job in self.jobs.items() if not job.expires or job.expires > time.time()}
        token = secrets.token_urlsafe(32)
        job = LanJob(token, members, name, source_id, revision, time.time()+self.ttl_seconds if self.ttl_seconds else 0, owner)
        self.jobs[token] = job
        self.persist()
        return job

    async def start(self, host, port):
        self.runner = web.AppRunner(self.app, access_log=None)  # Never log bearer-link paths.
        await self.runner.setup()
        try:
            await web.TCPSite(self.runner, host, port).start()
        except BaseException:
            await self.runner.cleanup()
            self.runner = None
            raise
        self.ready = True

    async def stop(self):
        self.ready = False
        if self.runner:
            await self.runner.cleanup()
            self.runner = None

    def check_peer(self, request):
        # Ignore spoofable X-Forwarded-For/Forwarded headers. No reverse proxy/public access.
        if not private_ipv4(request.remote or '', allow_loopback=True):
            raise web.HTTPForbidden(text="Local network access only.")

    def lookup(self, request):
        self.check_peer(request)
        job = self.jobs.get(request.match_info['token'])
        if job is None or (job.expires and job.expires <= time.time()):
            raise web.HTTPGone(text="This download link expired or was revoked. Request a new link with /save in your bot.")
        return job

    async def health(self, request):
        self.check_peer(request)
        return web.Response(text="Telegram Batch Desk Wi-Fi server is reachable. Open your private bot's batch link to download.",
                            headers={'Cache-Control': 'no-store'})

    async def landing(self, request):
        job = self.lookup(request)
        mib = zip_size(job.members)/1024**2
        lifetime = "No automatic expiry. Reuse this link to retry or re-download this exact batch." if not job.expires else f"New downloads can start for {max(1, int((job.expires-time.time())/60))} more minute(s). Expiry does not interrupt a running download."
        page = f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Your Wi-Fi ZIP</title><style>body{{font:17px system-ui;background:#101b2d;color:#edf4ff;margin:0;padding:32px 22px}}main{{max-width:520px;margin:7vh auto}}small{{color:#7ee6cf}}h1{{font-size:34px}}p{{line-height:1.6;color:#b9c9df}}a{{display:block;padding:18px;background:#7ee6cf;color:#101b2d;border-radius:12px;text-decoration:none;text-align:center;font-weight:700}}.name{{overflow-wrap:anywhere}}footer{{margin-top:28px;font-size:14px;color:#95a9c5}}</style>
<main><small>TELEGRAM BATCH DESK · LOCAL WI-FI</small><h1>One ZIP. Direct to your device.</h1>
<p class="name">{html.escape(job.name)}</p><p>{len(job.members)} file(s) · {mib:.1f} MiB · Streaming from your computer. The complete ZIP is not stored there.</p>
<a href="/download/{job.token}" download>Download ZIP over Wi-Fi</a>
<p>Keep your computer running and both devices on the same trusted Wi-Fi. {lifetime}</p>
<footer>On iPhone, open this link in Chrome (your normal browser), not a Telegram in-app preview. Check Chrome’s Downloads and use its Resume/Retry control if offered. The server supports resuming via HTTP byte ranges; reopening a link can start a new download instead. Keep the same partial download and link. Chrome/iOS controls saving and whether it can resume. Never share this private link.</footer></main></html>'''
        return web.Response(text=page, content_type='text/html', headers={
            'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})

    async def download(self, request):
        job = self.lookup(request)
        total = zip_size(job.members)
        # Token identifies an immutable member/name/layout snapshot. Format v1 is
        # byte-identical to old v1.7 archives; source identities are revalidated.
        etag = f'"zip-v1-{job.token}"'
        headers = {
            'Content-Type': 'application/zip', 'Content-Length': str(total),
            'Content-Disposition': f"attachment; filename=\"batch.zip\"; filename*=UTF-8''{quote(job.name, safe='')}",
            'Cache-Control': 'private, no-cache', 'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff', 'Accept-Ranges': 'bytes', 'ETag': etag}
        if request.method == 'HEAD':
            return web.Response(headers=headers)
        first, last = 0, total-1
        partial = False
        range_header = request.headers.get('Range')
        # Unknown/weak/date If-Range validators conservatively return the full ZIP.
        if range_header and request.headers.get('If-Range', etag) == etag:
            try:
                first, last = parse_range(range_header, total)
            except ValueError:
                raise web.HTTPRequestRangeNotSatisfiable(text='Invalid/unsatisfiable single byte range.',
                    headers={'Content-Range': f'bytes */{total}', 'Accept-Ranges': 'bytes', 'ETag': etag})
            partial = True
            headers['Content-Range'] = f'bytes {first}-{last}/{total}'
            headers['Content-Length'] = str(last-first+1)
        if job.active:
            raise web.HTTPConflict(text="This ZIP is already being transferred. Wait or cancel the active download.")
        job.active = True
        job.completed = False
        job.entity = None
        started = False
        try:
            await self.on_start(job)
            started = True
            if self.on_validate:
                await self.on_validate(job)  # Reject changed/unavailable sources before ZIP headers.
        except BaseException as exc:
            job.active = False
            if started and self.on_failure:
                await self.on_failure(job)
            if isinstance(exc, ValueError):
                raise web.HTTPConflict(text=str(exc))
            raise
        job.used = True
        response = web.StreamResponse(status=206 if partial else 200, headers=headers)
        sent = 0
        iterator = None
        try:
            await response.prepare(request)
            iterator = zip_range(job.members, lambda member, offset: self.reader(job, member, offset),
                                 self.checkpoints, job.token, first, last)
            async for chunk in iterator:
                await response.write(chunk)
                sent += len(chunk)
                await self.on_progress(job, first+sent, total)
            if sent != last-first+1:
                raise ValueError('ZIP range length verification failed.')
            await response.write_eof()
            self.checkpoints.record_written(job.token, first, first+sent-1)
            # A suffix probe alone must not mark an entire batch complete. The
            # server must have written all archive positions, possibly in ranges.
            if last == total-1 and self.checkpoints.covered(job.token, total):
                await self.on_complete(job)
            elif self.on_partial:
                await self.on_partial(job)
            return response
        except BaseException as exc:
            if request.transport:
                request.transport.close()
            if iterator is not None:
                await iterator.aclose()
                iterator = None
            # Written bytes are not proof of disk saving/client receipt. They only
            # support conservative server-side coverage tracking for skip receipts.
            self.checkpoints.record_written(job.token, first, first+sent-1)
            if not job.completed:
                await self.on_failure(job)
            if isinstance(exc, asyncio.CancelledError):
                raise
            # Headers were already sent: a closed/truncated HTTP body tells the
            # browser this is resumable, without logging private bearer URLs.
            if response.prepared:
                return response
            raise
        finally:
            job.active = False
            if iterator is not None:
                await iterator.aclose()
