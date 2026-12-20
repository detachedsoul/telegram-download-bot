# v1.7 — persistent ZIP links, file selection, prefix and character renaming

## Update Windows

1. Stop the bot terminal with **Ctrl+C**.
2. Extract this ZIP to a separate folder and copy its **entire `app` folder** over your existing project's app folder.
3. Keep your existing **`.env`**, **`data`**, and **`.venv`**. In your actual `.env`, change/add:

```dotenv
LAN_LINK_MINUTES=0
```

`0` means **no automatic expiry**. If your old `.env` still says `15`, that explicit value still applies to newly created links until you change it and restart. The old limit only affected when downloads could start; it never cut off a running transfer.

4. v1.6 already had the required dependencies. If upgrading from an earlier version, copy `requirements.txt` and install:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

5. Start:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

Keep your existing working LAN_BASE_URL/firewall setup. The direct Wi-Fi path is unchanged: source Telegram attachments → Windows RAM → iPhone browser. No full source files/ZIP on the laptop and no ZIP upload back to Telegram in Wi-Fi mode.

## Select → rename → preview → one ZIP

```text
/source @OtherBotUsername
/scan all
/pattern {stem}{ext}
/preview
/select 1-10,14,20-25
/prefix "naruto_episode_" | "naruto episode "
/preview
/delivery wifi
/batchsize all
/save
```

The selection above is only an example. Use numbers/ranges matching your current preview. `/pattern {stem}{ext}` restores original names for editing and resets overrides, so apply it before custom renames. If you already have a queue/selection/names you want to keep, skip `/source`, `/scan`, and `/pattern` rather than resetting them.

Confirm **Create Wi-Fi ZIP link**. The bot gives you:

- A **landing-page link** with a download button.
- A **direct ZIP download link**. Open it in Safari on your iPhone to start a browser download (Safari may ask for confirmation).

Your chosen files, with the previewed names, arrive **inside one ZIP**, not as separate files. `/batchsize all` includes the entire selection in one job if it fits ZIP/byte caps. With `/batchsize 10`, the next ZIP takes up to ten selected files; `/next` advances the rest.

## Prefix-only rename: preserve numbers and everything afterward

```text
/prefix "naruto_episode_" | "naruto episode "
```

Examples:

```text
naruto_episode_10_1080p.mkv    → naruto episode 10_1080p.mkv
naruto_episode_011_[sub].mkv  → naruto episode 011_[sub].mkv
bonus_naruto_episode_10.mkv  → unchanged (prefix is not at the start)
```

This edits **currently planned names**. It does not generate new episode numbers, change leading zeros, or edit the extension. Matching is literal and case-sensitive.

## Replace certain characters only

```text
/replace "_" | " "
```

That replaces every underscore with one space in selected filename stems, keeping all other characters and final extensions as they are (subject to normal safe-name/collision handling).

```text
naruto_episode_10-[1080p].mkv → naruto episode 10-[1080p].mkv
```

**Use quotes:** `" "` is a space, `""` means delete. Example deletion: `/replace "[unwanted]" | ""`. Existing unquoted `old text | new text` syntax still works but trims surrounding spaces. Both `/prefix` and `/replace` apply to all **selected queued files**, including later batches, not excluded files. `/rename N filename.ext` is still available for one item.

## Selection

- `/select 1-10,14,20-25` replaces the selection using inclusive preview-number ranges.
- `/select all` restores all queued files.
- `/preview` labels selected/excluded files. Numbers can change after completed entries are removed at `/save`/`/next`; get a fresh preview before changing a selection.
- Internally the selection uses message IDs, so removing completed files does not accidentally select different remaining files.
- Excluded files stay queued; new scans/sources reset selection to all.
- `/pattern` still edits the entire queue and resets overrides; `/prefix` and `/replace` are selection-scoped.

## Persistent, reusable links

New links default to **no automatic expiry**. They are reusable, and their small token/selection/name metadata is saved in **`data/wifi-links.json`**, not the archive bytes.

- Each link freezes the source files and renamed ZIP entry names **when it is created**. Later renames, source changes, new links, `/next`, and `/clear` do not alter/revoke existing links.
- To get a ZIP with new names, rename first, then `/save` and create a new link. An old link deliberately keeps the old snapshot.
- Links survive service restart if the data directory is kept, the same account remains signed in, and the laptop IP/port stays the same. Use a router DHCP reservation for stable URLs. The service must still run and both devices must be reachable on the LAN. Source messages must still exist/be accessible.
- Old v1.6 in-memory links are not migrated; create new links after upgrading.
- A failed transfer retries **the same link** from the beginning. Discard partial browser downloads. There is no range/byte resume or archive cache, so each retry/re-download fetches the source bytes again.
- Reopening an existing link intentionally re-downloads that exact ZIP even if receipts exist. `/skipdone on` still filters **new jobs/queues**, not deliberate downloads from fixed links.
- `/cancel` stops active work but does not revoke links. `/revokelinks` permanently revokes **all saved links**, without clearing the queue/names/sessions/receipts. `/clear` clears the queue, **not saved links**.
- A positive `LAN_LINK_MINUTES` optionally limits when a new download can start, but expiry never terminates an active stream.
- Anyone on the LAN with the bearer link can use it; persistence increases the need to keep it private. HTTP is not protected against compromised local-network observers. Use trusted Wi-Fi only, never forward/tunnel/proxy the port publicly. One transfer at a time remains enforced.

## Unchanged limits and behavior

- One standard ZIP per job; reduce count if it exceeds LAN_MAX_ZIP_MB (default 3,900 MiB) or classic ZIP's less-than-4-GiB cap. Raw-batch/per-file caps still apply.
- No media disk files or full-memory archive; small metadata/session/receipt storage remains. Windows may manage paging independently.
- Safari controls prompts/destination. Use **On My iPhone** in Safari download settings to avoid an iCloud upload. Bot cannot silently set permissions or force saving.
- Receipt means the server finished writing the full response, not proof of permanent device saving. Fixed links allow a retry without manipulating skip settings.
- Bot sources, naming templates, individual edits, batch counts, progress, skip-completed, legacy cleanup, and explicit Telegram fallback remain.

## Verification

143 local tests passed, covering persisted/reusable/revoked links and server restart, no expiry cutoff after start, selection ranges and ZIP member matching, prefix-only number preservation, exact space replacements, queue progression, and streaming ZIP integrity. Telegram responses are mocked; real Windows/router/Safari/account behavior still needs a small end-to-end check on your network.
