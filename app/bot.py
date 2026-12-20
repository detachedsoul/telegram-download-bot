"""Owner-only Telegram UI + account-backed downloads. No public HTTP server."""
from __future__ import annotations
import asyncio
import csv
import io
import json
import logging
import os
import re
import shutil
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from telethon import Button, TelegramClient, events, errors, functions, types, utils
from .config import Config
from .core import DEFAULT_PATTERN, Item, build_plan, message_item, safe_name, validate_pattern, telegram_media_key
from .ledger import DeliveryLedger

log = logging.getLogger("batchbot")
HELP = """Your private Telegram batch desk

1. /sources — choose a group, channel, or bot chat you can access
2. /scan 1000 — collect all file messages in its latest 1,000 messages
   /scan all — scan history, up to the configured safety cap
   /scan 2026-12-01 2026-12-11 — inclusive UTC date range
3. /pattern {chat}_{n:03d}_{stem}{ext}
4. /preview — see planned names; /preview full exports the entire list
5. /zip on — ZIP output; /zip off sends separate files
6. /save — review and confirm the whole batch

Individual changes (number comes from /preview):
/rename 3 New filename.pdf
/resetname 3
/replace old text | new text — replace text in every planned name

/batchsize N — set maximum FILES per download job; /batchsize all removes the count cap
/next — confirm the next batch from the current queue
/downloadall — scan source history and confirm the next pending batch
/skipdone on|off — skip files delivered by this service (default on)
/history — count recorded completed files
/account — check the signed-in personal account
/source @username — select a group, channel, or bot directly
/status · /cancel · /clear · /help

Fields: {n:03d}, {stem}, {ext}, {date}, {chat}, {id}.
{ext} includes the dot. Keep it to preserve extensions.
No need to select each file. Scans read Telegram history, not your device's Downloads folder. Only files your account can access are supported. Protected-content sources are not supported. New scans replace the current batch. No automatic deletion or renaming of source messages occurs."""


def human(size):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024


