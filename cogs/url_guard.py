import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import discord
from discord import app_commands
from discord.ext import commands
import config
from dashboard_store import load_dashboard_config, save_dashboard_config

URL_REGEX = re.compile(r"https?://\S+", re.IGNORECASE)
STRIKES_FILE = Path(__file__).parent.parent / "url_strikes.json"


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _load_strikes() -> dict:
    if not STRIKES_FILE.exists():
        return {}
    try:
        with open(STRIKES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_strikes(data: dict) -> None:
    today = _today_key()
    pruned = {k: v for k, v in data.items() if k == today}
    try:
        with open(STRIKES_FILE, "w", encoding="utf-8") as f:
            json.dump(pruned, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
    from firebase_sync import schedule_firebase_push
    schedule_firebase_push("url_strikes", pruned)


def _increment_strike(user_id: int) -> int:
    data = _load_strikes()
    today = _today_key()
    day_map = data.setdefault(today, {})
    uid = str(user_id)
    day_map[uid] = int(day_map.get(uid, 0)) + 1
    _save_strikes(data)
    return day_map[uid]


def _is_url_allowed(member: discord.Member | discord.User) -> bool:
    cfg = load_dashboard_config().get("url_guard", {})
    if not cfg.get("enabled", True):
        return True
    if member.id == config.OWNER_ID and not cfg.get("apply_to_owner", False):
        return True
    if str(member.id) in set(str(x) for x in cfg.get("allowed_user_ids", [])):
        return True
    if isinstance(member, discord.Member):
        allowed_roles = set(str(x) for x in cfg.get("allowed_role_ids", []))
        if any(str(r.id) in allowed_roles for r in member.roles):
            return True
    return False


class UrlGuard(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._startup_scanned = False

    @commands.Cog.listener()
    async def on_ready(self):
        if self._startup_scanned:
            return
        self._startup_scanned = True
        asyncio.create_task(self._startup_scan_task())

    async def _startup_scan_task(self):
        await asyncio.sleep(5)
        cfg = load_dashboard_config().get("url_guard", {})
        if not cfg.get("enabled", True):
            return

        start_of_today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        removed = 0
        print("[URL-GUARD] Starting lightweight today-chat scan for missed URLs...", flush=True)

        for guild in self.bot.guilds:
            for ch in guild.text_channels:
                perms = ch.permissions_for(guild.me) if guild.me else None
                if not perms or not (perms.read_message_history and perms.manage_messages):
                    continue
                try:
                    async for msg in ch.history(limit=150, after=start_of_today, oldest_first=False):
                        if msg.author.bot:
                            continue
                        if not URL_REGEX.search(msg.content or ""):
                            continue
                        if _is_url_allowed(msg.author):
                            continue
                        try:
                            await msg.delete()
                            removed += 1
                            print(f"[URL-GUARD] Startup deleted URL from {msg.author} in #{ch.name}", flush=True)
                        except discord.HTTPException:
                            pass
                except discord.HTTPException:
                    continue

        print(f"[URL-GUARD] Startup scan finished. Removed {removed} disallowed URL message(s).", flush=True)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        if not URL_REGEX.search(message.content or ""):
            return
        if _is_url_allowed(message.author):
            return

        try:
            await message.delete()
        except discord.HTTPException:
            return

        strikes = _increment_strike(message.author.id)
        print(f"[URL-GUARD] Live URL blocked from {message.author} in #{message.channel.name} (strike {strikes}/4)", flush=True)

        try:
            if strikes == 1:
                await message.channel.send(
                    f"Hi {message.author.mention}, links aren't allowed in this channel. Please avoid posting URLs here.",
                    delete_after=20,
                )
            elif strikes == 2:
                await message.channel.send(
                    f"⚠️ {message.author.mention} — **Warning (2/4):** Posting links/URLs is not allowed here. Please stop."
                )
            elif strikes == 3:
                await message.channel.send(
                    f"🚨 {message.author.mention} — **Last Warning (3/4):** One more link today will result in an automatic 1-day timeout."
                )
            else:
                if isinstance(message.author, discord.Member) and message.author.id != config.OWNER_ID:
                    try:
                        await message.author.timeout(
                            timedelta(days=1),
                            reason="Auto-timeout: Posted disallowed URLs 4 times in one day",
                        )
                        await message.channel.send(
                            f"🔇 **{message.author.display_name}** has been timed out for **1 day** for repeatedly posting disallowed URLs (4/4)."
                        )
                    except discord.Forbidden:
                        await message.channel.send(
                            f"⚠️ {message.author.mention} reached 4/4 URL strikes, but I lack `Moderate Members` permission."
                        )
        except discord.HTTPException:
            pass

    def _allow_target(self, user: discord.Member | discord.User | None, role: discord.Role | None) -> str:
        cfg = load_dashboard_config()
        ug = cfg["url_guard"]
        changed = []
        if user:
            uid = str(user.id)
            if uid not in ug["allowed_user_ids"]:
                ug["allowed_user_ids"].append(uid)
            changed.append(user.mention)
        if role:
            rid = str(role.id)
            if rid not in ug["allowed_role_ids"]:
                ug["allowed_role_ids"].append(rid)
            changed.append(role.mention)
        save_dashboard_config(cfg)
        return f"✅ URL posting **allowed** for: {', '.join(changed)}"

    def _unallow_target(self, user: discord.Member | discord.User | None, role: discord.Role | None) -> str:
        cfg = load_dashboard_config()
        ug = cfg["url_guard"]
        changed = []
        if user:
            uid = str(user.id)
            ug["allowed_user_ids"] = [x for x in ug["allowed_user_ids"] if str(x) != uid]
            changed.append(user.mention)
        if role:
            rid = str(role.id)
            ug["allowed_role_ids"] = [x for x in ug["allowed_role_ids"] if str(x) != rid]
            changed.append(role.mention)
        save_dashboard_config(cfg)
        return f"🚫 URL posting **removed/disallowed** for: {', '.join(changed)}"

    @app_commands.command(name="url", description="Allow a user or role to post URLs (Owner only)")
    async def slash_url(
        self,
        interaction: discord.Interaction,
        user: discord.Member | None = None,
        role: discord.Role | None = None,
    ):
        if interaction.user.id != config.OWNER_ID:
            await interaction.response.send_message("Owner only command.", ephemeral=True)
            return
        if not user and not role:
            await interaction.response.send_message("Please select a `user` or `role`.", ephemeral=True)
            return
        await interaction.response.send_message(self._allow_target(user, role))

    @app_commands.command(name="unurl", description="Disallow a user or role from posting URLs (Owner only)")
    async def slash_unurl(
        self,
        interaction: discord.Interaction,
        user: discord.Member | None = None,
        role: discord.Role | None = None,
    ):
        if interaction.user.id != config.OWNER_ID:
            await interaction.response.send_message("Owner only command.", ephemeral=True)
            return
        if not user and not role:
            await interaction.response.send_message("Please select a `user` or `role`.", ephemeral=True)
            return
        await interaction.response.send_message(self._unallow_target(user, role))

    @commands.command(name="url")
    @commands.check(config.is_owner)
    async def prefix_url(self, ctx: commands.Context):
        user = ctx.message.mentions[0] if ctx.message.mentions else None
        role = ctx.message.role_mentions[0] if ctx.message.role_mentions else None
        if not user and not role:
            await ctx.send("Usage: `!url @user` ya `!url @role` (ya slash command `/url`)")
            return
        await ctx.send(self._allow_target(user, role))

    @commands.command(name="unurl")
    @commands.check(config.is_owner)
    async def prefix_unurl(self, ctx: commands.Context):
        user = ctx.message.mentions[0] if ctx.message.mentions else None
        role = ctx.message.role_mentions[0] if ctx.message.role_mentions else None
        if not user and not role:
            await ctx.send("Usage: `!unurl @user` ya `!unurl @role` (ya slash command `/unurl`)")
            return
        await ctx.send(self._unallow_target(user, role))


async def setup(bot: commands.Bot):
    await bot.add_cog(UrlGuard(bot))
