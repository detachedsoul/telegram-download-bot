"""Run interactively on a trusted machine, never through the bot chat."""
import asyncio
import os
from telethon import TelegramClient
from .config import Config


def personal_phone():
    value = input("Your PERSONAL Telegram phone number (with country code, NOT a bot token): ").strip()
    if ":" in value:
        raise SystemExit("That looks like a bot token. Put it in .env under TELEGRAM_BOT_TOKEN, not here. Run login again with your personal phone number.")
    return value


async def main():
    os.umask(0o077)
    config = Config.load(require_bot=False)
    print("Sign in only on this trusted terminal. Never send login codes or this session file to anyone.")
    client = TelegramClient(str(config.data / "account"), config.api_id, config.api_hash)
    try:
        await client.start(phone=personal_phone)
        me = await client.get_me()
        if me.bot:
            raise SystemExit("The existing account.session belongs to a bot. Stop the service, remove only account.session and its journal files from DATA_DIR, then run login again with your PERSONAL phone number. Do not delete .env or bot.session.")
        name = " ".join(value for value in (me.first_name, me.last_name) if value)
        print(f"Signed in as {name}. Private bot owner ID: {me.id}")
        print("Session saved in your data directory. Keep this directory private.")
    finally:
        await client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
