"""Owner-only Telegram UI + account-backed downloads. No public HTTP server."""
from __future__ import annotations
import asyncio
import csv
from contextlib import aclosing
import io
import json
import logging
import os
import re
import secrets
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from telethon import Button, TelegramClient, events, errors, functions, types, utils
from .config import Config
from .core import DEFAULT_PATTERN, Item, build_plan, message_item, safe_name, validate_pattern, telegram_media_key, replacement_args, parse_selection
from .lan import LanServer, lan_base_url
from .ledger import DeliveryLedger
from .streaming import Member, zip_size, stream_zip, upload_stream, PART_SIZE, MAX_UPLOAD_BYTES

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
/replace "_" | " " — replace underscores with spaces, preserving extension
/prefix "naruto_episode_" | "naruto episode " — replace matching start only
/select 1-10,13,16-20 — choose files by preview number; /select all resets
/revokelinks — revoke persistent ZIP links (names/queue stay intact)

/batchsize N — set maximum FILES per download job; /batchsize all removes the count cap
/next — confirm the next batch from the current queue
/downloadall — scan source history and confirm the next pending batch
/skipdone on|off — skip files delivered by this service (default on)
/history — count recorded completed files
/account — check the signed-in personal account
/source @username — select a group, channel, or bot directly
/delivery wifi|laptop|telegram — Wi-Fi ZIP link (default), save on this computer, or Telegram upload
/savedir [PATH|default] — show/choose the folder used by /delivery laptop
/purgetemp — delete old-version temporary media without clearing the queue
/status · /cancel · /clear · /help
Wi-Fi and Telegram modes stream through RAM (no saved media files).
Wi-Fi mode: open the local ZIP link in Chrome on the same trusted Wi-Fi; no ZIP upload to Telegram.
Laptop mode (/delivery laptop): saves one ZIP (/zip on) or separate files (/zip off) to a folder on the computer running this bot. Saves use disk space and are never removed by /clear or KEEP_HOURS cleanup.
Telegram mode: receiving client controls automatic downloading; saving is manual.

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
                      "overrides": {}, "zip": True, "skip_done": True, "batch_size": None, "delivery": "wifi", "selected_ids": None, "local_dir": None, "revision": 0}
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
        self.lan = LanServer(self.lan_start, self.lan_read, self.lan_progress,
                             self.lan_complete, self.lan_failure, config.lan_link_minutes * 60, config.data / "wifi-links.json",
                             on_validate=self.lan_validate, on_partial=self.lan_partial)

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
        selected = self.state["selected_ids"]
        if selected is not None:
            items = [item for item in items if item.message_id in selected]
        limit = self.state["batch_size"]
        return items[:limit] if limit is not None else items

    def batch_names(self):
        by_id = {item.message_id: name for item, name in zip(self.items(), self.plan())}
        return [by_id[item.message_id] for item in self.batch_items()]

    def eligible_items(self):
        selected = self.state["selected_ids"]
        return [item for item in self.items() if selected is None or item.message_id in selected]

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
            await self.say("Cancelled. Already completed deliveries remain saved/recorded; unfinished temporary files were cleaned up where applicable. Use /save to retry remaining files.")
        except errors.FloodWaitError as exc:
            await self.say(f"Telegram requested a {exc.seconds}-second pause. Try again later; do not repeatedly retry.")
        except Exception as exc:
            # Do not log credentials, message content, paths, or Telegram API request objects.
            log.warning("Job failed: %s", type(exc).__name__)
            if isinstance(exc, ValueError):
                await self.say(str(exc))
            else:
                await self.say(f"Operation failed ({type(exc).__name__}). Check source access and connection, then retry. No source files were changed.")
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
        self.state["selected_ids"] = None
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
        self.state["selected_ids"] = None
        self.persist()
        total = sum(item.size for item in found)
        warning = ""
        if file_cap:
            warning = f"\nFILE LIMIT REACHED ({self.cfg.max_files:,}). This batch is incomplete; use a narrower date range."
        elif seen >= limit and not reached_start:
            warning = f"\nStopped at the {limit:,}-message scan limit. Older messages may exist; use a date range to scan a different window."
        await self.say(f"Collected {len(found):,} pending files · {human(total)} reported size.\nSkipped {skipped:,} previously completed by this service (skipdone {'on' if self.state['skip_done'] else 'off'}).\nOrder: oldest first. Pattern: {self.state['pattern']}{warning}\nUse /preview, /pattern, /zip on, then /save.")

    async def preview(self, argument):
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
        lines = [f"Preview · page {page}/{(len(items)+9)//10} · {len(items)} queued files. Next download: up to {len(self.batch_items())} selected file(s); completed items are skipped at /save."]
        for idx in range((page-1)*10, min(page*10, len(items))):
            mark = "[selected] " if self.state["selected_ids"] is None or items[idx].message_id in self.state["selected_ids"] else "[excluded] "
            lines.append(f"\n{idx+1}. {mark}{items[idx].original[:80]}\n→ {names[idx][:110]}")
        lines.append("\n/preview full exports all names. /rename NUMBER newname.ext changes one item.")
        await self.say("\n".join(lines))

    async def download_all(self, argument):
        await self.scan(argument or "all")
        await self.offer_save()

    async def offer_save(self):
        self.cleanup_expired()
        skipped = self.remove_completed()
        if not self.batch_items():
            return await self.say("No pending files in this selection/scan/batch. Completed files were skipped if /skipdone is on. Use /history to see receipts, or scan a different window.")
        total = self.preflight()
        selected = len(self.batch_items())
        remaining = len(self.eligible_items()) - selected
        note = f"\nSkipped {skipped} previously completed item(s)." if skipped else ""
        label = "Download all pending files" if self.state["batch_size"] is None else f"Download next {selected} file(s)"
        if self.state["delivery"] == "wifi":
            label = f"Create Wi-Fi ZIP link ({selected} files)"
        if self.state["delivery"] == "laptop":
            label = f"Save ZIP to laptop ({selected} files)" if self.state["zip"] else f"Save {selected} file(s) to laptop"
            output = "one ZIP file" if self.state["zip"] else "separate files (planned names)"
            body = (f"Ready: {selected} files in this batch · {human(total)} raw size{note}\n{remaining} additional file(s) stay queued for later.\n"
                    f"Source: {self.state['source']['title']}\nDelivery: laptop (saved on the computer running this bot)\nFolder: {self.local_dir()}\n"
                    f"Output: {output}\nConfirm to download from Telegram and write to that folder. Existing files are never overwritten. Unfinished .part files are removed on error/cancel; receipts are recorded only after files are finalized. Saved files stay on disk until you delete them (/clear, /purgetemp, and KEEP_HOURS cleanup do not touch them). Fetches from Telegram once with no upload back to Telegram. Only download content you have permission to save.")
        else:
            body = (f"Ready: {selected} files in this download batch · {human(total)}{note}\n{remaining} additional file(s) stay queued for later.\n"
                    f"Source: {self.state['source']['title']}\nDelivery: {self.state['delivery']}\nOutput: {'one streaming ZIP' if self.state['zip'] else 'streamed separate documents'}\n"
                    "One confirmation downloads this batch automatically—no clicking each file. Use /next after it finishes for the next batch (requires /skipdone on). This streams through RAM, not media files on disk, and uses bandwidth in both directions. Only download content you have permission to save.")
        await self.say(body, buttons=[[Button.inline(label, f"run:{self.state['revision']}".encode())], [Button.inline("Not now", b"dismiss")]])

    def local_dir(self) -> Path:
        configured = self.state.get("local_dir") or self.cfg.local_download_dir or "./downloads"
        return Path(configured).expanduser().resolve()

    def validate_local_target(self, target: Path) -> Path:
        target = target.resolve()
        data_root = self.cfg.data.resolve()
        if target == data_root or data_root in target.parents:
            raise ValueError(f"Laptop downloads must be saved outside DATA_DIR ({data_root}) so they never mix with sessions, receipts, or legacy temp folders. Use a normal folder such as Downloads.")
        if target.parent == target:
            raise ValueError("Choose a specific folder (for example your Downloads folder), not the whole drive root.")
        return target

    def checked_local_dir(self) -> Path:
        return self.validate_local_target(self.local_dir())

    @staticmethod
    def ensure_local_folder(target_dir: Path):
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"Cannot create laptop download folder {target_dir}: {exc.strerror or type(exc).__name__}. Check permissions or choose another folder with /savedir.") from exc
        if not target_dir.is_dir():
            raise ValueError(f"Laptop download location is not a folder: {target_dir}")

    @staticmethod
    def available_path(directory: Path, name: str) -> Path:
        name = safe_name(name)
        stem, suffix = Path(name).stem, Path(name).suffix
        index = 1
        while True:
            candidate = name if index == 1 else safe_name(f"{stem} ({index}){suffix}")
            path = directory / candidate
            if os.path.lexists(path):
                index += 1
                continue
            return path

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
        names = self.batch_names()
        delivery = self.state["delivery"]
        wifi = delivery == "wifi"
        laptop = delivery == "laptop"
        if wifi and not self.state["zip"]:
            raise ValueError("Wi-Fi delivery sends one ZIP. Use /zip on, or deliberately choose /delivery telegram or /delivery laptop for separate files.")
        if laptop:
            needed = zip_size([Member(item, name) for item, name in zip(items, names)]) if self.state["zip"] else sum(item.size for item in items)
            target_dir = self.checked_local_dir()
            self.ensure_local_folder(target_dir)
            try:
                free = shutil.disk_usage(target_dir).free
            except OSError as exc:
                raise ValueError(f"Cannot check free space in laptop download folder {target_dir} ({type(exc).__name__}).") from exc
            if free < needed:
                raise ValueError(f"Laptop download needs {human(needed)} free in {target_dir}, but only {human(free)} is free. Reduce /batchsize, free up disk space, or use /savedir PATH.")
            return total
        output_limit = min(self.cfg.lan_max_zip_bytes, 0xffffffff - 1) if wifi else min(self.cfg.max_file_bytes, MAX_UPLOAD_BYTES)
        if self.state["zip"]:
            archive_bytes = zip_size([Member(item, name) for item, name in zip(items, names)])
            if archive_bytes > output_limit:
                raise ValueError(f"One ZIP would be {human(archive_bytes)}, above the output cap ({human(output_limit)}). Reduce /batchsize or scan a smaller window. No media is stored on disk.")
        elif any(item.size <= 0 or item.size > output_limit for item in items):
            raise ValueError("Separate documents must be nonempty and fit the streaming upload cap. Use /zip on for empty files, or reduce the file size.")
        # Wi-Fi and Telegram modes use bounded RAM and network only, not media storage on disk.
        return total

    def cleanup_expired(self):
        cutoff = time.time() - self.cfg.keep_hours*3600
        for path in self.work_root.iterdir():
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path)

    async def read_member(self, entity, member, number, count, offset=0):
        item = member.item
        message = await self.user.get_messages(entity, ids=item.message_id)
        if not message or not message.file:
            raise ValueError(f"Source item {number} is unavailable. Re-scan before retrying.")
        if item.media_key and telegram_media_key(message) != item.media_key:
            raise ValueError(f"Source item {number} changed after scanning. Re-scan before downloading.")
        if getattr(message, "noforwards", False):
            raise ValueError("Protected-content message encountered. Export stopped.")
        reported = getattr(message.file, "size", None)
        if reported is not None and reported != item.size:
            raise ValueError(f"Size check failed for item {number}. Re-scan and retry.")
        if not 0 <= offset <= item.size:
            raise ValueError("Invalid source resume offset.")
        read = offset
        # Close Telethon's download iterator even on cancellation/failure, returning
        # borrowed DC connections. File chunks go directly to the ZIP/upload path.
        async with self.user.iter_download(message.media, offset=offset, request_size=PART_SIZE,
                                           chunk_size=PART_SIZE, file_size=item.size) as download:
            async for chunk in download:
                chunk = bytes(chunk)
                read += len(chunk)
                if read > item.size:
                    raise ValueError(f"Size check failed for item {number}. Re-scan and retry.")
                await self.progress(f"Streaming file {number}/{count}: {member.name} · {human(read)} / {human(item.size)}")
                yield chunk
        if read != item.size:
            raise ValueError(f"Size check failed for item {number}. Re-scan and retry.")

    async def deliver(self):
        if self.state["delivery"] == "wifi":
            return await self.create_wifi_link()
        if self.state["delivery"] == "laptop":
            return await self.deliver_laptop()
        return await self.deliver_telegram()

    async def create_wifi_link(self):
        self.cleanup_expired()
        self.remove_completed()
        if not self.state["items"]:
            return await self.say("No pending files. Nothing to download.")
        self.preflight()
        base = lan_base_url(self.cfg.lan_base_url, self.cfg.lan_port)
        items = self.batch_items()
        names = self.batch_names()
        members = [Member(item, name) for item, name in zip(items, names)]
        name = safe_name(f"{self.state['source']['title']}_{items[0].message_id}-{items[-1].message_id}.zip")
        job = self.lan.issue(members, name, self.state["source"]["id"], self.state["revision"], self.owner)
        lifetime = "No automatic expiry; reusable until you revoke it." if not self.cfg.lan_link_minutes else f"New downloads may start for {self.cfg.lan_link_minutes} minutes. Running downloads are not stopped by expiry."
        await self.say(f"Your persistent Wi-Fi ZIP link:\n{base}/batch/{job.token}\n\nDirect ZIP download (open in Chrome):\n{base}/download/{job.token}\n\n{len(items)} files · {human(zip_size(members))} · {lifetime}\nThis link freezes this selection and its renamed filenames. Later edits/new batches do not change or revoke it. Re-opening it intentionally re-downloads the same ZIP, even if completion receipts exist.\nBoth devices must stay on the same trusted Wi-Fi, with this computer running. No source files are fetched until the ZIP download starts. HTTP resume is enabled: if interrupted, keep the partial download and use Chrome Downloads → Resume/Retry if offered; reopening this link may start over. No local media files and no ZIP upload to Telegram. Chrome/iOS controls saving and whether the browser retains/resumes the partial download.\nLinks survive service restarts if the same data folder and laptop address/port are kept. Use /revokelinks to revoke all saved links. Never share these bearer links.", link_preview=False)

    async def lan_start(self, job):
        async with self.ui_lock:
            if self.busy():
                raise ValueError("An operation is running. Wait for it to finish or use /cancel in the bot.")
            if job.owner != self.owner:
                raise ValueError("This link belongs to a different signed-in account.")
            self.task = asyncio.current_task()
            self.progress_message = None
            self.last_progress = 0.0
            self.phase = "Wi-Fi ZIP transfer starting"

    async def lan_validate(self, job):
        job.entity = await self.user.get_entity(job.source_id)
        if getattr(job.entity, "noforwards", False):
            raise ValueError("Source content is protected; transfer stopped.")
        # Fetch only metadata in batches before sending any partial response. This
        # validates even earlier members whose bytes are skipped using CRC state.
        for start in range(0, len(job.members), 100):
            members = job.members[start:start+100]
            messages = await self.user.get_messages(job.entity, ids=[m.item.message_id for m in members])
            by_id = {message.id: message for message in messages if message is not None}
            for member in members:
                if not member.item.media_key:
                    raise ValueError("This old link has no stable Telegram media identity. Re-scan and create a new link before downloading/resuming; the partial ZIP cannot safely be mixed with unverified sources.")
                message = by_id.get(member.item.message_id)
                if not message or not message.file or getattr(message, "noforwards", False):
                    raise ValueError("A saved source item is unavailable/protected. Do not append to the partial ZIP; create a new batch if needed.")
                if message.file.size != member.item.size or (member.item.media_key and telegram_media_key(message) != member.item.media_key):
                    raise ValueError("A saved source attachment changed. Resume refused to avoid mixing different ZIP contents. Create a new batch link instead.")

    async def lan_partial(self, job):
        self.phase = "Idle"

    async def lan_read(self, job, member, offset=0):
        if job.entity is None:
            job.entity = await self.user.get_entity(job.source_id)
            if getattr(job.entity, "noforwards", False):
                raise ValueError("Source content is protected; transfer stopped.")
        number = job.members.index(member) + 1
        async with aclosing(self.read_member(job.entity, member, number, len(job.members), offset=offset)) as source:
            async for chunk in source:
                yield chunk

    async def lan_progress(self, job, current, total):
        await self.progress(f"Wi-Fi ZIP to browser · {human(current)} / {human(total)} · no ZIP upload to Telegram")

    async def lan_complete(self, job):
        self.ledger.mark_delivered(job.owner, job.source_id, [member.item for member in job.members])
        job.completed = True
        self.phase = "Idle"
        try:
            await self.say(f"Wi-Fi ZIP stream finished: {len(job.members)} files. Check Chrome Downloads/Files on your iPhone. The server finished sending; it cannot verify that the browser saved a permanent copy.\nNo source files or complete ZIP were stored on this computer and no ZIP was uploaded to Telegram. {self.pending_count()} pending file(s) remain. Use /next for the next batch. The same saved link can re-download this exact batch; /skipdone only affects new queues/jobs.")
        except Exception:
            log.warning("Could not send Wi-Fi completion notice; browser stream completed.")

    async def lan_failure(self, job):
        self.phase = "Idle"
        try:
            await self.say("Wi-Fi ZIP transfer interrupted. No completion receipt was recorded for this attempt. Keep the partial download. In Chrome Downloads, use Resume/Retry if offered. The server accepts byte ranges using the same link; opening the link as a new download can still start over. Small ZIP checkpoints were saved, not media files. If the browser only offers a new download, this service cannot force it to keep/resume the old partial file. No downloaded media is kept on this computer.")
        except Exception:
            log.warning("Could not send Wi-Fi failure notice.")

    async def deliver_telegram(self):
        self.cleanup_expired()  # Only removes leftovers from older versions.
        self.remove_completed()
        if not self.state["items"]:
            await self.say("All items in this batch are already completed. Nothing to download.")
            return
        self.preflight()
        entity = await self.source_entity()
        items = self.batch_items()
        names = self.batch_names()
        members = [Member(item, name) for item, name in zip(items, names)]
        source_id = self.state["source"]["id"]
        sent = 0
        try:
            if self.state["zip"]:
                positions = {member.item.message_id: n for n, member in enumerate(members, 1)}
                def reader(member):
                    return self.read_member(entity, member, positions[member.item.message_id], len(members))
                name = safe_name(f"{self.state['source']['title']}_{items[0].message_id}-{items[-1].message_id}.zip")
                size = zip_size(members)
                await self.progress(f"Streaming one ZIP · {len(items)} files · {human(size)} · no local media files", True)
                async def upload_progress(current, total):
                    await self.progress(f"Streaming ZIP to Telegram · {human(current)} / {human(total)}")
                handle = await upload_stream(self.bot, stream_zip(members, reader), size, name, upload_progress)
                await self.progress("Finalizing ZIP in Telegram…", True)
                await self.bot.send_file(self.owner, handle, force_document=True,
                    attributes=[types.DocumentAttributeFilename(name)], mime_type="application/zip",
                    caption=f"{len(items)} renamed files in one ZIP. On iPhone: open the ZIP/download, then Share → Save to Files.", parse_mode=None)
                sent = 1
                self.ledger.mark_delivered(self.owner, source_id, items)
            else:
                for n, member in enumerate(members, 1):
                    async def upload_progress(current, total):
                        await self.progress(f"Streaming document {n}/{len(members)} · {human(current)} / {human(total)}")
                    handle = await upload_stream(self.bot, self.read_member(entity, member, n, len(members)),
                                                 member.item.size, member.name, upload_progress)
                    await self.bot.send_file(self.owner, handle, force_document=True,
                        attributes=[types.DocumentAttributeFilename(member.name)], mime_type="application/octet-stream",
                        caption=f"{n}/{len(members)} · {member.name}", parse_mode=None)
                    sent += 1
                    self.ledger.mark_delivered(self.owner, source_id, [member.item])
            remaining = self.pending_count()
            await self.say(f"Done: {len(items)} files delivered as {'one ZIP' if self.state['zip'] else str(sent) + ' document(s)'}. No source files or complete archive were stored on Windows.\nTelegram controls device auto-download; enable it in your receiving client if supported. On iPhone, manually save the ZIP with Share → Save to Files.\n{remaining} pending file(s) remain. Use /next with /skipdone on. Small session/settings/receipt files remain on this computer.")
        except BaseException:
            await self.say(f"Transfer stopped. {sent} output(s) were confirmed sent before the interruption. Recorded completions will be skipped on retry with /skipdone on. No downloaded media is retained locally. Retry starts a new stream; a send interrupted before receipt recording can cause a duplicate.")
            raise

    async def write_local_file(self, directory: Path, name: str, chunks, expected: int) -> Path:
        """Stream one file to a hidden .part file, verify its size, then rename without overwriting."""
        final_path = self.available_path(directory, name)
        while True:
            part_name = f".{secrets.token_hex(6)}-{safe_name(final_path.name, max_bytes=150)}.part"
            part_path = directory / part_name
            if not os.path.lexists(part_path):
                break
        written = 0
        finalized = False
        try:
            with part_path.open("xb") as handle:
                try:
                    os.chmod(part_path, 0o600)
                except OSError:
                    pass
                async with aclosing(chunks) as source:
                    async for chunk in source:
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > expected:
                            raise ValueError(f"Size check failed for {name}: more bytes arrived than expected. Incomplete file was not saved.")
                        handle.write(chunk)
            if written != expected:
                raise ValueError(f"Size check failed for {name} ({written} of {expected} bytes written). Incomplete file was not saved.")
            if os.path.lexists(final_path):
                final_path = self.available_path(directory, name)
            os.rename(part_path, final_path)
            finalized = True
            return final_path
        finally:
            if not finalized:
                try:
                    part_path.unlink(missing_ok=True)
                except OSError:
                    pass

    async def deliver_laptop(self):
        """Opt-in delivery: save one ZIP or separate files to disk on the host running the bot."""
        self.cleanup_expired()  # Only legacy folders inside work_root; never touches saved downloads.
        self.remove_completed()
        if not self.state["items"]:
            await self.say("All items in this batch are already completed. Nothing to download.")
            return
        self.preflight()
        target_dir = self.checked_local_dir()
        entity = await self.source_entity()
        items = self.batch_items()
        names = self.batch_names()
        members = [Member(item, name) for item, name in zip(items, names)]
        source_id = self.state["source"]["id"]
        saved_paths = []
        saved_bytes = 0
        recorded = 0
        try:
            if self.state["zip"]:
                positions = {member.item.message_id: n for n, member in enumerate(members, 1)}
                def reader(member):
                    return self.read_member(entity, member, positions[member.item.message_id], len(members))
                name = safe_name(f"{self.state['source']['title']}_{items[0].message_id}-{items[-1].message_id}.zip")
                size = zip_size(members)
                await self.progress(f"Saving one ZIP on this computer · {len(items)} files · {human(size)}", True)
                saved_paths.append(await self.write_local_file(target_dir, name, stream_zip(members, reader), size))
                saved_bytes = size
                self.ledger.mark_delivered(self.owner, source_id, items)
                recorded = len(items)
            else:
                for n, member in enumerate(members, 1):
                    saved_path = await self.write_local_file(
                        target_dir, member.name, self.read_member(entity, member, n, len(members)), member.item.size)
                    saved_paths.append(saved_path)
                    saved_bytes += member.item.size
                    self.ledger.mark_delivered(self.owner, source_id, [member.item])
                    recorded += 1
                    await self.progress(f"Saved on laptop/host {n}/{len(members)} · {member.name} · {human(saved_bytes)}")
            self.phase = "Idle"
            remaining = self.pending_count()
            keep_note = ("Saved files stay on disk until you delete them — /clear, /purgetemp, and KEEP_HOURS cleanup do not remove them. "
                         "This downloads from Telegram once with no upload back to Telegram.")
            if self.state["zip"]:
                message = (f"Saved on the computer running this bot:\n{saved_paths[0]}\n\n{len(items)} files in one verified ZIP ({human(saved_bytes)}). "
                           f"{remaining} file(s) remain pending. Use /next with /skipdone on for the next batch.\n{keep_note}")
            else:
                sample = "\n".join(f"- {path.name}" for path in saved_paths[:5])
                extra = f"\n… and {len(saved_paths) - 5} more" if len(saved_paths) > 5 else ""
                message = (f"Saved {len(saved_paths)} file(s) ({human(saved_bytes)}) on the computer running this bot in:\n{target_dir}\n{sample}{extra}\n\n"
                           f"{remaining} file(s) remain pending. Use /next with /skipdone on for more.\n{keep_note}")
            try:
                await self.say(message)
            except Exception:
                log.warning("Could not send laptop completion notice; local files were saved.")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__} (check folder permissions, free space, and connection)"
            raise ValueError(f"Laptop download stopped: {reason}\nFolder: {target_dir}\nCompleted item(s) marked complete before stopping: {recorded}. "
                             "Any unfinished .part file was removed; already finalized files were kept. Use /save to retry (keep /skipdone on to avoid repeating completed items).") from exc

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
                storage = f"files saved to folder on this computer: {self.local_dir()}" if self.state["delivery"] == "laptop" else "bounded RAM streaming; small resume checkpoints, no saved media files"
                return await self.say(f"{self.phase}\nRelease: v1.9 · Wi-Fi ZIP HTTP resume enabled\nStorage: {storage}\nDelivery: {self.state['delivery']}\nWi-Fi links waiting: {self.lan.waiting}\nSkip completed: {'on' if self.state['skip_done'] else 'off'}\nSource: {source}\nQueue: {len(self.state['items'])} entries, {self.pending_count()} not yet completed\nSelected queue entries: {len(self.eligible_items())}\nFiles per download batch: {self.state['batch_size'] or 'all'}\nZIP: {'on' if self.state['zip'] else 'off'}\nPattern: {self.state['pattern']}\nOnly your account (ID {self.owner}) can control this bot.")
            if cmd == "/history":
                source = self.state["source"]
                total = self.ledger.count(self.owner)
                here = self.ledger.count(self.owner, source["id"]) if source else 0
                return await self.say(f"Completion receipts: {total} total, {here} in the selected source.\nA receipt means this service finished streaming the file to the browser, finalized it on disk in laptop mode, or sent its Telegram output successfully; only laptop mode verifies a local file on this computer (it cannot verify what a browser saved elsewhere). Manual device downloads and runs before v1.3 are not known. Receipts identify source messages/media, not duplicate file bytes across chats.")
            if cmd == "/cancel":
                if self.busy():
                    self.task.cancel()
                    await self.say("Cancellation requested. Waiting for the current operation to stop.")
                else:
                    await self.say("No operation is running. Persistent links are unchanged; use /revokelinks to revoke them.")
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
            elif cmd == "/delivery":
                choice = args.lower()
                if not choice:
                    return await self.say(f"Current delivery: {self.state['delivery']}\n/delivery wifi — one streaming ZIP link over trusted private Wi-Fi (no local media/ZIP files saved on this computer).\n/delivery laptop — save one ZIP (/zip on) or separate files (/zip off) to disk on this computer, folder: {self.local_dir()}\n/delivery telegram — upload the ZIP (/zip on) or separate documents (/zip off) back to this bot chat (uses extra internet traffic, works from a cloud server).")
                if choice not in ("wifi", "telegram", "laptop"):
                    raise ValueError("Use /delivery wifi (local ZIP link, default), /delivery laptop (save on this computer), or /delivery telegram (upload back to Telegram).")
                if choice == "laptop":
                    self.checked_local_dir()  # Validate destination path before switching modes.
                self.state["delivery"] = choice
                if choice == "wifi":
                    self.state["zip"] = True
                self.persist()
                if choice == "wifi":
                    message = "Delivery set to Wi-Fi. Use /save, confirm, then open the private local ZIP link in Chrome. Both devices must share trusted Wi-Fi. ZIP mode enabled."
                elif choice == "laptop":
                    folder = self.checked_local_dir()
                    message = (f"Delivery set to Laptop/host disk. Files will be downloaded to:\n{folder}\n"
                               f"Output: {'one ZIP' if self.state['zip'] else 'separate files'} (use /zip on or /zip off). Change folder with /savedir PATH. "
                               "This saves real files on disk on the machine running the bot, checks free space, and never auto-deletes them with /clear or KEEP_HOURS. Use /save to review and confirm.")
                else:
                    message = "Delivery set to Telegram. This uploads the result back to Telegram and may use substantially more internet/mobile data. Use /save to confirm."
                await self.say(message)
            elif cmd == "/savedir":
                value = args.strip()
                if not value:
                    return await self.say(f"Laptop download folder: {self.checked_local_dir()}\nUsed only by /delivery laptop (/save). Files saved here are not removed by /clear, /purgetemp, or KEEP_HOURS.\nSet: /savedir PATH (quote paths with spaces) · Reset to default: /savedir default")
                if value.lower() == "default":
                    self.validate_local_target(self.local_dir())
                    saved = None
                else:
                    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\"", "'"):
                        value = value[1:-1].strip()
                    if not value or "\x00" in value:
                        raise ValueError(r"Use /savedir PATH, for example /savedir C:\Users\you\Downloads\Batch (or quote paths with spaces).")
                    target = self.validate_local_target(Path(value).expanduser().resolve())
                    self.ensure_local_folder(target)
                    saved = str(target)
                self.state["local_dir"] = saved
                self.persist()
                await self.say(f"Laptop download folder saved: {self.local_dir()}\nApplies when delivery is laptop (/delivery laptop). Use /save to confirm a batch.")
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
            elif cmd == "/select":
                if args.lower() == "all":
                    self.state["selected_ids"] = None
                else:
                    numbers = parse_selection(args, len(self.state["items"]))
                    self.state["selected_ids"] = [item.message_id for number, item in enumerate(self.items(), 1) if number in numbers]
                self.persist()
                await self.say(f"Selected {len(self.eligible_items())} queued file(s). /batchsize still caps each job. Bulk /prefix and /replace apply only to this selection. /preview shows names; /save creates the ZIP link. /select all restores all files.")
            elif cmd in ("/replace", "/prefix"):
                old, new = replacement_args(args)
                names = self.plan()
                if not names:
                    raise ValueError("Use /scan first.")
                selected = {item.message_id for item in self.eligible_items()}
                changes = 0
                overrides = dict(self.state["overrides"])
                for item, name in zip(self.items(), names):
                    if item.message_id not in selected:
                        continue
                    stem, ext = Path(name).stem, Path(name).suffix
                    if cmd == "/prefix":
                        result = new + stem[len(old):] if stem.startswith(old) else stem
                    else:
                        result = stem.replace(old, new)
                    updated = result + ext  # File extension is not edited by bulk text operations.
                    if updated != name:
                        changes += 1
                    overrides[str(item.message_id)] = updated
                self.state["overrides"] = overrides
                self.persist()
                await self.say(f"Updated {changes} selected filename(s). Episode numbers and unmatched characters stay unchanged. Extensions preserved. Existing ZIP links keep their old snapshot; /save creates a link with these new names.")
                await self.preview("")
            elif cmd == "/revokelinks":
                count = len(self.lan.jobs)
                self.lan.invalidate()
                await self.say(f"Revoked {count} saved Wi-Fi ZIP link(s). Queue, names, login, and completion receipts kept.")
            elif cmd == "/preview":
                await self.preview(args)
            elif cmd == "/zip":
                if args.lower() not in ("on", "off"):
                    raise ValueError("Use /zip on or /zip off.")
                if args.lower() == "off" and self.state["delivery"] == "wifi":
                    raise ValueError("Wi-Fi mode delivers one ZIP. Keep /zip on, or choose /delivery telegram or /delivery laptop explicitly for separate files.")
                self.state["zip"] = args.lower() == "on"
                self.persist()
                off_note = "Files will be saved individually on this computer with your planned names." if self.state["delivery"] == "laptop" else "Files will be sent individually, all automatically."
                on_note = "Each job writes one ZIP on this computer (under classic ZIP's <4 GiB limit)." if self.state["delivery"] == "laptop" else "Each job sends one streaming ZIP. If it exceeds the upload cap, reduce /batchsize."
                await self.say(f"ZIP output is {args.lower()}. " + (on_note if self.state["zip"] else off_note))
            elif cmd in ("/save", "/next"):
                if args:
                    raise ValueError("Set the file count with /batchsize N, then use /save or /next without an argument.")
                if cmd == "/next" and not self.state["skip_done"]:
                    raise ValueError("Use /skipdone on before /next so completed files are not repeated. /save with skipdone off deliberately allows re-downloading.")
                await self.offer_save()
            elif cmd == "/purgetemp":
                count = 0
                for path in self.work_root.iterdir():
                    if path.is_dir():
                        shutil.rmtree(path)
                        count += 1
                await self.say(f"Removed {count} legacy temporary folder(s). Queue, login sessions, settings, and completion receipts are unchanged. New transfers do not create local media files.")
            elif cmd == "/clear":
                self.state["items"], self.state["overrides"] = [], {}
                self.state["selected_ids"] = None
                self.persist()
                for path in self.work_root.iterdir():
                    if path.is_dir():
                        shutil.rmtree(path)
                await self.say("Batch plan and local working files cleared. Completion receipts, persistent ZIP links, source, pattern, and preferences kept. Use /revokelinks to revoke saved links. Files already sent to Telegram are not deleted.")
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
        await self.lan.start(self.cfg.lan_host, self.cfg.lan_port)
        print(f"Wi-Fi download server listening on {self.cfg.lan_host}:{self.cfg.lan_port}. Private LAN only; do not port-forward it.")
        self.bot.add_event_handler(self.handle_command, events.NewMessage(incoming=True))
        self.bot.add_event_handler(self.handle_callback, events.CallbackQuery())
        self.cleanup_expired()
        print(f"Ready: @{bot_me.username}. Open the bot on Telegram Web or iPhone and tap Start.")
        print(f"Owner-only bot mode: user ID {self.owner}. ZIP download links are private bearer links on your LAN.")
        cleanup = asyncio.create_task(self.housekeeping())
        try:
            await self.bot.run_until_disconnected()
        finally:
            cleanup.cancel()
            await asyncio.gather(cleanup, return_exceptions=True)
            if self.busy():
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            await self.lan.stop()
            await self.user.disconnect()
            await self.bot.disconnect()
            self.ledger.close()


def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(BatchBot(Config.load()).run())

if __name__ == "__main__":
    main()
