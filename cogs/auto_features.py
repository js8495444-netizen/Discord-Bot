from collections import defaultdict, deque
from datetime import timedelta
import time
import discord
from discord.ext import commands
import config
from dashboard_store import load_dashboard_config


class AutoFeatures(commands.Cog):
    """Lightweight zero-AI server automation: Anti-Spam, Auto-Welcome/Role, and Audit Logs."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._msg_times: dict[int, deque[float]] = defaultdict(lambda: deque(maxlen=15))

    async def _send_audit(self, guild: discord.Guild, title: str, description: str, color=discord.Color.orange()):
        cfg = load_dashboard_config().get("audit_log", {})
        if not cfg.get("enabled", False):
            return
        cid = str(cfg.get("channel_id") or "").strip()
        if not cid.isdigit():
            return
        ch = guild.get_channel(int(cid))
        if ch and hasattr(ch, "send"):
            try:
                embed = discord.Embed(title=title, description=description[:3500], color=color)
                await ch.send(embed=embed)
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        if message.author.id == config.OWNER_ID:
            return

        cfg = load_dashboard_config().get("anti_spam", {})
        if not cfg.get("enabled", False):
            return

        max_msgs = max(3, int(cfg.get("max_messages", 5)))
        window = max(2, int(cfg.get("window_seconds", 5)))
        timeout_mins = max(1, int(cfg.get("timeout_minutes", 5)))

        now = time.time()
        dq = self._msg_times[message.author.id]
        dq.append(now)
        while dq and (now - dq[0]) > window:
            dq.popleft()

        if len(dq) >= max_msgs:
            dq.clear()
            try:
                await message.delete()
            except discord.HTTPException:
                pass
            if isinstance(message.author, discord.Member):
                try:
                    await message.author.timeout(
                        timedelta(minutes=timeout_mins),
                        reason=f"Auto Anti-Spam: {max_msgs}+ messages in {window}s",
                    )
                    await message.channel.send(
                        f"🔇 {message.author.mention} has been timed out for **{timeout_mins}m** for spamming.",
                        delete_after=15,
                    )
                    print(f"[ANTI-SPAM] Timed out {message.author} for {timeout_mins}m", flush=True)
                    await self._send_audit(
                        message.guild,
                        "🔇 Anti-Spam Timeout",
                        f"**User:** {message.author.mention} (`{message.author.id}`)\n**Channel:** {message.channel.mention}\n**Action:** {timeout_mins}m timeout ({max_msgs} msgs in {window}s)",
                        discord.Color.red(),
                    )
                except discord.Forbidden:
                    pass

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        cfg = load_dashboard_config().get("welcome", {})
        if cfg.get("enabled", False):
            role_id = str(cfg.get("auto_role_id") or "").strip()
            if role_id.isdigit():
                role = member.guild.get_role(int(role_id))
                if role:
                    try:
                        await member.add_roles(role, reason="Auto-Role on join")
                    except discord.HTTPException:
                        pass

            ch_id = str(cfg.get("channel_id") or "").strip()
            if ch_id.isdigit():
                ch = member.guild.get_channel(int(ch_id))
                if ch and hasattr(ch, "send"):
                    tpl = str(cfg.get("message") or "Welcome {user} to **{server}**!")
                    text = tpl.replace("{user}", member.mention).replace("{server}", member.guild.name)
                    try:
                        await ch.send(text[:1950])
                    except discord.HTTPException:
                        pass

        await self._send_audit(
            member.guild,
            "📥 Member Joined",
            f"**User:** {member.mention} (`{member.id}`)",
            discord.Color.green(),
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if member.bot:
            return
        await self._send_audit(
            member.guild,
            "📤 Member Left",
            f"**User:** {member.display_name} (`{member.id}`)",
            discord.Color.light_grey(),
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(AutoFeatures(bot))
