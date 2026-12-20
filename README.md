# Telegram Batch Desk

**Collect once. Rename together. Download as ZIP.**

A private Telegram bot controlled from **Telegram Web or the Telegram iPhone app**, backed by your own Telegram account and a service you run on a computer/server. No file-by-file selection and no need to add the bot to source groups.

> **What it accesses:** file messages in groups/channels and private bot chats your account can read. It cannot detect files already downloaded to your iPhone, Telegram's device cache, or your browser's Downloads folder. It fetches fresh copies from Telegram and sends the renamed results to your private bot chat. It does not rename the originals in the source group.

## Features

- Choose a group, channel, or another bot’s private chat once; collect its file/media messages in a history window.
- Explicit main + archived group/channel/bot chat discovery, title/username search, and direct selection by Telegram link.
- `/account` identifies the personal account being used, without exposing its phone number.
- Scan the latest N messages, a date range, or history up to a configurable safety cap.
- Bulk filename patterns, numbering, text replacement, and individual overrides.
- Preview before downloading; export a complete CSV plan.
- `/batchsize 20`: set up to 20 files per download job; `/next` advances through the queued files.
- `/downloadall`: scan the selected source and download the next pending batch with one confirmation.
- Persistent completion receipts skip source files successfully downloaded and delivered by this service, including after restart.
- ZIP the entire batch before sending, or send every file as a separate document automatically.
- Large batches become independent standard ZIP archives, each below the configured output limit. Files are not split across archives.
- Owner-only control: only the signed-in account can use the bot in a private chat.
- Filename sanitization, case-insensitive collision handling, size verification, disk-space checks, cancellation, and cleanup.
- Source files/messages are never edited or deleted.

## 1 · What you need

