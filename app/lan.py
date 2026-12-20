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
    def __init__(self, on_start, reader, on_progress, on_complete, on_failure, ttl_seconds=0, storage_path=None):
        self.on_start = on_start
        self.reader = reader
        self.on_progress = on_progress
        self.on_complete = on_complete
        self.on_failure = on_failure
        self.ttl_seconds = ttl_seconds
        self.jobs = {}
        self.storage_path = Path(storage_path) if storage_path else None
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
                             web.get('/download/{token}', self.download, allow_head=False)])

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
<footer>On iPhone, open in Safari. Check Safari's Downloads, then open or save the ZIP in Files. Safari may use iCloud Drive depending on your download settings; choose On My iPhone for local-only storage. Interrupted transfers can retry this same link from the beginning. Never share this private link.</footer></main></html>'''
        return web.Response(text=page, content_type='text/html', headers={
            'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})

    async def download(self, request):
        job = self.lookup(request)
        if 'Range' in request.headers:
            raise web.HTTPRequestRangeNotSatisfiable(text="Streaming downloads cannot resume. Retry the same link as a new full download (discard partial copies).")
        if job.active:
            raise web.HTTPConflict(text="This ZIP is already being transferred. Wait or cancel the active download.")
        job.active = True
        job.completed = False
        job.entity = None
        try:
            await self.on_start(job)  # Atomically reserve the bot's one active operation.
        except BaseException as exc:
            job.active = False
            if isinstance(exc, ValueError):
                raise web.HTTPConflict(text=str(exc))
            raise
        job.used = True
        total = zip_size(job.members)
        response = web.StreamResponse(headers={
            'Content-Type': 'application/zip', 'Content-Length': str(total),
            'Content-Disposition': f"attachment; filename=\"batch.zip\"; filename*=UTF-8''{quote(job.name, safe='')}",
            'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
            'Accept-Ranges': 'none'})
        sent = 0
        iterator = None
        try:
            await response.prepare(request)
            iterator = stream_zip(job.members, lambda member: self.reader(job, member))
            async for chunk in iterator:
                await response.write(chunk)  # Backpressure: do not accumulate the full response.
                sent += len(chunk)
                await self.on_progress(job, sent, total)
            await response.write_eof()
            await self.on_complete(job)
            return response
        except BaseException:
            if request.transport:
                request.transport.close()  # Never append an error message to a partial ZIP.
            if iterator is not None:
                await iterator.aclose()
                iterator = None
            if not job.completed:
                await self.on_failure(job)
            raise
        finally:
            job.active = False
            if iterator is not None:
                await iterator.aclose()
