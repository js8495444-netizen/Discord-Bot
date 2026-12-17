from collections import defaultdict, deque
from datetime import timedelta
import re
import time
import discord
from discord.ext import commands
import config
from dashboard_store import load_dashboard_config


def _has_allowed_role(member: discord.Member | discord.User, allowed_role_ids: list) -> bool:
    if member.id == config.OWNER_ID:
        return True
    if not isinstance(member, discord.Member):
        return False
    allowed = {str(x) for x in allowed_role_ids}
    return any(str(r.id) in allowed for r in member.roles)


class AutoFeatures(commands.Cog):
    """Lightweight zero-AI server automation: Anti-Spam, Word Filter, Username Guard, Welcome, Audit Logs."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._msg_times: dict[int, deque[float]] = defaultdict(lambda: deque(maxlen=15))
        self._webhook_cache: dict[int, discord.Webhook] = {}
        self._name_warned: set[int] = set()

    async def _get_channel_webhook(self, channel: discord.TextChannel) -> discord.Webhook | None:
        wh = self._webhook_cache.get(channel.id)
        if wh:
            return wh
        try:
            hooks = await channel.webhooks()
            for h in hooks:
                if h.name == "NMC-Filter":
                    self._webhook_cache[channel.id] = h
                    return h
            wh = await channel.create_webhook(name="NMC-Filter", reason="Word filter censor repost")
            self._webhook_cache[channel.id] = wh
            return wh
        except discord.HTTPException:
            return None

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

    async def _check_username(self, member: discord.Member) -> None:
        if member.bot:
            return
        cfg = load_dashboard_config().get("username_guard", {})
        if not cfg.get("enabled", False):
            return
        if _has_allowed_role(member, cfg.get("allowed_role_ids", [])):
            self._name_warned.discard(member.id)
            return

        blocked = [str(w).strip() for w in cfg.get("blocked_names", []) if str(w).strip()]
        if not blocked:
            return

        names_to_check = f"{member.display_name} {member.name}".lower()
        matched = next((w for w in blocked if w.lower() in names_to_check), None)
        if not matched:
            self._name_warned.discard(member.id)
            return

        timeout_mins = max(1, int(cfg.get("timeout_minutes", 10)))
        if member.id not in self._name_warned:
            self._name_warned.add(member.id)
            try:
                await member.send(
                    f"⚠️ **Username/Nickname Warning ({member.guild.name}):**\n"
                    f"Your name contains a restricted term (`{matched}`). Please remove it from your server nickname/username to avoid a **{timeout_mins}m timeout**."
                )
            except discord.Forbidden:
                pass
            print(f"[NAME-GUARD] Warned {member} ({member.id}) for '{matched}'", flush=True)
            await self._send_audit(
                member.guild,
                "⚠️ Restricted Name Warning",
                f"**User:** {member.mention} (`{member.id}`)\n**Matched:** `{matched}`",
                discord.Color.gold(),
            )
        else:
            try:
                await member.timeout(
                    timedelta(minutes=timeout_mins),
                    reason=f"Restricted username/nickname: {matched}",
                )
                try:
                    await member.send(
                        f"🔇 You were timed out for **{timeout_mins}m** in **{member.guild.name}** because your name still contains `{matched}`."
                    )
                except discord.Forbidden:
                    pass
                print(f"[NAME-GUARD] Timed out {member} ({member.id}) for '{matched}'", flush=True)
                await self._send_audit(
                    member.guild,
                    "🔇 Restricted Name Timeout",
                    f"**User:** {member.mention} (`{member.id}`)\n**Matched:** `{matched}`\n**Timeout:** {timeout_mins}m",
                    discord.Color.red(),
                )
            except discord.Forbidden:
                pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        if message.author.id == config.OWNER_ID:
            return

        cfg = load_dashboard_config()

        # 1. Webhook Word Filter (censors matched words with ### and reposts as user)
        wf = cfg.get("word_filter", {})
        if wf.get("enabled", False) and message.content.strip():
            if not _has_allowed_role(message.author, wf.get("allowed_role_ids", [])):
                words = [str(w).strip() for w in wf.get("words", []) if str(w).strip()]
                if words:
                    pattern = re.compile("|".join(re.escape(w) for w in words), re.IGNORECASE)
                    if pattern.search(message.content):
                        censored = pattern.sub(lambda m: "#" * len(m.group(0)), message.content)
                        try:
                            await message.delete()
                            if isinstance(message.channel, discord.TextChannel):
                                wh = await self._get_channel_webhook(message.channel)
                                if wh:
                                    await wh.send(
                                        content=censored[:1950],
                                        username=message.author.display_name,
                                        avatar_url=message.author.display_avatar.url,
                                        allowed_mentions=discord.AllowedMentions.none(),
                                    )
                            print(f"[WORD-FILTER] Censored message from {message.author} in #{message.channel.name}", flush=True)
                        except discord.HTTPException:
                            pass
                        return

        # 2. Anti-Spam / Flood Guard
        as_cfg = cfg.get("anti_spam", {})
        if not as_cfg.get("enabled", False):
            return

        max_msgs = max(3, int(as_cfg.get("max_messages", 5)))
        window = max(2, int(as_cfg.get("window_seconds", 5)))
        timeout_mins = max(1, int(as_cfg.get("timeout_minutes", 5)))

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
        await self._check_username(member)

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
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if after.bot:
            return
        if before.display_name != after.display_name or before.name != after.name:
            await self._check_username(after)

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