- A trusted computer or Linux VPS with **Python 3.11+**, disk space, and internet access. It must stay running while you use the bot. Alternatively, use Docker Compose.
- Your Telegram **API ID and API hash**, created at [my.telegram.org](https://my.telegram.org) → API development tools. These are not your phone number or bot token.
- Your own bot token, created by opening **@BotFather** in Telegram and using `/newbot`.
- The personal Telegram account that can access your source groups or the other bot’s chat history.

**Do not send anyone your login code, two-step verification password, `.env`, or session files. Enter credentials only into your own terminal/configuration.** The bot never asks you for login codes in Telegram.

This is a standalone application, not an Arena-connected app. No app connector is required.

## 2 · Install and configure

Extract this project, open a terminal in the `telegram-batch-bot` folder, and run:

### Windows PowerShell

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
.\.venv\Scripts\python.exe -m app.login
.\.venv\Scripts\python.exe -m app.bot
```

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# Edit .env with your own values before continuing.
chmod 600 .env
.venv/bin/python -m app.login
.venv/bin/python -m app.bot
```

Fill these three `.env` values before login:

```dotenv
TELEGRAM_API_ID=your_numeric_api_id
TELEGRAM_API_HASH=your_api_hash
TELEGRAM_BOT_TOKEN=your_bot_token
```

The login command prompts in your terminal for your phone number, Telegram login code, and two-step password if enabled. It creates a local account session. The bot process then reuses that session without asking for login codes in chat.

**Only run one bot process for a given data directory.** Do not run local and Docker instances simultaneously against the same session.

### Docker Compose alternative

Install Docker with Compose, fill `.env`, then:

```bash
docker compose build
docker compose run --rm bot python -m app.login
docker compose up -d
docker compose logs --tail=50 bot
```

Docker uses a private named volume for sessions, settings, and working files. It does **not** reuse a separately created `./data` folder. Sign in inside Docker using the login command above. `docker compose down` stops the service without deleting the volume. **`docker compose down -v` deletes sessions and local bot data.**

No inbound ports or public website are needed; the service connects out to Telegram. The container runs as an unprivileged user. For a VPS, secure SSH, disk access, backups, and provider access as you would for a signed-in Telegram device.

## 3 · Use it from iPhone or Telegram Web

Open **your bot's username**, tap **Start**, and send:

```text
/sources
```

The list explicitly checks main and archived chats, removes duplicates, and displays eight entries per page. Use **Next →** to browse. Protected groups are labeled instead of hidden, but cannot be exported.

Tap the group you want. To filter a long source list:

```text
/sources course
```

If a group is missing, first verify the signed-in account:

```text
/account
```

Then select the group directly:

```text
/source @groupusername
/source https://t.me/groupusername
```

For a private group, `/source` also accepts its current `https://t.me/+...` or `https://t.me/joinchat/...` invite link **if Telegram confirms this account is already a member**. The bot checks the invite but never joins automatically. Paste private links only into your own owner-only bot chat, never into public support requests. Revoked/expired invite links may not work even for existing members. Private message links (`t.me/c/.../...`) and numeric chat IDs depend on a cached peer; run `/sources` first.

Collect a batch without selecting individual files:

```text
/scan 1000
```

This inspects the latest **1,000 messages**, not the latest 1,000 files. Text-only messages count toward the message window. Photos, videos, audio, documents, and other downloadable media count as files; a media album contains multiple messages.

Or use an inclusive date range in **UTC**:

```text
/scan 2026-12-01 2026-12-11
```

For history scanning:

```text
/scan all
```

`all` means up to `MAX_SCAN_MESSAGES` and `MAX_FILES`. The bot warns when a scan hits a cap; it never promises unlimited history. Use narrower date ranges for very large groups. Each scan replaces the current batch; files are numbered oldest first. Work through different groups by repeating `/sources` and `/scan` after finishing a batch. One batch contains one source group, channel, or bot chat.

### Files delivered by another bot

You do **not** need to own the source bot. Select it from `/sources` (bot entries have a `[Bot]` label), or use:

```text
/source @OtherBotUsername
/scan 1000
/preview
/zip on
/save
```

This reads **received file attachments already present in your personal account's chat history with that bot**. Outgoing files you uploaded to the bot are not collected. The account session performs the reading; the control bot does not attempt bot-to-bot communication.

- Open/start the other bot yourself in the normal Telegram app if you have not done so, and obtain the files there first.
- Only actual Telegram attachments are collected. Text listings, website/download links, inline search results not sent to the chat, and files behind buttons are not retrieved automatically.
- The tool does not press buttons, issue commands, trigger deep-link `start` parameters, or join chats for you. A `t.me/SomeBot?start=...` link selects the bot only; it does not start the linked workflow.
- Only history visible to the signed-in personal account is available; deleted/expired files and protected content are not bypassed.
- The tool's own control bot is excluded as a source to prevent recursively collecting outputs. Ordinary private chats with people are also excluded.

### Download all pending attachments automatically

The download box/arrow beside a file attachment is Telegram's own interface. This service fetches the underlying attachment through the API; it does not need to press that box or control a browser.

After selecting a source, use:

```text
/skipdone on
/zip on
/downloadall
```

Then tap the download confirmation once. The next batch of pending files in the scanned window is handled automatically, up to your `/batchsize` setting (default `all`). `/downloadall` defaults to the same history safety cap as `/scan all`; **all does not mean unlimited**. It replaces the current batch and clears individual filename overrides, but preserves your bulk pattern and ZIP setting. To review names or make individual changes, use `/preview` and `/rename` before confirming, then `/save` for a fresh confirmation.

For a smaller window:

```text
/downloadall 1000
/downloadall 2026-12-01 2026-12-11
```

The last form is an inclusive UTC date range. `/scan` followed by `/save` remains available and also respects the skip setting.

#### Set how many files to download per batch

```text
/batchsize 20
/downloadall
```

The first command saves a **20-file** per-job limit. The second scans the selected source and offers **Download next 20 file(s)** (or fewer if fewer remain). Only those files are downloaded in that job; other scanned files stay in the persistent queue.

When the job completes:

```text
/next
```

Confirm once for the next batch. Repeat `/next` until the queue is empty. `/next` uses the existing scanned queue, not a fresh scan, and requires `/skipdone on` to avoid re-downloading completed files. `/save` also respects the batch-size setting.

- `/batchsize` by itself shows the current setting.
- `/batchsize 10` changes future jobs to at most 10 files. It does not discard queued files or reset their planned names.
- `/batchsize all` removes the count cap; disk, file-size, batch-size-in-bytes, scan, and Telegram limits still apply.
- Values must be whole numbers from 1 to the configured `MAX_FILES` (default 5,000).
- The setting survives restart and `/clear`. An existing correct installation defaults to `all` until changed.
- Files are taken oldest first **within the scanned queue**. A history scan reads newest messages backward before sorting its collected results, so this is not a guarantee of globally oldest-first access across unscanned history.
- Remaining filenames are preserved as completed entries are removed; numbering does not restart at 001 on `/next`.
- `/preview` shows the queue's planned filenames and how many files the next job will take. Confirmation shows the current batch count and how many files stay queued.
- File/byte/disk preflight checks apply to the active batch. A later oversized file can still stop a later batch; it is not silently skipped.
- **Do not confuse file count with message count:** `/batchsize 20` means up to 20 files per job. `/downloadall 1000` or `/scan 1000` means inspect the latest 1,000 messages, which may contain fewer file attachments.
- `/downloadall` starts a new scan and replaces the previous queue; use `/next` to finish the existing queue. If scan caps were reached, use additional date windows afterward to collect the rest of the source history.
- Batches are owner-triggered, not an unattended loop. Each `/next` needs one confirmation. A batch may produce multiple ZIPs due to the per-output byte cap.

#### Completion tracking

- `/skipdone on` is the default. `/history` reports completion receipt counts.
- A source item is recorded only **after its output has been sent successfully to your control bot chat**. For ZIP output, a successful send records every file inside that ZIP.
- Pending/failed outputs are not falsely marked complete. Retrying `/save` skips recorded completions while keeping the remaining planned filenames. Unfinished downloads restart from scratch; byte-level resume is not implemented.
- Records persist in `data/delivered.sqlite3`. Keep that file/data volume when updating. `/clear` deletes the plan and temporary files, **not completion receipts**.
- This tracks source message/media identities for each account and source, not device downloads or content checksums. It cannot know which files you manually downloaded before using it, including runs before v1.3. Reposts in a different source message/chat may still be downloaded.
- A changed media identity on the same message is treated as new. If a file changes after the scan but before downloading, the service stops and asks for a fresh scan.
- To intentionally re-download, use `/skipdone off`, then re-scan or run `/downloadall`. Turn `/skipdone on` back on afterward.
- A crash/network interruption after Telegram accepts an upload but before a receipt is committed can still cause a duplicate on retry. This is not an exactly-once delivery guarantee.
- Downloading happens on the service's computer/server. It sends the finished documents/ZIPs to Telegram; it cannot silently save to your phone or browser's filesystem.

### Bulk rename

```text
/pattern Course_{n:03d}_{stem}{ext}
/preview
```

Example output:

```text
Course_001_Introduction.pdf
Course_002_Lesson Notes.docx
Course_003_Recording.mp4
```

| Field | Meaning |
|---|---|
| `{n}` or `{n:03d}` | Batch number, optionally zero-padded |
| `{stem}` | Original filename without its last extension |
| `{ext}` | Original last extension, **including the dot** |
| `{date}` | Message date in UTC, `YYYY-MM-DD` |
| `{chat}` | Source group/channel title |
| `{id}` | Source message ID |

Keep `{ext}` in your pattern if you want the extension preserved. An individual rename must include the desired extension. Filename changes do not convert file formats. Invalid filesystem characters are replaced; duplicate names receive ` (2)`, ` (3)`, etc. Long filenames are shortened safely.

Pattern examples:

```text
/pattern Training_{n:03d}{ext}
/pattern {date}_{stem}{ext}
/pattern {chat}_{n:04d}_{stem}{ext}
```

Setting a new pattern resets individual overrides so it applies to the whole batch.

### Rename one item or replace text across the batch

```text
/rename 3 Module 03 - Practice.pdf
/resetname 3
/replace Old Course | New Course
```

Use the item's number from `/preview`. `/replace` is literal and case-sensitive; it works on current planned names, including extensions, and creates overrides for the entire batch. Spaces surrounding `|` are trimmed. An empty replacement is allowed. Avoid replacing extensions unintentionally.

For large previews:

```text
/preview 2
/preview full
```

The second command exports a CSV containing every original name, output name, size, date, and message ID. Spreadsheet formula-like filenames are escaped in this preview.

### Save as ZIP — or individual files

```text
/zip on
/save
```

Tap the download confirmation. This is one confirmation for the active file batch, not one selection per file; `/batchsize` determines its maximum file count. The service downloads the batch, verifies reported sizes, creates ZIP archive(s), then sends them into your private bot chat. ZIPs use STORE mode (no recompression) because most media is already compressed; packaging is provided, but size reduction is not promised.

For separate renamed files instead:

```text
/zip off
/save
```

All documents are sent automatically. Large output sets can take time due to Telegram rate limits. You still decide where to save them on your device; a bot cannot silently write to iPhone Files or your browser's Downloads folder.

**On iPhone:** open the received ZIP and use Share → Save to Files; expand it in Files if needed. Exact menus depend on Telegram/iOS versions.

**On Telegram Web:** use the download control on the received ZIP. Your browser controls the final save location.

## Commands

| Command | Purpose |
|---|---|
| `/sources [search text]` | List main + archived groups/channels/bots; search title or username |
| `/source LINK_OR_USERNAME` | Select a group, channel, or bot by username/link |
| `/account` | Identify the signed-in personal account |
| `/scan [N\|all\|START END]` | Collect all files in a history window |
| `/pattern PATTERN` | Apply a bulk naming template |
| `/preview [page\|full]` | Preview names or export CSV |
| `/rename N filename.ext` | Override one filename |
| `/resetname N` | Remove one override |
| `/replace old text \| new text` | Replace text in current output names |
| `/zip on` / `/zip off` | Choose ZIP or separate documents |
| `/save` | Review and confirm the next pending batch |
| `/batchsize [N\|all]` | Set/show maximum files per download job |
| `/next` | Confirm next batch from the existing queue (skipdone on) |
| `/downloadall [N\|all\|START END]` | Scan and confirm next batch, respecting batchsize |
| `/skipdone on` / `/skipdone off` | Enable/disable skipping recorded completed files |
| `/history` | Count persisted completion receipts |
| `/status` | Current operation and preferences |
| `/cancel` | Stop current work; keep the batch plan |
| `/clear` | Clear batch plan and local working files |
| `/help` | Show usage |

## Limits, storage, and privacy

- Default caps: **10,240 MiB per batch**, **1,900 MiB per individual file or output ZIP**, **5,000 files**, and **100,000 scanned messages**. These are configurable in `.env`, not a way to bypass Telegram's limits. Account, API, network, and Telegram restrictions still apply; increasing a cap does not guarantee upload support.
- This uses Telegram's MTProto API through Telethon for the account and bot, not a public HTTP Bot API download endpoint. Live transfer limits must still be verified with your own account and bot.
- Downloading and sending consumes **server bandwidth** in both directions, then device bandwidth when you save the result. ZIP output temporarily requires roughly twice the reported batch size in free disk space, plus margin.
- Telegram may request flood-wait pauses. Short waits are handled by Telethon; longer waits are reported. Do not repeatedly retry or create parallel workers to evade limits.
- Protected-content groups/channels are labeled but cannot be selected for export; the bot does not bypass content protections, memberships, or deleted/unavailable messages. Only save content you are authorized to save.
- Source access is rechecked before downloads. If an item becomes unavailable or fails its size check, delivery stops rather than silently omitting it. This is not a continuous mirror or a backup guarantee.
- The bot does not track files downloaded manually on another device. Since v1.3, it records its own completed deliveries and skips those source items when `/skipdone on`. Byte-level resume and cross-message/content-checksum deduplication are not implemented.
- One active operation and one source per batch; bot commands/buttons are not automated. No scheduler, permanent auto-watch, link downloader, or public multi-user access is included.
- Settings and the filename plan persist in `data/state.json`. **The account session in `data/account.session` gives access to your account.** The bot session, `.env`, and whole data directory must remain private. Never commit or upload them. Encryption at rest is the host's responsibility.
- Successful working files are deleted immediately. Failed/cancelled working files are retained for inspection and removed by hourly housekeeping after `KEEP_HOURS` (default 24), or at startup/before the next save. While running, removal can be up to one housekeeping interval later; while stopped, cleanup waits until restart. `/clear` removes local batch files immediately when idle. Failed jobs are not resumed automatically.
- `/clear` does not delete the account session, settings, source messages, or outputs already sent to Telegram. Files sent into a bot chat are additional copies stored by Telegram; these are **not end-to-end encrypted secret-chat messages**.
- To stop account access, stop the service and terminate its authorization in Telegram **Settings → Devices**. To revoke bot access, revoke its token with **@BotFather**. Delete local session files on your trusted host when retiring the service; changing `.env` alone does not remove existing sessions.

## Troubleshooting

**I only have an iPhone and Telegram Web. Where does it run?**  
On an always-on trusted computer or VPS. Neither Telegram Web nor the iPhone app can host this Python service by itself. You only need the phone/browser for bot controls after setup. No hosted service or account has been provisioned by this code package.

**My group is missing.**  
Run `/account` and confirm it is the account that belongs to the group. Run `/sources` without a filter and browse its pages, or search by title/username. If still missing, use `/source` with its username or a current private invite link. Protected sources are now shown with a label but remain non-exportable. Listing is a best-effort view of what Telegram returns, not proof of all memberships.

**`Account not authorized`.**  
Run the login command in the same environment and data directory as the bot. Docker and local installs use different data locations by default.

**No files were collected.**  
The latest messages may be text-only. Expand the history window or choose a date range. Bots cannot retrieve content your account can no longer access.

**`MAX_FILE_MB` or `MAX_BATCH_MB` error.**  
Use a smaller date range. If a file fits the file cap but ZIP headers push it over, try `/zip off`. Only increase limits after confirming Telegram supports the transfer and your server has enough storage.

**A transfer was interrupted.**  
Use `/status`, then `/save` to restart. Downloads restart from scratch. Already recorded completed outputs are skipped on retry with `/skipdone on`. If sending succeeded but the receipt could not be committed, a duplicate remains possible. Use `/clear` to remove incomplete local downloads, then re-scan if needed.

**I changed my bot/account credentials.**  
Stop the service first. Existing session files remain authorized until revoked; log out/revoke the old sessions and remove the relevant local session files before signing in with different credentials.

## Development and verification

```bash
python -m unittest discover -s tests -v
python -m compileall -q app tests
```

The 81-test suite covers persistent per-job file limits, queue preservation, next-batch advancement without repeats/renumbering, active-batch-only preflight, exhausted queues, stale confirmation rejection, persistent receipt restart/idempotency, skip-on/skip-off behavior, partial-delivery retries, stable retry filenames, download-all confirmation, changed-media detection, bot chat discovery and direct selection, incoming-only bot-file scanning, control-bot exclusion, personal-chat exclusion, main/archive discovery, deduplication, username search, account identification, direct link selection, membership/protection checks, no-auto-join behavior, filename formatting and safety, collision handling, owner-only commands, individual/bulk rename, replacement, CSV preview, state persistence, size limits, protected-source rejection, separate-file delivery, ZIP partitioning, and a complete mocked download → ZIP → send workflow.

**Verification scope:** automated local tests use mocked Telegram transfers. No live account sign-in, real group scan, real Telegram upload, Docker build, or iPhone UI test is claimed. Test with a small non-sensitive group and a few files before a large batch.

### Project layout

```text
app/bot.py       Telegram commands, group scanning, downloads, ZIPs, delivery
app/core.py      Filename validation and batch planning
app/ledger.py    Durable SQLite completion receipts
app/config.py    Environment configuration and limits
app/login.py     Trusted-terminal account authentication
.env.example     Configuration template (no secrets)
compose.yaml     Optional Docker deployment
Dockerfile       Python runtime image
tests/           Offline automated tests
```