class BatchBot:
    def __init__(self, config):
        self.cfg = config
        self.user = TelegramClient(str(config.data / "account"), config.api_id, config.api_hash,
                                   flood_sleep_threshold=60)
        self.bot = TelegramClient(str(config.data / "bot"), config.api_id, config.api_hash,
                                  flood_sleep_threshold=60)
        self.ledger = DeliveryLedger(config.data / "delivered.sqlite3")
        self.state_path = config.data / "state.json"
        self.state = {"source": None, "items": [], "pattern": DEFAULT_PATTERN,
                      "overrides": {}, "zip": True, "skip_done": True, "batch_size": None, "revision": 0}
        if self.state_path.exists():
            self.state.update(json.loads(self.state_path.read_text(encoding="utf-8")))
        self.sources = []
        self.ui_lock = asyncio.Lock()
        self.task = None
        self.phase = "Idle"
        self.owner = None
        self.control_bot_id = None
        self.last_progress = 0.0
        self.progress_message = None
        self.work_root = config.data / "batches"
        self.work_root.mkdir(exist_ok=True, mode=0o700)

    def persist(self):
        self.state["revision"] += 1
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(self.state_path)

    def items(self):
        return [Item(**item) for item in self.state["items"]]

    def batch_items(self):
        """Selected prefix only; remaining queue entries are never discarded."""
        items = self.items()
        limit = self.state["batch_size"]
        return items[:limit] if limit is not None else items

    def pending_count(self):
        return sum(not self.was_delivered(item) for item in self.items())

    def was_delivered(self, item):
        source = self.state["source"]
        return bool(source and self.ledger.contains(self.owner, source["id"], item))

    def remove_completed(self):
        if not self.state["skip_done"]:
            return 0
        items = self.items()
        pending = [item for item in items if not self.was_delivered(item)]
        skipped = len(items) - len(pending)
        if skipped:
            # Freeze the existing planned filenames before removing completed
            # items. An interrupted batch retry must not renumber remaining files.
            old_plan = {str(item.message_id): name for item, name in zip(items, self.plan())}
            self.state["items"] = [item.to_dict() for item in pending]
            self.state["overrides"] = {str(item.message_id): old_plan[str(item.message_id)] for item in pending}
            self.persist()
        return skipped

    def plan(self):
        return build_plan(self.items(), self.state["pattern"],
                          (self.state["source"] or {}).get("title", "files"), self.state["overrides"])

    async def say(self, text, **kwargs):
        return await self.bot.send_message(self.owner, text, parse_mode=None, **kwargs)

    def busy(self):
        return self.task is not None and not self.task.done()

    def launch(self, coroutine):
        self.task = asyncio.create_task(self.run_job(coroutine))

    async def run_job(self, coroutine):
        self.progress_message = None
        self.last_progress = 0.0
        try:
            await coroutine
        except asyncio.CancelledError:
            await self.say("Cancelled. Previously delivered files remain in this chat. Use /save to retry the batch.")
        except errors.FloodWaitError as exc:
            await self.say(f"Telegram requested a {exc.seconds}-second pause. Try again later; do not repeatedly retry.")
        except Exception as exc:
            # Do not log credentials, message content, paths, or Telegram API request objects.
            log.warning("Job failed: %s", type(exc).__name__)
            if isinstance(exc, ValueError):
                await self.say(str(exc))
            else:
                await self.say(f"Operation failed ({type(exc).__name__}). Check access, disk space, and connection, then retry. No source files were changed.")
        finally:
            self.phase = "Idle"

    async def progress(self, text, force=False):
        self.phase = text
        now = time.monotonic()
        # Reuse one status message; /status always shows the latest exact phase.
        # Even forced stage changes are throttled to avoid Telegram edit limits.
        if self.progress_message is None:
            self.progress_message = await self.say(text)
            self.last_progress = now
        elif now - self.last_progress > 5:
            self.last_progress = now
            try:
                await self.progress_message.edit(text, parse_mode=None)
            except errors.MessageNotModifiedError:
                pass

    async def load_sources(self, query):
        self.phase = "Loading main and archived groups, channels, and bot chats"
        found = {}
        # Query both Telegram folders explicitly; custom folders are filtered
        # views of these chats. Deduplicate pinned/migrated/overlapping entries.
        for folder in (0, 1):
            async for dialog in self.user.iter_dialogs(limit=None, folder=folder, ignore_migrated=True):
                is_bot = bool(getattr(dialog.entity, "bot", False))
                if not (dialog.is_group or dialog.is_channel or is_bot):
                    continue
                if dialog.id == self.control_bot_id:
                    continue  # Do not recursively collect this tool's own outputs.
                title = dialog.name or str(dialog.id)
                username = getattr(dialog.entity, "username", "") or ""
                search = query.strip().lstrip("@").casefold()
                if search not in title.casefold() and search not in username.casefold():
                    continue
                found[dialog.id] = {"id": dialog.id, "title": title, "kind": "bot" if is_bot else "chat",
                                    "protected": bool(getattr(dialog.entity, "noforwards", False))}
        self.sources = sorted(found.values(), key=lambda source: source["title"].casefold())
        await self.source_page(0)

    async def select_source(self, source):
        if source["id"] == self.control_bot_id:
            raise ValueError("This tool's own control bot cannot be a source. Choose the other bot instead.")
        if source.get("protected"):
            raise ValueError("This source is listed for visibility, but Telegram marks it as content-protected. Export is not supported.")
        self.state["source"] = {"id": source["id"], "title": source["title"], "kind": source.get("kind", "chat")}
        self.state["items"], self.state["overrides"] = [], {}
        self.persist()
        await self.say(f"Source: {source['title']}\nUse /scan 1000, /scan all, or /scan START-DATE END-DATE. No individual file selection needed.")

    async def direct_source(self, argument):
        """Resolve a user-supplied Telegram reference, never automatically join."""
        reference = argument.strip()
        if not reference:
            raise ValueError("Use /source @botusername, /source @groupusername, or /source a Telegram group/bot link. Private group invite links require existing membership.")
        invite = None
        if re.fullmatch(r"-?[0-9]+", reference):
            target = int(reference)
        elif re.fullmatch(r"@[A-Za-z0-9_]+", reference):
            target = reference
        else:
            if reference.startswith(("t.me/", "telegram.me/")):
                reference = "https://" + reference
            parsed = urlparse(reference)
            if parsed.scheme != "https" or parsed.netloc.lower() not in ("t.me", "telegram.me"):
                raise ValueError("Use an @username, Telegram group link, or known numeric group ID. Other websites are not supported.")
            parts = [part for part in parsed.path.split("/") if part]
            if parts and parts[0].startswith("+"):
                invite = parts[0][1:]
            elif len(parts) == 2 and parts[0] == "joinchat":
                invite = parts[1]
            elif len(parts) >= 2 and parts[0] == "c" and parts[1].isdigit():
                # Private message links resolve only with an already cached peer.
                target = int("-100" + parts[1])
            elif parts and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", parts[0]):
                target = "@" + parts[0]
            else:
                raise ValueError("Unrecognized Telegram group link. Use its @username or invite link.")
        if invite is not None:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", invite):
                raise ValueError("Invalid Telegram invite link.")
            result = await self.user(functions.messages.CheckChatInviteRequest(invite))
            if not isinstance(result, types.ChatInviteAlready):
                raise ValueError("Telegram did not confirm membership through this invite. Join the group yourself with the signed-in account first, or try its current invite link. The bot does not automatically join groups.")
            entity = result.chat
            # Store the returned access hash in Telethon's persistent entity cache.
            self.user.session.process_entities(result)
        else:
            try:
                entity = await self.user.get_entity(target)
            except ValueError:
                raise ValueError("This account could not resolve that group. Run /sources to refresh its chat cache, then try the group's @username or a current invite link. Private message links and numeric IDs need a cached peer.")
        is_bot = isinstance(entity, types.User) and bool(entity.bot)
        if not isinstance(entity, (types.Chat, types.Channel)) and not is_bot:
            raise ValueError("That reference is not a group, channel, or bot. Ordinary personal chats are not supported.")
        if getattr(entity, "left", False) or getattr(entity, "kicked", False):
            raise ValueError("The signed-in account is not a member of that group/channel. Check /account and join using Telegram first.")
        title = (utils.get_display_name(entity) or getattr(entity, "username", "") or str(entity.id)) if is_bot else entity.title
        await self.select_source({"id": utils.get_peer_id(entity), "title": title, "kind": "bot" if is_bot else "chat",
                                  "protected": bool(getattr(entity, "noforwards", False))})

    async def source_page(self, page):
        if not self.sources:
            return await self.say("No matching groups, channels, or bot chats found in the main or archived lists. Try /sources without a filter, check /account, or use /source GROUP_LINK.")
        page = max(0, min(page, (len(self.sources)-1)//8))
        buttons = [[Button.inline((("[Protected] " if s.get("protected") else "") + ("[Bot] " if s.get("kind") == "bot" else "") + s["title"])[:55], f"src:{s['id']}".encode())]
                   for s in self.sources[page*8:(page+1)*8]]
        nav = []
        if page:
            nav.append(Button.inline("← Previous", f"page:{page-1}".encode()))
        if (page+1)*8 < len(self.sources):
            nav.append(Button.inline("Next →", f"page:{page+1}".encode()))
        if nav:
            buttons.append(nav)
        await self.say(f"Found {len(self.sources)} group(s)/channel(s)/bot chat(s) in main + archive · page {page+1}/{(len(self.sources)+7)//8}\nSearch title or username: /sources search text\nMissing one? /source @username · Verify login: /account\n[Protected] entries are visible but cannot be exported.", buttons=buttons)

    async def source_entity(self):
        source = self.state["source"]
        if not source:
            raise ValueError("Choose a source with /sources first.")
        if source["id"] == self.control_bot_id:
            raise ValueError("The control bot cannot be used as a source. Choose the other bot with /source @username.")
        entity = await self.user.get_entity(source["id"])
        if getattr(entity, "noforwards", False):
            raise ValueError("This source protects its content. This bot does not export protected content.")
        return entity

    async def scan(self, args):
        entity = await self.source_entity()
        parts = args.split()
        start = end = None
        if not parts:
            limit = min(1000, self.cfg.max_scan_messages)
        elif parts == ["all"]:
            limit = self.cfg.max_scan_messages
        elif len(parts) == 1 and parts[0].isdigit() and int(parts[0]) > 0:
            limit = min(int(parts[0]), self.cfg.max_scan_messages)
        elif len(parts) == 2:
            try:
                start = datetime.strptime(parts[0], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                end = datetime.strptime(parts[1], "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)
                if start >= end:
                    raise ValueError()
            except ValueError:
                raise ValueError("Use /scan YYYY-MM-DD YYYY-MM-DD, earliest date first (inclusive, UTC).")
            limit = self.cfg.max_scan_messages
        else:
            raise ValueError("Use /scan 1000, /scan all, or /scan YYYY-MM-DD YYYY-MM-DD.")
        await self.progress("Scanning history. Every downloadable media/file message in the range is included; no individual selection is needed.", True)
        found, seen, reached_start, file_cap = [], 0, False, False
        skipped = 0
        is_bot_source = isinstance(entity, types.User) and bool(entity.bot)
        async for message in self.user.iter_messages(entity, limit=limit, offset_date=end):
            seen += 1
            if start and message.date < start:
                reached_start = True
                break
            # In bot chats collect received files, not the user's own uploads.
            item = None if is_bot_source and getattr(message, "out", False) else message_item(message)
            if item and self.state["skip_done"] and self.was_delivered(item):
                skipped += 1
                item = None
            if item:
                # Do not silently omit a candidate once the file cap is reached.
                if len(found) >= self.cfg.max_files:
                    file_cap = True
                    break
                found.append(item)
            if seen % 250 == 0:
                await self.progress(f"Scanned {seen:,} messages · found {len(found):,} files")
        found.sort(key=lambda x: x.message_id)
        self.state["items"] = [item.to_dict() for item in found]
        self.state["overrides"] = {}
        self.persist()
        total = sum(item.size for item in found)
        warning = ""
        if file_cap:
            warning = f"\nFILE LIMIT REACHED ({self.cfg.max_files:,}). This batch is incomplete; use a narrower date range."
        elif seen >= limit and not reached_start:
            warning = f"\nStopped at the {limit:,}-message scan limit. Older messages may exist; use a date range to scan a different window."
        await self.say(f"Collected {len(found):,} pending files · {human(total)} reported size.\nSkipped {skipped:,} previously completed by this service (skipdone {'on' if self.state['skip_done'] else 'off'}).\nOrder: oldest first. Pattern: {self.state['pattern']}{warning}\nUse /preview, /pattern, /zip on, then /save.")

    async def preview(self, argument):
        self.remove_completed()
        items = self.items()
        names = self.plan()
        if not items:
            return await self.say("No batch yet. Choose /sources, then /scan.")
        if argument == "full":
            stream = io.StringIO(newline="")
            writer = csv.writer(stream)
            writer.writerow(["number", "message_id", "original", "output", "bytes", "date_utc"])
            def cell(value):
                # Prevent spreadsheet formula execution in previews.
                return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
            for n, (item, name) in enumerate(zip(items, names), 1):
                writer.writerow([n, item.message_id, cell(item.original), cell(name), item.size, item.date])
            data = io.BytesIO(stream.getvalue().encode("utf-8-sig"))
            data.name = "rename-preview.csv"
            await self.bot.send_file(self.owner, data, caption="Complete rename preview. No source files are modified.", force_document=True)
            return
        try:
            page = max(1, int(argument or "1"))
        except ValueError:
            raise ValueError("Use /preview, /preview 2, or /preview full.")
        page = min(page, (len(items)+9)//10)
        lines = [f"Preview · page {page}/{(len(items)+9)//10} · {len(items)} queued files. Next download: first {len(self.batch_items())} file(s)."]
        for idx in range((page-1)*10, min(page*10, len(items))):
            lines.append(f"\n{idx+1}. {items[idx].original[:80]}\n→ {names[idx][:110]}")
        lines.append("\n/preview full exports all names. /rename NUMBER newname.ext changes one item.")
        await self.say("\n".join(lines))

    async def download_all(self, argument):
        await self.scan(argument or "all")
        await self.offer_save()

    async def offer_save(self):
        self.cleanup_expired()
        skipped = self.remove_completed()
        if not self.state["items"]:
            return await self.say("No pending files in this scan/batch. Completed files were skipped if /skipdone is on. Use /history to see receipts, or scan a different window.")
        total = self.preflight()
        selected = len(self.batch_items())
        remaining = len(self.state["items"]) - selected
        note = f"\nSkipped {skipped} previously completed item(s)." if skipped else ""
        label = "Download all pending files" if self.state["batch_size"] is None else f"Download next {selected} file(s)"
        await self.say(f"Ready: {selected} files in this download batch · {human(total)}{note}\n{remaining} additional file(s) stay queued for later.\nSource: {self.state['source']['title']}\nOutput: {'ZIP archive(s)' if self.state['zip'] else 'separate documents'}\nOne confirmation downloads this batch automatically—no clicking each file. Use /next after it finishes for the next batch (requires /skipdone on). This uses server disk and bandwidth. Only download content you have permission to save.",
                       buttons=[[Button.inline(label, f"run:{self.state['revision']}".encode())], [Button.inline("Not now", b"dismiss")]])

    def preflight(self):
        items = self.batch_items()
        if not items:
            raise ValueError("No files in the batch. Use /scan first.")
        total = sum(i.size for i in items)
        if total > self.cfg.max_batch_bytes:
            raise ValueError(f"Batch is {human(total)}, above MAX_BATCH_MB ({human(self.cfg.max_batch_bytes)}). Scan a smaller range or change your configuration.")
        for n, item in enumerate(items, 1):
            if item.size > self.cfg.max_file_bytes:
                raise ValueError(f"Item {n} exceeds MAX_FILE_MB ({human(self.cfg.max_file_bytes)}). Narrow the batch or adjust the limit only if Telegram supports it. No files were downloaded.")
        needed = total * (2 if self.state["zip"] else 1) + 256*1024**2
        if shutil.disk_usage(self.work_root).free < needed:
            raise ValueError(f"Not enough disk space. Need approximately {human(needed)} free.")
        self.plan()  # validate pattern before any downloads
        return total

    def cleanup_expired(self):
        cutoff = time.time() - self.cfg.keep_hours*3600
        for path in self.work_root.iterdir():
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path)

    async def make_zips(self, files, folder):
        # Independent standard ZIPs, partitioned between files (not split ZIP volumes).
        # STORE is deliberate: media is usually compressed already, and this bounds size.
        packs, current, weight = [], [], 22
        for path in files:
            estimated = path.stat().st_size + 2*len(path.name.encode("utf-8")) + 256
            if estimated + 22 > self.cfg.max_file_bytes:
                raise ValueError(f"{path.name} leaves no ZIP-header room under MAX_FILE_MB. Use /zip off or a smaller file range.")
            if current and weight+estimated > self.cfg.max_file_bytes:
                packs.append(current)
                current, weight = [], 22
            current.append(path)
            weight += estimated
        if current:
            packs.append(current)
        outputs = []
        for index, pack in enumerate(packs, 1):
            archive = folder / f"batch-{index:03d}-of-{len(packs):03d}.zip"
            await self.progress(f"Creating ZIP {index}/{len(packs)}", True)
            with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as target:
                for path in pack:
                    with path.open("rb") as source, target.open(path.name, "w", force_zip64=True) as out:
                        while True:
                            chunk = source.read(1024*1024)
                            if not chunk:
                                break
                            out.write(chunk)
                            await asyncio.sleep(0)
            if archive.stat().st_size > self.cfg.max_file_bytes:
                raise ValueError("ZIP exceeds configured upload limit. Lower the batch size or use /zip off.")
            outputs.append(archive)
        return outputs

    async def deliver(self):
        self.cleanup_expired()
        self.remove_completed()
        if not self.state["items"]:
            await self.say("All items in this batch are already completed. Nothing to download.")
            return
        self.preflight()
        entity = await self.source_entity()
        items = self.batch_items()
        names = self.plan()[:len(items)]
        source_id = self.state["source"]["id"]
        item_by_name = dict(zip(names, items))
        import tempfile
        folder = Path(tempfile.mkdtemp(prefix="batch-", dir=self.work_root))
        folder.chmod(0o700)
        download_dir = folder / "files"
        download_dir.mkdir()
        completed = False
        sent = 0
        try:
            files, downloaded = [], 0
            for n, (item, name) in enumerate(zip(items, names), 1):
                await self.progress(f"Downloading {n}/{len(items)} · {name}", True)
                message = await self.user.get_messages(entity, ids=item.message_id)
                if not message or not message.file:
                    raise ValueError(f"Source item {n} is no longer available. Batch stopped rather than silently omitting it. Re-scan to refresh.")
                if item.media_key and telegram_media_key(message) != item.media_key:
                    raise ValueError(f"Source item {n} changed after scanning. Re-scan before downloading.")
                if getattr(message, "noforwards", False):
                    raise ValueError("Protected-content message encountered. Export stopped.")
                async def on_download(current, total):
                    if current > self.cfg.max_file_bytes or downloaded+current > self.cfg.max_batch_bytes:
                        raise ValueError("Actual download size exceeds a configured safety limit. Batch stopped.")
                    await self.progress(f"Downloading {n}/{len(items)} · {human(current)} / {human(total)}")
                path = download_dir / name
                # Existing explicit paths prevent Telethon from appending an extension
                # when the user's requested filename intentionally has none.
                path.touch(exist_ok=False)
                result = await self.user.download_media(message, file=str(path), progress_callback=on_download)
                if not result or not path.exists():
                    raise ValueError(f"Download failed for item {n}. No incomplete output will be sent.")
                actual = path.stat().st_size
                if item.size and actual != item.size:
                    raise ValueError(f"Size check failed for item {n}. Re-scan and retry.")
                if actual > self.cfg.max_file_bytes or downloaded+actual > self.cfg.max_batch_bytes:
                    raise ValueError("Actual file size exceeds the configured limits.")
                downloaded += actual
                files.append(path)
            outputs = await self.make_zips(files, folder) if self.state["zip"] else files
            for n, path in enumerate(outputs, 1):
                await self.progress(f"Sending {n}/{len(outputs)} · {path.name}", True)
                async def on_upload(current, total):
                    await self.progress(f"Sending {n}/{len(outputs)} · {human(current)} / {human(total)}")
                await self.bot.send_file(self.owner, str(path), force_document=True,
                                         caption=f"{n}/{len(outputs)} · {path.name}", parse_mode=None,
                                         progress_callback=on_upload)
                sent += 1
                # Receipt only after Telegram confirms sending this output.
                if self.state["zip"]:
                    with zipfile.ZipFile(path) as archive:
                        delivered_items = [item_by_name[name] for name in archive.namelist()]
                else:
                    delivered_items = [item_by_name[path.name]]
                self.ledger.mark_delivered(self.owner, source_id, delivered_items)
            completed = True
            remaining = self.pending_count()
            await self.say(f"Done: {len(items)} files delivered as {len(outputs)} {'ZIP archive(s)' if self.state['zip'] else 'document(s)'}.\nDownload them here from Telegram Web or your iPhone. Source messages are unchanged. Completion receipts were saved. {remaining} pending file(s) remain in this scanned queue. Use /next to confirm the next batch with /skipdone on; use /downloadall to scan again. /clear removes the queue, not receipts.")
        except BaseException:
            if sent:
                await self.say(f"Delivery stopped after {sent} outputs. Outputs confirmed in the completion ledger will be skipped on retry with /skipdone on. An interrupted send/receipt can still produce a duplicate; check the chat before retrying.")
            raise
        finally:
            if completed:
                shutil.rmtree(folder, ignore_errors=True)
            else:
                # Keep failed/cancelled downloads briefly for inspection, not automatic resume.
                folder.touch(exist_ok=True)
                await self.say(f"Incomplete local working files are retained for up to {self.cfg.keep_hours} hours, then removed by housekeeping. Retries start fresh. /clear deletes them now.")

    async def command(self, event):
        if not event.is_private or event.sender_id != self.owner:
            return
        text = event.raw_text.strip()
        if not text.startswith("/"):
            return await self.say("Use /help for commands.")
        head, _, args = text.partition(" ")
        cmd = head.split("@")[0].lower()
        args = args.strip()
        try:
            if cmd in ("/start", "/help"):
                return await self.say(HELP)
            if cmd == "/account":
                me = await self.user.get_me()
                name = " ".join(value for value in (getattr(me, "first_name", ""), getattr(me, "last_name", "")) if value) or "Unnamed account"
                username = "@" + me.username if getattr(me, "username", None) else "No username"
                return await self.say(f"Signed-in personal account: {name}\n{username}\nUser ID: {me.id}\nOnly group/channel history and bot chat files available to this account can be used. Phone number is not displayed.")
            if cmd == "/status":
                source = (self.state["source"] or {}).get("title", "Not chosen")
                return await self.say(f"{self.phase}\nSkip completed: {'on' if self.state['skip_done'] else 'off'}\nSource: {source}\nQueue: {len(self.state['items'])} entries, {self.pending_count()} not yet completed\nFiles per download batch: {self.state['batch_size'] or 'all'}\nZIP: {'on' if self.state['zip'] else 'off'}\nPattern: {self.state['pattern']}\nOnly your account (ID {self.owner}) can control this bot.")
            if cmd == "/history":
                source = self.state["source"]
                total = self.ledger.count(self.owner)
                here = self.ledger.count(self.owner, source["id"]) if source else 0
                return await self.say(f"Completion receipts: {total} total, {here} in the selected source.\nA receipt means this service downloaded and sent the file successfully. Manual device downloads and runs before v1.3 are not known. Receipts identify source messages/media, not duplicate file bytes across chats.")
            if cmd == "/cancel":
                if self.busy():
                    self.task.cancel()
                    await self.say("Cancellation requested. Waiting for the current operation to stop.")
                else:
                    await self.say("No operation is running.")
                return
            if self.busy():
                return await self.say("An operation is running. Use /status or /cancel first.")
            if cmd == "/sources":
                self.launch(self.load_sources(args))
            elif cmd == "/source":
                self.launch(self.direct_source(args))
            elif cmd == "/scan":
                self.launch(self.scan(args))
            elif cmd == "/downloadall":
                self.launch(self.download_all(args))
            elif cmd == "/batchsize":
                if not args:
                    return await self.say(f"Files per download batch: {self.state['batch_size'] or 'all'}. Set with /batchsize 20 or /batchsize all.")
                if args.lower() == "all":
                    limit = None
                elif args.isascii() and args.isdigit() and 1 <= int(args) <= self.cfg.max_files:
                    limit = int(args)
                else:
                    raise ValueError(f"Use /batchsize N with a whole number from 1 to {self.cfg.max_files}, or /batchsize all. This counts FILES, not messages.")
                self.state["batch_size"] = limit
                self.persist()
                await self.say(f"Files per download batch: {limit or 'all'}. Preference saved. Remaining files stay queued; /next advances after completed deliveries with /skipdone on. Use /downloadall to scan a source or /save for the current queue.")
            elif cmd == "/skipdone":
                if args.lower() not in ("on", "off"):
                    raise ValueError("Use /skipdone on or /skipdone off. Off deliberately allows re-downloading completed items.")
                self.state["skip_done"] = args.lower() == "on"
                self.persist()
                await self.say(f"Skip completed files is {args.lower()}. Use a fresh /scan or /downloadall to rebuild the batch. This tracks only downloads and deliveries completed by this service since v1.3.")
            elif cmd == "/pattern":
                validate_pattern(args)
                self.state["pattern"] = args
                self.state["overrides"] = {}
                self.persist()
                await self.say("Pattern updated for the whole batch. Individual overrides were reset.")
                await self.preview("")
            elif cmd in ("/rename", "/resetname"):
                number, _, new_name = args.partition(" ")
                if not number.isdigit() or not 1 <= int(number) <= len(self.state["items"]):
                    raise ValueError("Use a valid item number from /preview.")
                key = str(self.state["items"][int(number)-1]["message_id"])
                if cmd == "/rename":
                    if not new_name.strip():
                        raise ValueError("Use /rename NUMBER New filename.ext (include the extension).")
                    self.state["overrides"][key] = safe_name(new_name)
                else:
                    self.state["overrides"].pop(key, None)
                self.persist()
                await self.say(f"Item {number}: {self.plan()[int(number)-1]}")
            elif cmd == "/replace":
                old, separator, new = args.partition("|")
                old, new = old.strip(), new.strip()
                if not separator or not old:
                    raise ValueError("Use /replace old text | new text. Replacement may be empty.")
                names = self.plan()
                if not names:
                    raise ValueError("Use /scan first.")
                self.state["overrides"] = {str(item.message_id): name.replace(old, new) for item, name in zip(self.items(), names)}
                self.persist()
                await self.preview("")
            elif cmd == "/preview":
                await self.preview(args)
            elif cmd == "/zip":
                if args.lower() not in ("on", "off"):
                    raise ValueError("Use /zip on or /zip off.")
                self.state["zip"] = args.lower() == "on"
                self.persist()
                await self.say(f"ZIP output is {args.lower()}. " + ("Large batches are partitioned into separate standard ZIP files when necessary." if self.state["zip"] else "Files will be sent individually, all automatically."))
            elif cmd in ("/save", "/next"):
                if args:
                    raise ValueError("Set the file count with /batchsize N, then use /save or /next without an argument.")
                if cmd == "/next" and not self.state["skip_done"]:
                    raise ValueError("Use /skipdone on before /next so completed files are not repeated. /save with skipdone off deliberately allows re-downloading.")
                await self.offer_save()
            elif cmd == "/clear":
                self.state["items"], self.state["overrides"] = [], {}
                self.persist()
                for path in self.work_root.iterdir():
                    if path.is_dir():
                        shutil.rmtree(path)
                await self.say("Batch plan and local working files cleared. Completion receipts, source, pattern, and preferences kept. Files already sent to Telegram are not deleted.")
            else:
                await self.say("Unknown command. Use /help.")
        except ValueError as exc:
            await self.say(str(exc))
        except Exception as exc:
            log.warning("Command failed: %s", type(exc).__name__)
            await self.say(f"Command failed ({type(exc).__name__}). Try /help or check your configuration.")

    async def callback(self, event):
        if event.sender_id != self.owner or not event.is_private:
            return await event.answer("Not authorized.", alert=True)
        data = event.data.decode()
        if self.busy():
            return await event.answer("Operation running. Use /cancel first.", alert=True)
        await event.answer()
        try:
            if data.startswith("page:"):
                await self.source_page(int(data.split(":")[1]))
            elif data.startswith("src:"):
                source = next((s for s in self.sources if str(s["id"]) == data.split(":")[1]), None)
                if source is None:
                    return await self.say("Source menu expired. Use /sources again.")
                await self.select_source(source)
            elif data.startswith("run:"):
                if int(data.split(":")[1]) != self.state["revision"]:
                    return await self.say("Batch changed. Use /save for a fresh confirmation.")
                self.preflight()
                # Invalidate this confirmation, preventing double submissions/replays.
                self.persist()
                self.launch(self.deliver())
            elif data == "dismiss":
                # Also invalidate any previously issued confirmation.
                self.persist()
                await self.say("Not started. Use /save when ready.")
        except ValueError as exc:
            await self.say(str(exc))
        except Exception as exc:
            log.warning("Callback failed: %s", type(exc).__name__)
            await self.say(f"Action failed ({type(exc).__name__}). Use /sources or /save to retry.")

    async def handle_command(self, event):
        async with self.ui_lock:
            await self.command(event)

    async def handle_callback(self, event):
        async with self.ui_lock:
            await self.callback(event)

    async def housekeeping(self):
        while True:
            await asyncio.sleep(3600)
            if not self.busy():
                self.cleanup_expired()

    async def run(self):
        await self.user.connect()
        if not await self.user.is_user_authorized():
            raise SystemExit("Account not authorized. Run: python -m app.login")
        me = await self.user.get_me()
        if me.bot:
            raise SystemExit("The account session must belong to your personal account, not a bot.")
        self.owner = me.id
        await self.bot.start(bot_token=self.cfg.bot_token)
        bot_me = await self.bot.get_me()
        self.control_bot_id = bot_me.id
        self.bot.add_event_handler(self.handle_command, events.NewMessage(incoming=True))
        self.bot.add_event_handler(self.handle_callback, events.CallbackQuery())
        self.cleanup_expired()
        print(f"Ready: @{bot_me.username}. Open the bot on Telegram Web or iPhone and tap Start.")
        print(f"Owner-only mode: user ID {self.owner}. No HTTP ports are exposed.")
        cleanup = asyncio.create_task(self.housekeeping())
        try:
            await self.bot.run_until_disconnected()
        finally:
            cleanup.cancel()
            await asyncio.gather(cleanup, return_exceptions=True)
            if self.busy():
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            await self.user.disconnect()
            await self.bot.disconnect()
            self.ledger.close()


def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(BatchBot(Config.load()).run())

if __name__ == "__main__":
    main()
