> **Updating to v1.9?** Stop the bot first. Update the entire `app/` folder plus `README.md`/`SECURITY.md` (and `Dockerfile` and `compose.yaml` if you use Docker), run `pip install -r requirements.txt` in your `.venv`, and keep your existing `.env` and `data/` folder untouched (sessions, queue, names, links, checkpoints, and receipts are preserved). Default delivery stays **Wi-Fi** — disk saving happens only if you run `/delivery laptop`. Optional new `.env` key `LOCAL_DOWNLOAD_DIR=./downloads` (defaults to `./downloads` even if you do not add it) and bot command `/savedir PATH` choose where laptop-mode files are saved, outside `DATA_DIR`. In Docker, the updated `compose.yaml` adds named volume `telegram-downloads` at `/app/downloads` (recreate the container with `docker compose up -d --build`; `down` without `-v` keeps it). The notes below are the original v1.8 guide.

# v1.8 — resumable Wi-Fi ZIP streaming, Chrome-first instructions

## What is new

Wi-Fi ZIP links now support standard **HTTP byte-range resume** with stable validators and small persistent ZIP checkpoints. The source files/complete ZIP are still **not stored on your laptop**, and the ZIP is still **not uploaded back to Telegram** in Wi-Fi mode.

Chrome is your receiving browser. The server can supply missing bytes, but **Chrome/iOS must preserve the partial file and request resume**. There is no claim that every Chrome/iOS version offers Resume or that a Retry control always resumes rather than starts over.

## Update your Windows installation

1. Stop the bot with **Ctrl+C** and close any old duplicate process.
2. Extract this ZIP separately.
3. Copy its **entire `app` folder** into your existing project, replacing files. **`app/resume.py` is new.** Do not update only bot.py.
4. Keep your actual **`.env`**, **`data`**, and **`.venv`** unchanged. Your login, selected queue, names, saved links, and receipts are preserved. Keep `LAN_LINK_MINUTES=0` for no automatic expiry.
5. If v1.6/v1.7 already worked, no new dependencies or login are needed. Earlier installs should also copy requirements.txt and install with the same .venv Python.
6. Restart from your existing project folder:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

Keep the same working `LAN_BASE_URL`, IP/port, and private-network firewall rule. Keep the laptop awake/running and both devices on mutually reachable trusted Wi-Fi.

## Download and resume in Chrome on your iPhone

For a new batch, use your usual selection/rename workflow, then `/save` and confirm:

```text
/scan all
/pattern {stem}{ext}
/preview
/select 1-10
/prefix "naruto_episode_" | "naruto episode "
/preview
/batchsize all
/save
```

This is only an example. Skip scan/pattern/select commands if you already have a prepared queue/names you want to keep; they change/reset those choices. `/replace "_" | " "` still replaces underscores with spaces. The selected renamed files remain inside one ZIP.

Open the **direct ZIP download link in Chrome**. If Telegram uses an embedded browser, choose Open in Chrome where offered or paste the link in Chrome yourself. The landing-page link also has a download button.

If interrupted:

1. **Keep the partial Chrome download. Do not delete it.**
2. Open Chrome's Downloads list and use **Resume/Retry if offered**. Location/wording and behavior vary by version.
3. Use the same link and leave the laptop/data folder/source files unchanged. Keep Chrome foregrounded during large downloads; iOS may suspend background work.
4. If the old transfer is still active, wait/check `/status`; `/cancel` stops it without revoking the persistent link or deleting checkpoints.

**Important:** reopening the link as a new download may start at zero. A Retry button can also start over depending on Chrome/iOS. If Chrome discarded the partial file or does not request a byte range, this service cannot force it to resume. It will supply the full archive instead. No change to the server can guarantee mobile-browser partial-file retention.

## What is persisted (metadata only)

- `data/wifi-links.json`: link token, source/item identity, chosen names/order, sizes/dates.
- `data/zip-checkpoints/`: CRC/offset checkpoints approximately every **4 MiB**, file-final CRCs, and server-written response-range coverage.
- Existing sessions/settings/completion receipts remain as before.

None of these contains file payloads or ZIP fragments. Keep them during updates/restarts. Ordinary small disk writes are still necessary; Windows may manage paging independently.

A normal sequential resume skips earlier completed source files via their final CRCs and replays less than about **4 MiB plus one 512 KiB source chunk** near the interruption before continuing. A first arbitrary seek or missing/pre-v1.8 checkpoint history can require more earlier source reads. Only the requested missing ZIP bytes are sent to the phone. Each fresh full download still fetches all its original bytes; there is no media cache.

## Integrity and completion

- Names, order, ZIP headers/dates, and layout stay fixed per saved link; existing v1.7 ZIP format is byte-compatible.
- Full responses advertise `Accept-Ranges: bytes` and stable ETag; range responses use `206` and exact `Content-Range`/length. HEAD reports metadata without fetching source bytes. Mismatched If-Range returns a full `200`; invalid/multiple ranges return `416`.
- Before starting a body, the service verifies source attachment IDs/sizes and access, even for earlier files whose bytes will be skipped. Changed/unavailable/protected sources are not mixed with old bytes. An old link lacking a stable media ID must be recreated from a fresh scan.
- A suffix probe alone is not full batch completion. Receipts require a completed final response plus server-written coverage spanning the archive. They still cannot prove Chrome saved/extracted a permanent file. A hard crash can lose recent coverage accounting, leaving a successfully resumed item pending in new scans; this does not mean the assembled ZIP is invalid.
- If a source changed, do not append a different newly generated archive to an old partial file. Create a fresh link/download instead.

## Features and limits retained

- Persistent reusable links, no automatic expiry by default, immutable selection/name snapshots, explicit `/revokelinks`.
- File selection, prefix/character renaming, individual overrides, previews, batch counts, `/next`, skip-completed records, bot-chat sources, and owner-only bot commands.
- Direct local Wi-Fi transfer without ZIP upload to Telegram or full media/ZIP storage on Windows.
- One standard ZIP under configured size/classic ZIP limits, one active transfer. Parallel or multipart-range download-manager requests are not supported.
- `/cancel` keeps links/checkpoints. `/purgetemp` only removes old media leftovers. `/revokelinks` revokes all links **and removes their resume checkpoints**. `/clear` still clears the queue, not saved links/checkpoints.
- Positive optional expiry is checked at the start of each request, not during an active transfer. Keep zero for persistent resume links.
- HTTP links remain private bearer links for trusted Wi-Fi only. Do not share, port-forward, tunnel, or publicly proxy them.
- `/delivery telegram` is still an explicit, higher-internet-traffic fallback. Resumable HTTP support applies only to `/delivery wifi`.

## Verification and recommended first check

176 local automated tests passed, including an interrupted HTTP ZIP response resumed from its actual received byte count, checkpoint recovery across restart, all byte-start positions/sampled bounded ranges, CRC validity of concatenated ZIPs, source-change rejection, single-range HTTP semantics, metadata-only storage, and bounded-memory synthetic streams.

Tests use real loopback HTTP but mocked Telegram source reads. **Real Chrome on iPhone resume/background UI, Windows Wi-Fi/firewall behavior, and live Telegram offset transfers were not tested here.** Try one small non-sensitive file first, then test interruption/resume in your own Chrome version before relying on a large batch.
