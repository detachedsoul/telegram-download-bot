# v1.5 — one ZIP per batch, without local media storage

This release replaces the disk-based transfer path. Windows relays small chunks through RAM into one ZIP uploaded to Telegram. It does not store source files or the complete ZIP on your laptop, and it does not hold the whole archive in RAM. Small login/settings/receipt files remain.

## Update Windows, preserving login and queue

1. Stop the bot terminal with **Ctrl+C**. Stop any other old instance too.
2. Extract this ZIP into a **separate folder**.
3. Copy the extracted entire **`app` folder** into your existing project, replacing files. This is important: **`app/streaming.py` is new**.
4. Keep your existing **`.env`**, **`data`**, and **`.venv`** unchanged. No new dependency or login is needed if v1.4 worked.
5. Restart from the same existing project folder:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

In Telegram:

```text
/status
/purgetemp
/zip on
/batchsize 10
/save
```

`/status` should report **bounded RAM streaming**. `/purgetemp` removes old-version temporary media without clearing your queue, sessions, or completion receipts. `/save` confirms the next batch from your existing queue. If no queue exists, select your source with `/source @OtherBotUsername`, then run `/downloadall`.

Tap the one batch confirmation. The service streams the source attachments, applies renamed ZIP entries, and sends you **one ZIP**. Use `/status` for progress and `/next` to confirm the next queued batch afterward.

## Receiving the ZIP on your iPhone

Open the received ZIP and use **Share → Save to Files**. This is the one archive to save, rather than one action for every source file. It is not silently written to the iPhone filesystem.

Where your receiving Telegram client supports auto-download, enable its own file-download setting. This may populate Telegram's cache rather than export into your preferred folder. The bot cannot change device settings, force browser downloads, grant permissions, or guarantee automatic saving on any device.

## Changes and limits

- No source-file/complete-ZIP disk writes, full in-memory archive, or GiB media disk preflight. Ordinary system disk space is still needed for Python, sessions, settings, and receipts. OS paging/swap is outside the application's control.
- Each ZIP job sends **exactly one archive**. A batch over the smaller of configured `MAX_FILE_MB` and the conservative Telegram streaming cap (4,000 × 512 KiB) is rejected **before transfer**. Reduce `/batchsize`; the queue is kept. The default output cap remains 1,900 MiB, including archive headers.
- Streaming ZIP uses STORE, not compression; it packages files but does not promise size reduction. It uses standard UTF-8 ZIP headers and trailing CRC/size descriptors.
- The Windows process stays online and uses internet bandwidth in both directions. Only the final result is then downloaded by the receiving device through Telegram.
- Failed/incomplete ZIP jobs write no completion receipts or local media leftovers. Retry restarts the stream. Telegram may temporarily retain unsent uploaded parts until its own expiry.
- Completion receipts from previous versions remain valid. Manual device downloads are still unknown; reposts in different source messages may count as new files.
- A network interruption after a final send but before receipt recording can still result in a duplicate on retry.
- `/zip off` also streams separate renamed documents without local media files, but your requested one-ZIP workflow uses `/zip on`.
- Bot-chat discovery, rename patterns, individual overrides, batch counts, queue progression, and owner-only controls are preserved.

## First check

Try `/batchsize 1` with one small non-sensitive file first. Verify that the ZIP opens on your iPhone, then restore your desired batch count. Live Telegram and iPhone behavior are not verified by offline tests.

98 local tests passed. Tests check ZIP readability/CRC/length, upload part handling, cancellation cleanup, no media-file writes, durable receipts, and queue behavior. A synthetic 64 MiB ZIP stream uses under 8 MiB peak traced generator/uploader allocations in the test; this is not a whole-process/live-network memory measurement.
