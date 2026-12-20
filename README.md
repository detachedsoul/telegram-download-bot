# Telegram Batch Desk · v1.9

**Select files through your private Telegram bot. Receive one ZIP directly over local Wi-Fi, or opt in to saving a ZIP or separate files straight to the computer's disk.**

Default data path (Wi-Fi mode):

**Telegram source → Windows RAM → local Wi-Fi → iPhone browser**

In the default **Wi-Fi** mode, the laptop fetches the original attachments once, applies filename patterns inside a streaming ZIP, and relays it to your phone. **The ZIP is not uploaded back to Telegram in Wi-Fi mode, and no complete ZIP or source files are stored on the laptop.** The computer remains necessary as the online relay. Only the optional `/delivery laptop` mode writes downloads to a folder on disk.

## Features

- Accessible group/channel and private bot-chat sources; no ownership of the source bot needed.
- Main + archived chat discovery, title/username search, and direct username/link selection.
- Bulk filename patterns, numbering, individual overrides, replacement, and full CSV preview.
- `/batchsize 10` limits each job to ten files; remaining files stay queued for `/next`.
- Persistent receipts skip source items already completed by this service.
- One standard streaming ZIP per batch, bounded content buffers, size/CRC checks, persistent reusable links, and one active operation.
- `/select 1-10,14,20-25` chooses specific queue files. `/prefix` changes only a matching filename start; quoted `/replace` supports exact spaces.
- Saved links retain their selected files/names across later edits and service restarts. Revoke explicitly with `/revokelinks`.
- **HTTP resume for Wi-Fi ZIPs:** stable ETag, HEAD metadata, single byte ranges (206), source offset reads, and persisted CRC checkpoints. A receiving download manager must actually request resume.
- Source messages/files are never edited/deleted. Content protections are not bypassed.
- Optional explicit `/delivery telegram` fallback preserves the previous stream-upload workflow, but uses more internet data. There is no automatic fallback.
- Optional explicit `/delivery laptop` saves directly to a folder on the computer running the service (one ZIP, or separate planned-name files with `/zip off`), with verified byte counts and no upload back to Telegram.

## New installation

Use Python **3.11+** on Windows/macOS/Linux, or Docker Compose. The service cannot run inside Telegram Web or the iPhone Telegram app.

