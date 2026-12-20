# v1.3 — automatic batch downloads + skip completed files

The Telegram attachment download box/arrow does not need to be clicked. This service downloads the underlying attachments directly through your account, automatically for the batch you confirm.

## Update Windows without losing your login

1. Stop the running service with **Ctrl+C**.
2. Extract this ZIP to a **separate folder**.
3. Copy its entire **`app` folder** into your existing project folder, replacing files. Copy the whole folder because this version adds **`app/ledger.py`** and changes `core.py` as well as `bot.py`.
4. Keep **`.env`**, **`data`**, and **`.venv`** unchanged. No new login or dependency installation is required if v1.2 was already working.
5. Restart from your existing project folder:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

## Download all pending files

In your private chat with the control bot:

```text
/source @OtherBotUsername
/skipdone on
/zip on
/downloadall
```

Tap **Download all pending files** once. It will collect and download all pending attachments in the history window, apply your current naming pattern, package ZIPs, and send them back. No selecting or clicking each source file is needed.

- `/downloadall` scans history up to the configured safety cap. It reports limits if reached; it does not promise unlimited history or bypass MAX_BATCH_MB/MAX_FILE_MB.
- `/downloadall 1000` uses the latest 1,000 messages.
- `/downloadall START-DATE END-DATE` uses an inclusive UTC date range.
- `/downloadall` replaces the current batch and clears individual overrides. It preserves the bulk pattern and ZIP setting. Use `/preview`, make any individual changes, then `/save` if you need another confirmation.

## What "skip completed" means

Starting in v1.3, `data/delivered.sqlite3` records source items after the service downloads them and successfully sends their document/ZIP to your control bot chat. Later scans and saves skip recorded completions with `/skipdone on` (the default), including after restarting. `/history` shows counts.

- It cannot detect files you manually downloaded on your phone/browser, or deliveries made by earlier versions without this ledger.
- A failed/pending output is not marked complete. Partial successful outputs are recorded individually (or per ZIP's contents), so retrying skips those and keeps remaining planned names.
- Unfinished downloads are retried from scratch, not byte-resumed.
- This identifies source message/media pairs, not identical file bytes across different messages or chats.
- A crash or network interruption between a successful send and writing its receipt can still cause a duplicate on retry.
- `/clear` preserves receipts. Keep the data directory/volume during future updates.
- For intentional re-downloads: `/skipdone off`, then scan again. Turn it back on afterward.

Downloads run on the service's computer/server. The result is sent to Telegram. You must still save the final ZIP/documents to your device through Telegram's normal download/share controls; the service cannot silently write into iPhone Files or browser Downloads.

Source bot ownership is not required. Files must already be real attachments in your account's chat history. The tool does not click the other bot's inline buttons, send it commands, follow external download links, or bypass protected content.

## Verification

68 local automated tests passed, including durable receipt persistence, skip/re-download options, partial retries, download-all confirmation, bot chat scanning, ZIP creation, and owner-only access. Tests mock Telegram traffic; live account transfers have not been verified here.
