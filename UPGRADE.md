# v1.4 — choose the number of files per batch

## Update your Windows installation

1. Stop the bot terminal with **Ctrl+C**.
2. Extract this ZIP to a **separate folder**.
3. Copy its entire **`app` folder** into your existing project folder and choose **Replace files**.
4. Keep your existing **`.env`**, **`data`**, and **`.venv`** unchanged. This preserves your account login, completion receipts, and queued files. No new dependencies or login are needed if v1.3 worked.
5. Restart in your existing project folder:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

## Example: download 20 files per batch

If the source is already selected:

```text
/skipdone on
/batchsize 20
/zip on
/downloadall
```

If needed, select it first with `/source @OtherBotUsername`.

The confirmation will show up to **20 files** for this job, and how many additional files stay queued. Confirm once; individual files are downloaded automatically.

After delivery:

```text
/next
```

Confirm the next batch. Repeat `/next` until there are no pending files. It consumes the existing queue without re-scanning or re-downloading recorded completions. `/save` also respects the file-count setting.

## Other settings

```text
/batchsize
/batchsize 10
/batchsize all
```

These show the current setting, change it to at most 10 files per job, and remove the count cap respectively. The preference persists across restarts and `/clear`. Valid numeric values are 1 through configured `MAX_FILES` (5,000 by default).

## Important details

- This setting counts **files**, not messages. `/scan 1000` and `/downloadall 1000` still scan a window of 1,000 messages; they do not mean 1,000 files per batch.
- The final batch may contain fewer files than the setting.
- The remaining queue is not thrown away. Planned filenames and numbering are preserved across `/next`; byte/disk checks apply to the current job only.
- `/next` requires `/skipdone on`; otherwise use `/skipdone on` first. `/save` with skipdone off deliberately permits re-downloading the current prefix.
- `/downloadall` creates a fresh scanned queue. Use `/next` to finish the existing queue instead of repeatedly re-scanning.
- Existing file, byte, disk, scan, and Telegram limits remain in force. A count limit does not bypass them. If the scan hit a history cap, use additional date ranges to collect older files afterward.
- Files are oldest first within the collected window; a capped scan is not guaranteed to include the globally oldest files.
- Changing the source clears its old queue, as before. Completion receipts remain intact and scoped to their account/source.
- The setting controls a download job's file count, not the number of files in each ZIP. Telegram/output-size caps may require more than one ZIP per job.
- Each next batch is explicitly confirmed; there is no unattended loop. The service still cannot detect manually downloaded device files or silently save into the iPhone filesystem.

## Verification

81 local automated tests passed. New coverage includes persistent batch-size settings, invalid values, delivery caps, remainder preservation, next-batch progression, stable planned names, exhausted queues, and active-batch preflight. Telegram transfers are mocked in these tests; live account transfers remain to be verified by the operator.
