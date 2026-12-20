# Telegram Batch Desk · v1.5

**Collect attachments, rename them, and receive one ZIP per batch—without storing downloaded files or complete ZIPs on the computer running the service.**

Control your private bot from Telegram on iPhone, Telegram Web, or another client. Your personal Telegram account reads accessible group/channel history or file attachments already received from another bot. A Windows computer or server relays small chunks through RAM to a new ZIP in Telegram.

## What this version does—and does not do

- **No application-created media files on the host:** source attachments and complete ZIPs are not written to local disk or buffered in full in RAM.
- Small login sessions, settings, cached entity information, and completion receipts **are** stored locally. The OS, Python installation, dependencies, and logs still need ordinary system resources. OS-managed paging/swap is outside the application's control; “no media temp files” is not a zero-disk-use guarantee for Windows itself.
- The host stays online during transfers and uses download **and** upload bandwidth. The receiving device downloads the final ZIP from Telegram separately.
- ZIP mode sends **one standard ZIP per confirmed job**. If that ZIP exceeds the output limit, the job does not start; reduce `/batchsize`. It does not silently send multiple archives.
- The bot cannot force the receiving phone/browser to download or save a file. Telegram's receiving client controls auto-download; settings may download only into Telegram's cache, not export into an OS folder. On iPhone use **Share → Save to Files** for the final ZIP. Ownership of the source bot is not required.
- It does not click another bot's inline buttons, send it commands, follow external download links, bypass content protections, or inspect files already downloaded on your devices.

## Features

- Main + archived group/channel/bot chat discovery, search by title/username, and direct source selection.
- Collect all downloadable attachments in a history window without selecting each file.
- Naming patterns, padded numbering, individual overrides, bulk text replacement, and full CSV preview.
- `/batchsize 10` limits each download job to ten files, not ten messages. Remaining files stay queued; `/next` advances the queue.
- Durable receipts skip source items successfully downloaded and delivered by this service, including after restart.
- Streaming CRC/size verification, size caps, owner-only commands, cancellation, and safe filenames.
- Source messages/files are never edited or deleted.

## Existing users: upgrade first

Read **UPGRADE.md**. Replace the entire `app` folder, not just `bot.py`: this release adds `app/streaming.py`.

## New installation

Requires Python **3.11+** on a trusted computer/server, or Docker Compose. You cannot run this Python service inside Telegram Web or the Telegram iPhone app.

