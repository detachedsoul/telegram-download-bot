"""Run interactively on a trusted machine, never through the bot chat."""
import asyncio
import os
from telethon import TelegramClient
from .config import Config

async def main():
    os.umask(0o077)
    config = Config.load(require_bot=False)
    print("Sign in only on this trusted terminal. Never send login codes or this session file to anyone.")
    client = TelegramClient(str(config.data / "account"), config.api_id, config.api_hash)
    await client.start()
    me = await client.get_me()
    print(f"Signed in. Private bot owner ID: {me.id}")
    print("Session saved in your data directory. Keep this directory private.")
    await client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