Create your own API ID/hash at [my.telegram.org](https://my.telegram.org) → API development tools. Create a private control bot with **@BotFather** → `/newbot`.

**Never share `.env`, session files, API secrets, login codes, or your two-step password. Enter account credentials only in your own trusted terminal.**

### Windows PowerShell

Open a terminal inside this project:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Fill your three credentials:

```dotenv
TELEGRAM_API_ID=your_numeric_api_id
TELEGRAM_API_HASH=your_api_hash
TELEGRAM_BOT_TOKEN=your_bot_token
```

Run `ipconfig`, find the **IPv4 Address under Wireless LAN adapter Wi-Fi**, and set (example address—replace it):

```dotenv
LAN_BASE_URL=http://192.168.1.23:8765
LAN_HOST=0.0.0.0
LAN_PORT=8765
LAN_LINK_MINUTES=0
```

Do not use the Default Gateway, a VPN/virtual-adapter address, your phone's address, or `0.0.0.0` in the URL. Blank `LAN_BASE_URL` works only when exactly one private IPv4 is detected. If your laptop IP changes, update the value/restart or use a router DHCP reservation.

Then:

```powershell
.\.venv\Scripts\python.exe -m app.login
.\.venv\Scripts\python.exe -m app.bot
```

The login prompt needs your **personal Telegram phone number**, including country code—not a bot token. Enter its login code/two-step password when prompted. The bot token belongs only in `.env`.

Allow Python through Windows Firewall for **Private networks only** on trusted home Wi-Fi. Do not disable your firewall. If necessary, an administrator can create a scoped rule:

```powershell
New-NetFirewallRule -DisplayName "Telegram Batch Desk Wi-Fi" -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow -Profile Private -RemoteAddress LocalSubnet
```

Do not mark untrusted/public Wi-Fi as Private to bypass restrictions. See UPGRADE.md for the detailed connection check and firewall guidance.

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# Fill credentials and LAN_BASE_URL with this host's private Wi-Fi IPv4 first.
chmod 600 .env
.venv/bin/python -m app.login
.venv/bin/python -m app.bot
```

Allow only trusted local-network access to the configured port through the host firewall. Never expose the port to the internet.

### Docker Compose

Set the host computer's actual private Wi-Fi IPv4 in both:

```dotenv
LAN_BASE_URL=http://192.168.1.23:8765
LAN_BIND_IP=192.168.1.23
```

`LAN_HOST=0.0.0.0` is the binding **inside** the container. Compose otherwise defaults to publishing only on `127.0.0.1` for safety, which is not reachable from the phone. Use the Docker **host's** LAN IP in the settings above, not a container IP.

```bash
docker compose build
docker compose run --rm bot python -m app.login
docker compose up -d
docker compose logs --tail=50 bot
```

The named volume stores sessions/settings/receipts separately from a native `./data` install. Sign in inside Docker. `docker compose down` preserves the volume; **`down -v` deletes it**. The container is unprivileged. Firewall exposure remains your responsibility. Docker Desktop networking must permit LAN ingress.

Only run **one service process** per data directory/session. This code does not provision a hosted account or service.

The supplied `compose.yaml` mounts a separate named volume `telegram-downloads` at `/app/downloads` (`LOCAL_DOWNLOAD_DIR` defaults to `./downloads` → `/app/downloads` inside the container). The image creates `/app/downloads` owned by the container's unprivileged `bot` user, so the fresh named volume is writable and survives container recreation (`docker compose down` keeps it; `down -v` deletes it). Laptop-mode files on Docker go to that volume only when you run `/delivery laptop`. Copy saved downloads from that volume to a folder on your actual laptop:

```bash
mkdir -p ./laptop-downloads
docker compose cp bot:/app/downloads/. ./laptop-downloads
```

### Laptop downloads on a VPS vs on your laptop

`LOCAL_DOWNLOAD_DIR` (default `./downloads`) and `/delivery laptop` refer to **the machine running `app.bot`**. On your own laptop that is your laptop disk. On a cloud VPS, `/delivery laptop` writes to the VPS's storage, not to your laptop at home — retrieve files from a VPS with `scp`/SFTP or `docker compose cp`, or use `/delivery telegram` so your own Telegram app downloads them to your laptop.

## Delivery modes

| Mode | Command | Where files go | Local media/ZIP on host disk? | Telegram upload of result? |
|---|---|---|---|---|
| Wi-Fi (default) | `/delivery wifi` | Browser of a device on the **same trusted private Wi-Fi** (iPhone Chrome, or a laptop's browser on that LAN) | **No** — streamed through bounded RAM buffers (only small metadata/checkpoint JSON) | No |
| Laptop / host disk (opt-in) | `/delivery laptop` | A folder on the **computer running the bot** (`LOCAL_DOWNLOAD_DIR`, default `./downloads`, or `/savedir PATH`) | **Yes — deliberately saved there** | No |
| Telegram (opt-in) | `/delivery telegram` | Your private chat with the bot on Telegram; then saved by your Telegram client | No — streamed back to Telegram | Yes (extra internet traffic) |

Useful details:

- `/zip on` works in all three modes. `/zip off` (separate files) works in `laptop` and `telegram` modes, not in `wifi` (Wi-Fi always sends one ZIP). In laptop mode, `/zip on` writes one ZIP (`zip_size` enforces classic ZIP `<4 GiB` and 65,535-entry limits, subject also to `MAX_BATCH_MB`), while `/zip off` writes separate files with your planned/renamed filenames (including 0-byte files).
- Laptop mode (`/delivery laptop`):
  - Choose the destination folder in `.env` with `LOCAL_DOWNLOAD_DIR` (default `./downloads`) or from the private bot chat with `/savedir PATH` (quote paths with spaces, e.g. `/savedir "C:/Users/you/My Downloads"`). `/savedir` with no argument shows the active folder; `/savedir default` resets to the `LOCAL_DOWNLOAD_DIR` value. Destination must be a specific folder outside `DATA_DIR` (never the drive root).
  - Preflight checks **free disk space** on that folder's filesystem (unlike Wi-Fi/Telegram modes, which only use RAM for media bytes).
  - Streams each file to a temporary `.part` file and renames it into place only after exact byte counts pass. The existing source `media_key`/size and `noforwards` protection checks still run. Interrupted or failed `.part` files are removed (re-opening/link browser resume is not part of laptop mode; retry starts that unfinished file over from Telegram).
  - Never overwrites an existing file: collisions get ` (2)`, ` (3)`, and so on.
  - Receipts are recorded only for finalized output: all items once the single ZIP is complete, or per file as each separate file finishes in `/zip off` mode. Partial separate-file completions stay saved and recorded so `/save` with `/skipdone on` continues with the rest.
  - Saved downloads are permanent until you delete them yourself: **`/clear`, `/purgetemp`, `KEEP_HOURS` cleanup, and `/revokelinks` do not delete them.** Also note deleting files by hand does not clear completion receipts — use `/skipdone off` or a deliberate rescan if you want them again.
  - Uses bounded RAM buffers (no multi-GB RAM cache), one active job at a time, and fetches each source from Telegram once with **no upload back to Telegram**.

## Hosting this service for yourself (or letting others use it)

### What this program actually needs from a host

- A machine or container running **continuously (24/7, awake)** with Python **3.11+** (or Docker), a small **persistent disk for `DATA_DIR`** (sessions, `state.json`, SQLite receipts, `wifi-links.json`, CRC checkpoints — small metadata files unless you store laptop-mode downloads there), and **outbound TCP connectivity to Telegram's servers (MTProto)**. It is a long-lived Telethon client, not an HTTP webhook app, so serverless functions, CI runners, or short-lived sandboxes are poor fits.
- One **interactive trusted terminal session** during setup for `python -m app.login` (your personal phone number, Telegram login code, and any two-step password). On a VPS this normally means SSH; do login once in that private terminal, not inside Telegram bot chat.
- Free tiers change often, restrict regions/ports/traffic, and may reclaim or sleep idle machines. Always re-check current terms before relying on one.

### Free options worth knowing (checked December 2026)

1. **Your own laptop/PC at home — truly $0, no card.** Best match for `/delivery wifi` (files cross local Wi-Fi, not the internet) and `/delivery laptop` (files land directly on your laptop). Keep it plugged in with sleep disabled during transfers. For others away from home Wi-Fi, `/delivery telegram` from that PC also works because delivery goes back through Telegram.
2. **Oracle Cloud Infrastructure (OCI) Always Free VPS — best permanent free cloud VM.** Always Free includes up to two `VM.Standard.E2.1.Micro` AMD VMs (1 GB RAM each), an Arm Ampere A1 allowance of 1,500 OCPU-hours + 9,000 GB-hours/month (equivalent to up to **2 OCPUs / 12 GB RAM** running continuously as one or two A1 VMs, as of mid-2026 limits), **200 GB total block storage including boot volumes** (~50 GB default boot each), and up to **10 TB/month outbound internet data**. Catch: account signup usually requires a mobile number and credit card verification (Oracle states it is not charged unless you upgrade; acceptance/availability varies by country), **home region only** (choose carefully — cannot be changed later), frequent Arm `"out of host capacity"` shortages in busy regions, and idle instances may be reclaimed (Oracle's criteria: over 7 days under 20% 95th-percentile CPU and network, plus memory for A1). Keep A1 size at 2 OCPU / 12 GB total before any 30-day $300 trial ends. A 1 GB AMD micro VM or an A1 VM fits this Python service easily. Use a Linux image and `docker compose` (or Python 3.12 + `venv` natively).
3. **Google Cloud `e2-micro` Free Tier — permanent VM, tiny bandwidth allowance.** One non-preemptible `e2-micro` (1 GB RAM shared-core) VM in `us-west1`, `us-central1`, or `us-east1`, 30 GB-months standard persistent disk, plus **only 1 GB/month free outbound data transfer from North America** (excluding China/Australia); billing account required and paid overages apply beyond limits on a paid billing account. **Why it is a poor fit here:** `/delivery telegram` from a VPS uploads your batch back out of the VPS to Telegram — that consumes server outbound data. Browser downloads over HTTP would too, and public browser downloads are blocked anyway. Even one 2 GB batch exceeds 1 GB/month free egress.
4. **Fly.io Free plan — works in principle, billing cliff to watch.** Personal organizations get **$5 of usage per month** with a credit card on file (without a card only a one-time $1 credit valid 7 days); up to 3 small Machines and 5 GB volumes limit. Smallest always-on machine (`shared-cpu-1x`, 256 MB RAM) starts around **$2.19 per 30 days** plus egress ($0.02/GB in North America/Europe, **$0.12/GB in Africa and India**). Per Fly.io's pricing docs, **exceeding $5 moves the organization to Developer and bills from the first cent, not just the amount above $5**. Attach a persistent volume at `/app/data`, run as a Docker app (not an HTTP-sleep app), and set billing alerts.
5. **Railway Free plan — $0 with $5 monthly credit, awkward for 24/7.** $5 of resource usage/month with no card, **but RAM, CPU, egress ($0.05/GB), and volume all draw from that same $5** (Railway notes $5 alone covers roughly 500 MB RAM for a month — real usage consumes several together). Only a **0.5 GB volume**, services **sleep after 5–10 minutes without outbound traffic** (long-lived MTProto keepalives may not count as enough activity for Railway's rules; Railway says active outbound connections keep services awake, but do not rely on it for multi-hour idle windows or big multi-GB streams), and services stop when the $5 is used up (no surprise charge on Free). New unverified accounts can also get a restricted-outbound-network Trial. Sessions/metadata fit in 0.5 GB; large laptop-mode downloads on the server do not.
6. **AWS Free Tier — time-limited, not permanent.** New accounts get $100 signup credit plus up to $100 in activity credits on a Free plan that lasts **6 months or until credits run out**, whichever comes first; after expiry AWS suspends resources (90-day retention window to upgrade). Good for a free test month or two, not "host forever for free."

**Free tiers to avoid for this bot:**
- **Render Free**: only free **web services**, which **spin down after 15 minutes without inbound HTTP/WebSocket traffic**, have an **ephemeral filesystem** (sessions, receipts, links, and queue state lost on sleep/restart, no free persistent disk), no free SSH/shell for terminal login, 750 instance-hours/month, and Render may suspend free services that initiate uncommonly high public-internet traffic. Your bot uses outbound MTProto connections, not inbound web traffic, so it would sleep and lose its session repeatedly.
- **Other sleeping container free tiers (such as Koyeb Free), free Hugging Face Spaces (new Docker compute Spaces require a paid plan to create on free personal accounts now, and free CPU Spaces sleep and wipe local disk on restart), serverless functions/Cloudflare Workers/Vercel**: lack always-on background MTProto connections, persistent local session storage, or the process lifetimes needed for multi-GB batches.

### Important limits when hosted in the cloud or shared with others

- **`/delivery wifi` is private-LAN-only by design and will not work from a cloud VPS to devices on the public internet.** `LAN_BASE_URL` must be `http://<RFC1918 private IPv4>:<LAN_PORT>` and the HTTP server rejects any client whose real TCP peer IP is not a private IPv4 (`10/8`, `172.16/12`, `192.168/16`) or loopback. Do **not** port-forward, tunnel, or put a public reverse proxy/CDN in front of it: links are unencrypted HTTP bearer tokens.
- **For remote use from a cloud-hosted bot to your laptop/iPhone, use `/delivery telegram`.** The bot uploads the ZIP (or `/zip off` documents) into your private chat with the bot; Telegram Desktop on a laptop can download them straight to your laptop Downloads folder, and Telegram on iPhone can Share → Save to Files. Cost: the VPS downloads originals from Telegram (inbound) **and** uploads them back to Telegram (outbound — counts against cloud egress allowances!). Watch the `<4 GiB` ZIP cap and `MAX_FILE_MB`/upload cap, and `/batchsize` smaller batches.
- **Other people on the same LAN can download a link you give them, but they cannot control the bot.** Bot commands and buttons accept **only `self.owner`** (the personal Telegram user ID that signed in). On one trusted Wi-Fi, anyone whose device has a private IPv4 address and who receives a `/batch/...` or `/download/...` URL can open it until revoked/expired — treat links like passwords and share them only for files you are permitted to share.
- **This is not a multi-user public bot.** It has one signed-in personal user session (`account.session`), one queue/source/selection/pattern state (`state.json`), and one owner ID. Giving strangers your `.env` or `account.session` hands them **your personal Telegram account**. Do not ask other users for their Telegram phone numbers, login codes, or two-step passwords in a chat — this app intentionally accepts login secrets only in its local trusted terminal. Using one personal userbot account to fetch for many strangers also risks Telegram flood limits/restrictions, privacy leaks across queues, and abuse/copyright liability; protected (`noforwards`) sources are refused by design and must stay that way.
- **The safe way to let others use this tool is for each person to run their own instance** on their own laptop or a free VPS, signed into **their own** personal Telegram account with **their own** private control bot and **their own** `.env`/`DATA_DIR` — not a shared public userbot account.

## Verify your phone can reach Windows

Keep the bot running. Join the same Wi-Fi on iPhone and open **Chrome**:

```text
http://YOUR_LAPTOP_WIFI_IPV4:8765/health
```

Expect “Wi-Fi server is reachable.” This endpoint exposes no account details or download links. If it fails, check IP, private-network firewall permission, VPNs, browser local-network permission prompts, and router isolation. Do this check before a large transfer.

## Normal workflow

### 1 · Select a source

Open your control bot and tap Start:

```text
/account
/sources
```

`/account` identifies the personal account without displaying its phone number. `/sources` lists eight main/archived sources per page. Bot chats are labeled `[Bot]`. Search by title or username:

```text
/sources course
/sources OtherBotUsername
```

Or select directly:

```text
/source @OtherBotUsername
/source https://t.me/GroupUsername
```

Private invite links can work if Telegram confirms existing membership. The service checks invites but never joins automatically. Private message links/numeric IDs require a cached peer; run `/sources` first. Never post private invite links publicly.

Protected sources are shown but not exportable. The control bot itself and ordinary private chats with people are excluded.

### 2 · Choose a batch and naming pattern

```text
/delivery wifi
/zip on
/skipdone on
/batchsize 10
/pattern Course_{n:03d}_{stem}{ext}
/downloadall
```

Confirm **Create Wi-Fi ZIP link**. Open the returned **direct ZIP download** link in Chrome to start a browser download (Chrome/iOS may prompt), or use the accompanying landing-page link and tap **Download ZIP over Wi-Fi**. Creating or previewing the page fetches no source files; the download button begins the transfer. Keep the laptop and Wi-Fi connected until it finishes.

`/downloadall` scans history up to safety caps and creates a new queue. Numeric/date variants:

```text
/downloadall 1000
/downloadall 2026-12-01 2026-12-11
```

`1000` counts **messages scanned**, not files per batch. Dates are inclusive in UTC. Text-only messages count toward the window, and an album contains multiple messages.

`/batchsize 10` means at most ten **files per job**. `/batchsize` shows the setting; `/batchsize all` removes the count cap. Settings survive restart and `/clear`. Limits in bytes still apply.

### 3 · Progress and next batch

```text
/status
/next
```

`/status` reports stages/bytes; the bot periodically edits a progress message. `/next` confirms the next batch from the **existing queue**, requires `/skipdone on`, and preserves planned names/numbering. Each batch is explicitly confirmed; there is no unattended loop.

Use `/save` instead of `/downloadall` when you already have a queue. `/scan` and `/downloadall` replace it and reset individual overrides, but keep the pattern/preferences. New confirmations can create additional independent links. Settings/batch changes invalidate old Telegram confirmation buttons, **not already-created ZIP links**. Each saved ZIP link keeps its own selected-file/name snapshot.

Files are oldest first **within the collected window**. Capped history is read newest-backward then sorted, so the globally oldest messages may not be included. Scan warnings report caps; use additional date windows after finishing a capped queue.

### 4 · Save on iPhone

Check Chrome’s Downloads and Files. Chrome/iOS chooses the destination and may prompt. Choose local **On My iPhone** storage where the save/share picker offers it if you want to avoid an iCloud Drive upload. Keep the browser in the foreground and the laptop awake during large transfers; iOS can suspend browser work. The bot cannot configure auto-saving on the device.

## Renaming and preview

```text
/scan 1000
/preview
/rename 3 Module 03 - Practice.pdf
/resetname 3
/replace Old Course | New Course
/save
```

| Field | Meaning |
|---|---|
| `{n}` / `{n:03d}` | Queue number, optionally padded |
| `{stem}` | Original filename without its last extension |
| `{ext}` | Original last extension, including dot |
| `{date}` | Message date in UTC, YYYY-MM-DD |
| `{chat}` | Source display name |
| `{id}` | Message ID |

Keep `{ext}` to preserve extensions; individual renames must include their intended extension. Bulk `/prefix` and `/replace` operate on the current planned filename stem and preserve its final extension. Renaming does not convert formats. Unsafe characters are replaced, long names shortened, and name collisions numbered case-insensitively. New patterns reset overrides. Replacement is literal/case-sensitive and preserves the final extension. Quote both strings to preserve exact spaces: `/replace "_" | " "`. Unquoted legacy syntax trims spaces around `|`. An empty replacement is allowed, e.g. `/replace "unwanted" | ""`. Numbers are not regenerated by these text edits.

`/preview 2` shows another page; `/preview full` exports a complete CSV. Formula-like names are escaped for spreadsheet safety. Queue edits invalidate old confirmation buttons. Existing ZIP links deliberately keep their old names/selection; `/save` creates a new snapshot with your latest changes.

## Select and bulk-rename before downloading

Recommended workflow:

```text
/source @OtherBotUsername
/scan all
/pattern {stem}{ext}
/preview
/select 1-10,14,20-25
/prefix "naruto_episode_" | "naruto episode "
/preview
/batchsize all
/save
```

Confirm **Create Wi-Fi ZIP link**, then open the **direct ZIP download** URL in Chrome. The selected renamed files are packaged **together in one ZIP**. Wi-Fi mode is the default; `/delivery wifi` explicitly selects it if you previously used Telegram delivery.

`/pattern {stem}{ext}` first restores original filenames for bulk text editing (without the default chat/sequence prefix). It resets individual overrides, so do it **before** custom edits. `/prefix` then modifies only matching starts:

```text
naruto_episode_10_1080p.mkv
→ naruto episode 10_1080p.mkv
```

The existing `10` and everything after it remain unchanged. `naruto_episode_011_[sub].mkv` becomes `naruto episode 011_[sub].mkv`; leading zeros remain. A name with text before `naruto_episode_` does not match and is left alone.

To replace every underscore in the selected filenames instead:

```text
/replace "_" | " "
```

That gives `naruto episode 10 1080p.mkv`. Other characters/numbers and the final extension are preserved (subject to normal filename safety/collision handling). **The quotes matter**: `" "` means one space, `""` means deletion. Prefix/replacement strings are literal, not regex or `{n}` templates. Use `/pattern` when you want newly generated sequence numbers; use `/prefix` to retain episode numbers already present.

Selection details:

- `/select 1-10,14,20-25` uses item numbers from the current `/preview`, with inclusive ranges. It replaces the prior selection. `/select all` restores all queued files.
- Selection is stored by source message ID, so removing completed entries does not change which remaining files are selected. Preview item numbers can change after `/save`/`/next` removes completed entries; use a fresh preview before changing a selection.
- `/prefix` and `/replace` affect **all currently selected queued files**, not just the next batch-count prefix. They do not affect excluded files. `/rename N ...` remains an explicit single-item override; `/pattern` intentionally applies queue-wide and resets overrides.
- `/batchsize 10` still caps each download to ten selected files; `/next` handles subsequent selected files. Use `/batchsize all` if you want the entire chosen selection in one ZIP, subject to byte/ZIP limits.
- Excluded files remain queued but are not downloaded. `/select all` includes them again. A new source or scan resets the selection to all newly collected files.
- Creating a link freezes that selection and filenames. To change an already-created ZIP's names, create **a new link** after editing. Existing links remain usable with their original names.
- Renaming source files is not required: names are written as the ZIP member names before the ZIP is streamed. Source messages stay unchanged.

## Resume interrupted Wi-Fi ZIP downloads (Chrome on iPhone)

The server now accepts **single HTTP byte-range requests** for a saved ZIP link, with `Accept-Ranges: bytes`, exact `Content-Range`, stable ETag, and standard `206 Partial Content`. A matching `If-Range` keeps the response tied to the same immutable ZIP layout. An unmatched validator returns the full archive instead of appending different bytes.

### What to do in Chrome

1. Open the ZIP’s **direct download URL in Chrome**. If Telegram opens an embedded preview, choose Open in Chrome where offered or copy/paste the URL into Chrome.
2. If interrupted, **keep the partial download**. In Chrome’s Downloads list, use **Resume/Retry if offered** (location/name varies by version).
3. Keep the same link, Windows data directory, Wi-Fi IP/port, selected-source access, and partial file. Wait for any old active transfer to stop; `/status` reports activity and `/cancel` stops one if necessary.
4. Do not create a different ZIP link or delete the partial file when trying to resume the existing download. Different links use different validators even if the selection looks similar.

**Browser boundary:** server resume support does not guarantee Chrome on every iOS version preserves a partial file or exposes Resume. A Retry button may start over; simply opening the link again can also create a new full download. If Chrome discarded the partial data or only offers a new download, the server cannot reconstruct the missing local prefix for it. Keep Chrome foregrounded and the laptop awake for the best chance of an uninterrupted transfer. Chrome/iPhone UI and background behavior have not been verified here; no forced/automatic mobile resume is claimed.

### How the laptop avoids re-downloading everything

- ZIP names, order, headers, timestamps, and offsets are deterministic for the saved link. The format stays byte-identical to the v1.7 ZIP layout.
- During streaming, small CRC/offset checkpoints are saved every **4 MiB** of source data and at each file’s end. They live in `data/zip-checkpoints/` as metadata-only JSON; **no source bytes, ZIP parts, or full media cache are stored**.
- On normal sequential resume, finished earlier files can use their saved final CRC without downloading those files again. The interrupted file resumes from the last checkpoint at/before the requested position, replaying less than about 4 MiB plus a 512 KiB source chunk to reconstruct ZIP state. Only the requested missing ZIP bytes are sent to the phone.
- HTTP ranges can address headers, file contents, descriptors, central directory, and trailer—not just file boundaries. The generated suffix is tested against the original ZIP bytes.
- A first-ever arbitrary seek, a pre-v1.8 partial download, missing checkpoints, or a checkpoint lost to an abrupt process/power failure may require fetching more earlier source bytes to reconstruct CRC metadata. The phone can still receive just the requested range, but laptop internet usage may be higher. It is not a zero-replay or zero-additional-data guarantee.
- Checkpoint metadata survives restarts if the data directory remains. Do not delete `wifi-links.json` or `zip-checkpoints/` when resuming. `/purgetemp` does not delete them; `/revokelinks` deliberately deletes saved links and their resume checkpoints.
- Before a response body starts, the service rechecks the selected source message/media identities and sizes, including files skipped with checkpoints. Changed, unavailable, or protected attachments are rejected rather than mixed into the existing ZIP. Legacy snapshots missing a stable media identity require a fresh scan/link; do not append new unverified content to old partials.
- Resume applies to **Wi-Fi browser delivery**, not the optional `/delivery telegram` upload pipeline. Only one active transfer and one range per request are supported; parallel/multipart download-manager requests are not supported.
- There is no new short timeout: default `LAN_LINK_MINUTES=0` remains no automatic expiry. An optional positive expiry only checks when each request starts, never cuts off an active response.

## Sources that are other bots

Ownership is not required. The **personal account** reads received actual attachments in its chat with that bot. Outgoing uploads are excluded. Text lists, external links, inline results not delivered to the chat, and files behind buttons are not automatically retrieved. Obtain attachments through the other bot first. The service does not press its buttons, send commands, trigger deep-link parameters, or bypass protections/deleted/expired/inaccessible content.

## Receipts, links, retries, and safety

- `/skipdone on` (default) skips recorded source items; `/history` shows receipt counts from `data/delivered.sqlite3`.
- In Wi-Fi mode, a receipt means the server finished writing the ZIP response. It cannot prove Chrome/iOS permanently saved/extracted the file. If a late client/storage failure occurred, reuse the saved link for a deliberate re-download. Existing links bypass skip-completed filtering because they represent fixed downloadable snapshots; new queues/jobs still honor it.
- In Telegram mode, receipts are written after successful output-message sends.
- In laptop mode (`/delivery laptop`), receipts are written only after files pass byte-count checks and are renamed from `.part` into their final names on disk (once for the whole ZIP with `/zip on`, or per file with `/zip off`). That proves the file was finalized on this computer's filesystem — unlike Wi-Fi/browser saving elsewhere — but still does not mean you should delete your only backup.
- Incomplete streams do not mark an entire batch complete. A resumed tail marks completion only when server-written range coverage spans the archive; a suffix probe alone is not full delivery. Server-side coverage is still not proof of permanent device storage. A hard crash can lose the latest coverage update, causing a successfully resumed batch to remain pending in new jobs. Exactly-once device storage is not guaranteed.
- Receipt identities are account + source + message + media, not checksums across different messages/chats. Reposts may count as new. Manual device downloads and pre-v1.3 runs are unknown.
- New ZIP links have **no automatic expiry by default** (`LAN_LINK_MINUTES=0`) and can be reused. A positive value enables an optional start window in minutes. Expiry is checked only when a download starts, never to terminate an active transfer.
- Link metadata lives in `data/wifi-links.json` (only item/name/token metadata, no file bytes). Keep it private and preserve it during updates. Links survive process restarts and queue/source/naming changes. Keep the laptop address/port stable for the original URLs to remain reachable. Old in-memory v1.6 links are not migrated; create new links once after updating.
- `/revokelinks` permanently revokes **all** saved links without clearing the queue, names, sessions, or receipts. `/clear` clears the queue **but does not revoke ZIP links**. `/cancel` stops the active stream; it leaves saved links usable for retry. Stop the service to make all links temporarily unreachable.
- A direct `/download/TOKEN` link starts a browser download when opened; a `/batch/TOKEN` landing page offers a download button. Browser prompts may still be required. HEAD inspection reports length/ETag/range support without fetching file bytes. Single ranges are supported; multiple ranges and simultaneous transfers are not. Reopening a direct link intentionally re-downloads its entire fixed ZIP, even after completion.
- The laptop must be running, the data folder retained, the same personal account authorized, source messages still available, and both devices reachable on trusted LAN. Persistent links are not hosted permanent copies. Optional expiry or manual revocation can also make them unavailable.
- Only one active operation is allowed. Multiple links may exist, but simultaneous ZIP transfers are blocked. Keeping links means their small metadata file grows over time; `/revokelinks` removes all records. The bot is owner-only, but anyone on the LAN with a saved link can use it—keep links private.
- The local server checks actual TCP peer addresses (private IPv4/loopback), ignores forwarded headers, serves no project/session files, and disables ordinary access logs. These protections do **not** make public proxying safe. Do not port-forward, tunnel, or reverse-proxy it.
- HTTP is **not encrypted** against a compromised router/local observer. Use only trusted private Wi-Fi. Do not share links or expose source files you are not authorized to save.
- Account/bot sessions and `.env` grant sensitive access. Keep the entire data folder private. Host permissions/encryption, OS paging, logs, and backups are your responsibility. `/clear` does not delete sessions/receipts or source messages.
- `/purgetemp` removes downloaded media folders left by older versions without clearing the queue. New transfers create no media leftovers. `KEEP_HOURS` now controls legacy-folder cleanup only.

## Size and data implications

- Defaults: **10,240 MiB raw batch bytes**, **1,900 MiB per source file**, **5,000 queued files**, **100,000 scanned messages**. `all` is capped, not unlimited.
- Wi-Fi output: one ZIP up to **LAN_MAX_ZIP_MB=3900**, also less than classic ZIP's **4 GiB** limit. Reduce `/batchsize` if too large. No automatic archive splitting.
- The ZIP uses UTF-8 names, STORE mode, CRC/size descriptors, and a small central directory in RAM. No compression/size savings are promised. Streaming checks known metadata sizes; changed/truncated sources stop the job.
- Content-buffer memory is bounded independently of archive size, but Python/Telethon/aiohttp/network buffers and OS memory still matter. The OS may page RAM; no zero-system-disk-use guarantee is made.
- With separate Wi-Fi internet, 1 GB of originals is roughly 1 GB downloaded by the laptop, plus the ZIP transferred locally. Telegram control messages use small additional internet traffic. Cloud saving, connection overhead, and retries can add data. The computer remains a relay; source downloads do not originate solely inside the iPhone Telegram app.
- `/delivery telegram` explicitly uploads the ZIP back to Telegram. It has the smaller of configured output cap and conservative 4,000 × 512 KiB upload cap, and adds full upload + receiving-device internet download traffic. There is no silent fallback. `/zip off` separate-file delivery is available in `telegram` and `laptop` modes (in `laptop` mode files go to disk, not Telegram).
- `/delivery laptop` disk usage: one ZIP is capped by classic ZIP's `<4 GiB` format limit and `MAX_BATCH_MB` raw-byte cap (`LAN_MAX_ZIP_MB` applies to Wi-Fi delivery); separate files follow per-source `MAX_FILE_MB` and `MAX_BATCH_MB`. Free space on the destination drive is checked before starting. Laptop mode uses no extra internet traffic beyond fetching each source from Telegram once (uploading is not done).
- Telegram rate/access/transfer limits still apply. Short flood waits are handled; long waits reported. Do not evade limits with parallel workers/repeated retries.

## Commands

| Command | Purpose |
|---|---|
| `/sources [text]` / `/source LINK_OR_USERNAME` | Choose a group/channel/bot source |
| `/account` | Verify the personal account |
| `/scan [N\|all\|START END]` | Build a queue from history |
| `/pattern PATTERN` | Bulk naming pattern; reset overrides |
| `/preview [page\|full]` | Show names or CSV |
| `/rename N name.ext` / `/resetname N` | Individual override |
| `/prefix "old" \| "new"` | Replace matching filename start in selection; preserve suffix/numbers |
| `/replace "_" \| " "` | Literal replacement in selected stems; preserve extensions |
| `/select 1-10,14` / `/select all` | Choose files by preview numbers/ranges |
| `/revokelinks` | Revoke all persistent links; keep queue/names/receipts |
| `/batchsize [N\|all]` | Show/set maximum files per job |
| `/delivery [wifi\|laptop\|telegram]` | Show/set delivery: local browser ZIP (default), save on this computer, or Telegram upload |
| `/savedir [PATH\|default]` | Show, set, or reset the laptop-mode destination folder on this computer |
| `/zip on` / `/zip off` | ZIP on; separate files in Telegram or laptop mode (not Wi-Fi) |
| `/downloadall [N\|all\|START END]` | New scan and next-batch confirmation |
| `/save` | Confirm current next batch and create link/start chosen delivery |
| `/next` | Advance existing queue; requires skipping on |
| `/skipdone on` / `/skipdone off` | Skip/allow recorded completions |
| `/history` | Receipt counts |
| `/status` / `/cancel` | Progress or stop active work; saved links remain usable |
| `/purgetemp` | Remove old-version media; keep queue/receipts |
| `/clear` | Clear queue/overrides/legacy media; keep receipts/preferences |
| `/help` | Usage |

## Troubleshooting

**Local page won't open:** first test the `/health` URL in Chrome. Use the laptop's real Wi-Fi IPv4, private-network firewall access, no guest isolation/VPN interference, and keep the service running. Never disable the firewall or expose the service publicly as a workaround.

**Old short-expiry links:** update, set `LAN_LINK_MINUTES=0` in your actual `.env`, restart, and create a new link. Persistent v1.8 links are stored on disk; old v1.6 in-memory links cannot survive the upgrade. If revoked or source content is gone, a link cannot be used. On interruption, keep the same partial Chrome download and use Resume/Retry if available. The same URL supports HTTP ranges; starting a new download may still begin at zero.

**Port already in use:** stop old bot instances. If changing LAN_PORT, update the URL and firewall rule to match, then restart.

**Disk-space preflight:** `/delivery laptop` intentionally checks free disk space because it saves files to that folder (`/savedir PATH` chooses another folder, or reduce `/batchsize`). Wi-Fi and Telegram modes never use a GiB media disk-space preflight — if they do, an old version/process is running. Replace the entire new app folder, restart the correct project, and check `/status`. Small database/session writes can still fail on a completely full system disk.

**Saved laptop-mode files missing from the bot:** `/delivery laptop` saves on the machine running `app.bot`. If that is a VPS or a Docker container, check that machine's folder (`LOCAL_DOWNLOAD_DIR`, or `/savedir` in chat), not your home laptop. Saved files are never removed by `/clear` or `KEEP_HOURS`.

**Missing telethon/aiohttp:** install `requirements.txt` with the same `.venv` Python used to run the bot.

**Wrong bot-account session:** stop, remove only `account.session` and its journals from configured DATA_DIR, then log in with your personal phone. Keep receipts, `.env`, and `bot.session`.

**ZIP too large:** lower `/batchsize`, then `/save`. The queue remains; no media disk cleanup is needed for this limit.

## Verification and layout

```bash
python -W error::ResourceWarning -m unittest discover -s tests -v
python -m compileall -q app tests scripts
python scripts/check_no_secrets.py --history
```

200 local tests (194 runtime tests plus six repository-safety tests), covering the existing 182 checks — an intentionally interrupted loopback HTTP ZIP download resumed via Range into a valid archive, checkpoint/restart recovery, range boundaries, stable validators, source identity checks, and loopback HTTP ZIP downloads, persistent/reusable/revoked links and restart recovery, prefix/quoted-space edits, file selection, expiry-at-start-only checks, peer checks, no Telegram media upload in Wi-Fi mode, no application media-file writes in Wi-Fi/Telegram modes, receipt/queue behavior, naming, ZIP integrity, and bounded-memory upload tests — plus 18 laptop-mode tests (ZIP and separate/empty/renamed file saving, atomic `.part` finalize, collision non-overwrite, partial-failure/cancel cleanup, per-item vs all-at-once receipts, persistence across `/clear`/`KEEP_HOURS`, disk-space preflight, `/savedir` validation/permissions/revision invalidation, and a 32 MiB streamed ZIP under 8 MiB traced allocations). Telegram account traffic is mocked. Synthetic resumable generator/uploader and laptop-write streams check bounded allocations; these are not whole-process RSS/live-network benchmarks.

**Not verified here:** actual Windows firewall/router/iPhone Chrome resume UI or background behavior, real Telegram transfers, Docker build/LAN publication, or permanent device saving. Try one small non-sensitive file first.

```text
app/bot.py       Telegram commands, queue, account reads, delivery orchestration
app/lan.py       Private-LAN bearer links, mobile page, HTTP ZIP stream
app/streaming.py Original ZIP layout and optional MTProto upload
app/resume.py    Deterministic ZIP ranges and small persistent CRC checkpoints
app/core.py      Safe names, patterns, item/media identity
app/ledger.py    Durable SQLite receipts
app/config.py    Environment settings and caps
app/login.py     Trusted-terminal personal-account login
tests/           Offline tests and loopback HTTP integration
```
