# Update an existing Windows installation to v1.1

This update adds explicit main/archive scanning, search by username, direct group selection, and account diagnostics. It does not claim a confirmed cause for a particular missing group.

1. Stop the bot terminal with **Ctrl+C**.
2. Extract this ZIP to a **separate folder**.
3. Copy the extracted **`app` folder** into your existing `telegram-batch-bot` project, choosing **Replace files**. You may copy the new README and tests too.
4. Keep your existing **`.env`**, **`data`**, and **`.venv`** unchanged. Do not delete your account session or run login again just to apply this update.
5. In your existing project folder, restart:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

6. In your private bot chat:

```text
/account
/sources
```

Verify the account is the one that belongs to the missing group. Search with `/sources part-of-title` or `/sources username`. Use Next to browse all pages.

If it is still missing, select directly:

```text
/source @groupusername
```

For a private group, send `/source` followed by a **current group invite link** to your own bot. The bot checks existing membership; it does not join automatically. Do not send private invite links or credentials to support/public chats.

Once selected:

```text
/scan 1000
/preview
/zip on
/save
```

Protected sources are now labeled instead of silently hidden, but export remains blocked. Explicit archive scanning and direct selection are improvements, not a guarantee that every Telegram membership can be enumerated. If the problem persists, report the error text and whether `/account` identifies the right account—never send session files, tokens, phone numbers, or private links.

## Login safeguard

The updated login script explicitly requests a personal phone number, rejects bot-token-like input at that prompt, and reports an existing bot account session immediately. Existing correct sessions do not need to be recreated.

## Verification

44 local automated tests passed. The new paths were tested using mocked Telegram responses, not a live account. An initial Telegram scan with your account is still needed to confirm the missing group can be accessed.
