from discord.ext import commands
import config


class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="cmds", aliases=["help"])
    @commands.check(config.is_owner)
    async def list_commands(self, ctx: commands.Context):
        help_text = (
            "**NMC Bot Commands:**\n"
            "• `!nmc <prompt>` *(case-insensitive: `!NMC` / `!nmc`)* — AI agent command (Owner + Dashboard-allowed roles with cooldown & permissions)\n"
            "• `!scan [limit]` — Last `limit` messages (5–200) ko `rules.txt` ke against scan karke warning deta hai (Owner only)\n"
            "• `!mirror` *(alias: `!chenal`)* — Private Forum mirror banata hai har text channel ke live 2-way sync ke liye (Owner only)\n"
            "• `/url @user` ya `/url @role` *(ya `!url`)* — User/Role ko URL post karne ki permission deta hai (Owner only)\n"
            "• `/unurl @user` ya `/unurl @role` *(ya `!unurl`)* — User/Role se URL permission wapas leta hai (Owner only)\n"
            "• `!cmds` *(alias: `!help`)* — Yeh command list dikhata hai"
        )
        await ctx.send(help_text)


async def setup(bot: commands.Bot):
    await bot.add_cog(Moderation(bot))
