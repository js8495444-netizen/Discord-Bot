import asyncio
from pathlib import Path
import discord
from discord.ext import commands
import config
from firebase_sync import pull_all_from_firebase
from web_dashboard import start_dashboard


class ModBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.presences = True
        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
            case_insensitive=True,
            max_messages=200,
        )
        self._web_runner = None

    async def setup_hook(self):
        await pull_all_from_firebase()
        cogs_dir = Path(__file__).parent / "cogs"
        for file in sorted(cogs_dir.glob("*.py")):
            if file.name.startswith("_"):
                continue
            await self.load_extension(f"cogs.{file.stem}")
        print("Cogs loaded successfully.", flush=True)

        self._web_runner = await start_dashboard(self)
        try:
            synced = await self.tree.sync()
            print(f"Synced {len(synced)} slash command(s).", flush=True)
        except Exception as e:
            print(f"Slash sync warning: {e}", flush=True)

    async def close(self):
        if self._web_runner:
            await self._web_runner.cleanup()
        await super().close()

    async def on_ready(self):
        print(f"Bot Online: {self.user} (Owner locked to ID: {config.OWNER_ID})", flush=True)

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        if isinstance(error, (commands.CheckFailure, commands.CommandNotFound)):
            return
        raise error


async def main():
    if not config.DISCORD_TOKEN or config.DISCORD_TOKEN.startswith("APNA_"):
        raise RuntimeError(".env mein apna naya reset kiya hua DISCORD_TOKEN dalo!")
    bot = ModBot()
    async with bot:
        await bot.start(config.DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