Create your own API ID and hash at [my.telegram.org](https://my.telegram.org) → API development tools. Create your control bot and token using **@BotFather** → `/newbot`.

**Never send anyone your `.env`, bot token, account session, login code, or two-step verification password.** Enter account credentials only in your trusted terminal.

### Windows PowerShell

Open a terminal in the extracted `telegram-batch-bot` folder:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Fill the actual credentials in `.env`:

```dotenv
TELEGRAM_API_ID=your_numeric_api_id
TELEGRAM_API_HASH=your_api_hash
TELEGRAM_BOT_TOKEN=your_bot_token
```

Then:

```powershell
.\.venv\Scripts\python.exe -m app.login
.\.venv\Scripts\python.exe -m app.bot
```

The login prompt needs your **personal account phone number**, including country code—not a bot token. Enter its Telegram login code and two-step password if prompted. The script rejects bot-token-like input and flags existing bot-account sessions.

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# Fill .env with your own values before continuing.
chmod 600 .env
.venv/bin/python -m app.login
.venv/bin/python -m app.bot
```

### Docker Compose

Fill `.env`, then:

```bash
docker compose build
docker compose run --rm bot python -m app.login
docker compose up -d
docker compose logs --tail=50 bot
```

Docker stores sessions/settings/receipts in a private named volume, separate from a local `./data` install. Sign in inside Docker. `docker compose down` preserves the volume; **`docker compose down -v` deletes it**. No inbound ports are needed. The container runs as an unprivileged user.

Only run **one service process** per data directory/session. Do not run a local and container instance against the same account files simultaneously. This package does not provision a hosted service or account for you.

## Use it from your iPhone or browser

Open your control bot's username and tap Start. Keep the service running on your computer.

### 1 · Select a source

```text
/account
/sources
```

`/account` identifies the signed-in personal account without displaying its phone number. `/sources` checks main and archived chats, shows eight entries per page, and labels bot chats `[Bot]`. Search by title/username:

```text
/sources course
/sources OtherBotUsername
```

Or select directly:

```text
/source @OtherBotUsername
/source https://t.me/GroupUsername
```

For private groups, a current `https://t.me/+...` or `joinchat/...` link can work **if Telegram confirms existing membership**. The service checks the invite, never automatically joins. Private message links (`t.me/c/.../...`) and numeric IDs need an already cached peer; try `/sources` first. Do not post private invite links in public support requests.

Protected sources are labeled for visibility but cannot be exported. Ordinary private chats with people and this tool's own control bot are excluded.

### 2 · Set naming and batch preferences

```text
/pattern Course_{n:03d}_{stem}{ext}
/batchsize 10
/skipdone on
/zip on
```

Patterns apply to the whole queue. Setting a new pattern resets individual overrides.

| Field | Meaning |
|---|---|
| `{n}` / `{n:03d}` | Queue number, optionally padded |
| `{stem}` | Original name without its last extension |
| `{ext}` | Original last extension, including the dot |
| `{date}` | Message date in UTC, `YYYY-MM-DD` |
| `{chat}` | Source title/display name |
| `{id}` | Source message ID |

Keep `{ext}` to preserve extensions. Renaming does not convert formats. Filesystem-unsafe characters are replaced, long names shortened, and case-insensitive name collisions numbered safely.

`/batchsize` shows the setting; `/batchsize all` removes the count cap. Valid counts are 1 through `MAX_FILES` (default 5,000). The preference persists across restart and `/clear`. Limits in bytes still apply.

### 3 · Collect and confirm

```text
/downloadall
```

This scans source history up to safety caps, replaces the queue, and offers one confirmation for the next batch. With `/batchsize 10`, tap **Download next 10 file(s)** (or fewer if fewer remain).

To inspect a smaller window:

```text
/downloadall 1000
/downloadall 2026-12-01 2026-12-11
```

The numeric argument is the number of **messages scanned**, not the batch's file count. Dates are inclusive in UTC. Text-only messages count toward the scan window; a media album contains multiple messages.

For preview/individual edits before delivery, use:

```text
/scan 1000
/preview
/rename 3 Module 03 - Practice.pdf
/save
```

Include the intended extension in individual renames. `/resetname 3` removes an override. `/replace old text | new text` replaces literal, case-sensitive text in every planned name, including extensions. Spaces around `|` are trimmed; empty replacement is allowed. `/preview 2` displays another page; `/preview full` exports the complete CSV with formula-like names escaped for spreadsheet safety.

If you edit after a confirmation was issued, use `/save` for a fresh confirmation. Old confirmation buttons are invalidated.

### 4 · Track progress, then save the ZIP

```text
/status
```

The bot edits a progress message periodically, reporting streaming bytes/file progress and finalization. Downloading and uploading happen as one pipeline; there is no complete local ZIP waiting at the end.

After success you receive one ZIP. **On iPhone:** use its Share control → **Save to Files**. Unzip in Files if desired. Exact menus depend on Telegram/iOS versions. **On Telegram Web:** use the final ZIP's download control; the browser selects the destination and permissions.

You may enable automatic file downloads in your receiving Telegram client **if supported**. The service cannot configure those settings, force a browser download, grant storage permission, or guarantee export from Telegram's cache to a permanent folder. There is deliberately no claim that the bot itself saves onto your device automatically.

### 5 · Next batch

```text
/next
```

Confirm once for the next batch. It uses the existing queue without re-scanning and requires `/skipdone on`. Completed entries are removed while remaining planned names/numbering are preserved. `/preview` refreshes completed entries before displaying upcoming items.

Files are oldest first **within the collected queue**. A history scan reads newest messages backward before sorting its collected results, so capped scans are not guaranteed to include globally oldest files. If caps are reached, use additional date windows after finishing the queue.

`/downloadall` and `/scan` replace the queue and clear individual overrides, but preserve the pattern and preferences. Use `/next` rather than re-scanning to work through an existing queue. A later oversized file can stop a later batch; it is not silently omitted. Each job requires one confirmation; this is not an unattended scheduler.

## Bot-chat sources

You do not need to own the other bot. Your connected **personal account** reads received file attachments already in its chat history with that bot; the control bot does not try bot-to-bot communication.

Outgoing files you uploaded to the source bot are excluded. Text listings, website links, inline search results not delivered to the chat, and files hidden behind buttons are not automatically retrieved. Obtain the attachments through the source bot's normal interface first. A `t.me/BotName?start=...` link selects the bot only; it does not trigger the deep-link workflow. Deleted/expired/inaccessible/protected content is not bypassed.

## Completion tracking

`/skipdone on` is the default. `/history` reports durable receipt counts from `data/delivered.sqlite3`.

- A source item is recorded only after the final output is successfully sent to your control bot chat. Sending a ZIP successfully records all its members together.
- Interrupted ZIP streams are **not** marked complete. A retry restarts the ZIP stream from the beginning; byte-level resume is not implemented.
- Receipts identify the account, source, message, and media identity—not duplicate bytes across different messages/chats. Reposts may still be downloaded.
- Manual phone/browser downloads and deliveries from versions before v1.3 are unknown.
- Replaced media is treated as new; media changed after scanning requires a fresh scan before delivery.
- `/clear` removes the queue and legacy working files, not receipts or login sessions.
- To re-download intentionally: `/skipdone off`, then scan again. Turn it back on afterward. `/next` requires skipping on; `/save` with skipping off deliberately allows repeating the current prefix.
- A network interruption/crash after Telegram accepts a final send but before its receipt is committed can cause a duplicate on retry. Exactly-once delivery is not guaranteed.

## Limits, implementation, and security

- Defaults: **10,240 MiB total raw batch bytes**, **1,900 MiB per file/output**, **5,000 queued files**, **100,000 scanned messages**. `all` means within these caps, not unlimited history. Warnings report scan caps.
- ZIP output must fit the smaller of `MAX_FILE_MB` and the conservative MTProto cap of **4,000 × 512 KiB** (about 1.95 GiB), including ZIP overhead. Higher configuration values cannot bypass the implementation/API cap. If too large, reduce `/batchsize` or the scan window. No automatic splitting occurs in ZIP mode.
- Files are streamed into a standard classic ZIP with UTF-8 names, STORE mode, trailing CRC/size data descriptors, and a small in-memory central directory. No ZIP64 is needed under the output cap. Most media is already compressed; size reduction is not promised.
- Exact source sizes must be known from Telegram metadata. Before/during transfer, changed or mismatched sizes stop the job rather than sending a knowingly incomplete archive.
- Transfer parts are uploaded through MTProto as the ZIP is produced; no source bytes are written through a tempfile, full `BytesIO`, or media cache by this application. Telegram may keep unfinished uploaded parts temporarily subject to its own expiry; the service cannot promise deletion of those remote parts.
- RAM use includes Python/Telethon/network buffers and central-directory metadata; it is not literally a single 512 KiB allocation. The pipeline bounds content buffers independently of total archive size. The OS can page process memory to disk.
- `/zip off` streams renamed separate documents instead, without local media files. Empty individual documents must be packaged with ZIP mode. Receipts in separate mode are committed after each successful document send.
- Telegram's upload/download/account limits, connection conditions, flood waits, and source access still apply. Short flood waits are handled by Telethon; long waits are reported. Do not create parallel workers or repeatedly retry to evade restrictions.
- Your `.env` and `data/account.session`/`bot.session` files grant sensitive access. Keep the whole data directory private and out of public repositories/backups. The bot is owner-only in private chats, not a multi-user service. Host encryption, OS permissions, logs, and trusted infrastructure remain your responsibility.
- Outputs are additional Telegram cloud-chat copies, **not end-to-end encrypted secret-chat messages**. Use only for content you are authorized to save.
- To retire the service: stop it, terminate its account authorization in Telegram **Settings → Devices**, revoke its bot token through **@BotFather**, and remove local secrets on the trusted host. Changing `.env` alone does not revoke existing sessions.
- New transfers create no local media leftovers. `/purgetemp` deletes temporary download folders left by old versions without clearing your queue/receipts. `KEEP_HOURS` only controls legacy-folder housekeeping, checked hourly/at startup/before jobs. Old files remain until cleanup runs or you purge them.

## Commands

| Command | Purpose |
|---|---|
| `/sources [text]` | List/search main + archived groups/channels/bots |
| `/source LINK_OR_USERNAME` | Select a source directly |
| `/account` | Verify signed-in account without its phone number |
| `/scan [N\|all\|START END]` | Build a queue from a message window |
| `/pattern PATTERN` | Set a bulk name pattern; reset overrides |
| `/preview [page\|full]` | Preview queue or export CSV |
| `/rename N filename.ext` | Override one queue filename |
| `/resetname N` | Remove one override |
| `/replace old \| new` | Replace text across planned names |
| `/batchsize [N\|all]` | Show/set maximum files per job |
| `/zip on` / `/zip off` | One streaming ZIP or separate documents |
| `/downloadall [N\|all\|START END]` | Scan and offer the next batch confirmation |
| `/save` | Confirm next batch from current queue |
| `/next` | Advance current queue; requires skipdone on |
| `/skipdone on` / `/skipdone off` | Skip/allow recorded completions |
| `/history` | Count completed source-item receipts |
| `/status` | Current stage, queue, preferences, storage mode |
| `/cancel` | Stop active work; keep queue/receipts |
| `/purgetemp` | Remove old-version media folders, keeping queue |
| `/clear` | Clear queue/overrides and legacy media; keep receipts/preferences |
| `/help` | Show usage |

## Troubleshooting

**Still seeing “Not enough disk space. Need approximately …”?**  
That message no longer exists in v1.5's transfer path. Stop older processes, copy the entire new `app` folder into the project you actually run, restart with its `.venv` Python, and check `/status` for RAM streaming. Small session/database writes can still fail if the system disk is completely full.

**Old downloads are consuming Windows disk.**  
After updating, send `/purgetemp` while idle. It removes old temporary media only, retaining your queue, account session, and receipts. Do not delete the entire data folder.

**`ModuleNotFoundError: telethon`.**  
Install requirements and run the bot with the same `.venv` Python executable. Plain `python` might point to another environment.

**The account session belongs to a bot.**  
Stop the process, remove only `account.session` and its journal files from your configured data directory, then run the login command with your personal phone number. Do not remove `.env`, `bot.session`, or receipts.

**Missing source or no attachments.**  
Check `/account`, search `/sources`, or use `/source @username`. Expand the message window/date range. In bot chats only received actual attachments count; links/buttons alone do not.

**ZIP over upload cap.**  
Use `/batchsize 5` or another smaller value, then `/save`. The queue is preserved. Reducing disk usage is not a remedy here; the constraint is archive upload size.

**Transfer interrupted.**  
Use `/status`, then `/save` to retry. Unfinished ZIPs restart from scratch. Receipts are written after final delivery only; inspect the chat for duplicates if sending may have succeeded just before failure.

## Local verification and layout

```bash
python -W error::ResourceWarning -m unittest discover -s tests -v
python -m compileall -q app tests
```

98 local tests passed at packaging. They cover source discovery, owner-only control, naming, queue/batch progression, receipt persistence, streaming ZIP CRC/size/readability, small/big upload part handling, cancellation cleanup, no-media-file disk writes, and failures before final delivery.

A synthetic **64 MiB** ZIP pipeline test verifies under **8 MiB peak traced Python allocations** for the generator/uploader with a non-retaining mock sink. This is not a whole-process RSS measurement or a live network memory benchmark. ZIPs are verified with Python's standard ZIP reader. **Live Telegram transfers, Docker builds, iPhone extraction, and receiving-client automatic downloads have not been tested here.** Start with one small non-sensitive attachment and verify the result before a large batch.

```text
app/bot.py       Telegram UI, source scans, queue, delivery orchestration
app/core.py      Safe filenames, pattern planning, media identity
app/streaming.py Bounded-buffer ZIP generation and MTProto upload
app/ledger.py    SQLite completion receipts
app/config.py    Configuration and safety caps
app/login.py     Trusted-terminal personal account authentication
tests/           Offline unit/integration tests (Telegram mocked)
```
