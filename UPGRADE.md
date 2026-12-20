# Update an existing Windows installation to v1.2 — bot-chat sources

The earlier source list filtered out private chats with other bots. This update adds them as sources, without requiring ownership of the source bot.

## Install the update without losing your login

1. Stop the existing bot terminal with **Ctrl+C**.
2. Extract this ZIP into a **separate folder**.
3. Copy its **`app` folder** into your existing `telegram-batch-bot` project folder and choose **Replace files**.
4. Keep your existing **`.env`**, **`data`**, and **`.venv`** unchanged. Do not delete the account session or log in again just to update.
5. Restart in your existing project folder:

```powershell
.\.venv\Scripts\python.exe -m app.bot
```

## Select the other bot

In your private chat with your control bot:

```text
/account
/source @OtherBotUsername
/scan 1000
/preview
/zip on
/save
```

Replace `@OtherBotUsername` with the username of the bot that has delivered your files. Alternatively, use `/sources` and search or tap its `[Bot]` entry.

`/scan 1000` inspects the latest 1,000 **messages** in that chat and collects all received file attachments in the window. `/scan all` and date ranges also work, subject to safety caps described in README.

## Scope

- The personal account session reads the other bot's chat history; ownership of the other bot is not required.
- Files must already have been delivered into that account's chat with the other bot.
- Outgoing files you uploaded to that bot are excluded.
- Text-only listings, links, and buttons are not files. Obtain the attachments through the other bot's normal interface first.
- This tool does not send commands to the other bot, press its buttons, trigger deep links, or bypass access/content protections.
- The control bot itself is excluded to avoid recursive collection of its outputs; normal private chats with people remain excluded.
- Existing main/archive discovery and direct group/channel selection are preserved.

## Verification

50 local automated tests passed, including bot discovery, direct bot selection, incoming-only scans, and exclusions for the control bot and ordinary personal chats. Telegram responses are mocked in the tests; live transfer behavior still needs to be verified with your account.
