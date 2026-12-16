import json
from pathlib import Path
import discord
from discord.ext import commands
import config

MIRROR_FILE = Path(__file__).parent.parent / "channel_mirrors.json"


def _load_mirrors() -> dict:
    if not MIRROR_FILE.exists():
        return {"forum_id": None, "ch_to_thread": {}, "thread_to_ch": {}, "msg_map": {}}
    try:
        with open(MIRROR_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("forum_id", None)
            data.setdefault("ch_to_thread", {})
            data.setdefault("thread_to_ch", {})
            data.setdefault("msg_map", {})
            return data
    except Exception:
        pass
    return {"forum_id": None, "ch_to_thread": {}, "thread_to_ch": {}, "msg_map": {}}


def _save_mirrors(data: dict) -> None:
    if len(data.get("msg_map", {})) > 500:
        keys = list(data["msg_map"].keys())[-500:]
        data["msg_map"] = {k: data["msg_map"][k] for k in keys}
    try:
        with open(MIRROR_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


class ChannelMirror(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="mirror", aliases=["chenal"])
    @commands.check(config.is_owner)
    async def setup_mirror_forum(self, ctx: commands.Context):
        """Create a private Forum channel with one post per text channel for 2-way live sync."""
        if not ctx.guild:
            return

        status = await ctx.send("⏳ Private Mirror Forum aur har channel ke liye posts bana raha hoon...")
        overwrites = {
            ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        }
        if ctx.guild.me:
            overwrites[ctx.guild.me] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True, embed_links=True, manage_threads=True
            )
        owner_member = ctx.guild.get_member(config.OWNER_ID)
        if owner_member:
            overwrites[owner_member] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

        try:
            forum = await ctx.guild.create_forum(
                name="channel-mirror",
                overwrites=overwrites,
                reason="Owner private channel mirror",
            )
        except discord.Forbidden:
            await status.edit(content="❌ Bot ke paas `Manage Channels` / `Manage Roles` permission nahi hai.")
            return
        except discord.HTTPException as e:
            await status.edit(content=f"❌ Forum create nahi ho saka (Community enabled honi chahiye): `{e}`")
            return

        data = {"forum_id": str(forum.id), "ch_to_thread": {}, "thread_to_ch": {}, "msg_map": {}}
        created_count = 0

        for ch in ctx.guild.text_channels:
            try:
                created = await forum.create_thread(
                    name=ch.name[:100],
                    content=f"📡 Live mirror for {ch.mention} (`{ch.id}`). Yahan likhne par seedha {ch.mention} mein jayega.",
                )
                data["ch_to_thread"][str(ch.id)] = str(created.thread.id)
                data["thread_to_ch"][str(created.thread.id)] = str(ch.id)
                created_count += 1
            except discord.HTTPException as e:
                print(f"[MIRROR] Failed thread for #{ch.name}: {e}", flush=True)

        _save_mirrors(data)
        print(f"[MIRROR] Created private forum #{forum.name} with {created_count} channel posts.", flush=True)
        await status.edit(
            content=f"✅ Private Forum {forum.mention} ban gaya hai (**{created_count}** channels synced, sirf aapko visible)."
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        data = _load_mirrors()

        # 1. Owner typing inside a Mirror Forum post -> send/reply to real channel
        if isinstance(message.channel, discord.Thread):
            real_cid = data.get("thread_to_ch", {}).get(str(message.channel.id))
            if real_cid and message.author.id == config.OWNER_ID and not message.content.strip().startswith("!"):
                real_ch = self.bot.get_channel(int(real_cid))
                if not real_ch:
                    return
                text = message.content.strip()
                atts = [a.url for a in message.attachments]
                full_text = text + (("\n" + "\n".join(atts)) if atts else "")
                if not full_text:
                    return
                try:
                    reply_target = None
                    if message.reference and message.reference.message_id:
                        orig_mid = data.get("msg_map", {}).get(str(message.reference.message_id))
                        if orig_mid:
                            try:
                                reply_target = await real_ch.fetch_message(int(orig_mid))
                            except discord.HTTPException:
                                pass
                    if reply_target:
                        await reply_target.reply(full_text[:1950], mention_author=True)
                    else:
                        await real_ch.send(full_text[:1950])
                    await message.add_reaction("✅")
                    print(f"[MIRROR] Owner -> #{real_ch.name}: {full_text[:80]!r}", flush=True)
                except discord.HTTPException as e:
                    await message.channel.send(f"⚠️ Real channel mein send fail: `{e}`")
                return

        # 2. Any user typing in a mirrored real channel -> forward to its Forum post
        thread_id = data.get("ch_to_thread", {}).get(str(message.channel.id))
        if not thread_id:
            return
        try:
            thread = self.bot.get_channel(int(thread_id)) or await self.bot.fetch_channel(int(thread_id))
            if not isinstance(thread, discord.Thread):
                return
            if thread.archived:
                await thread.edit(archived=False)

            text = message.content.strip()
            atts = [a.url for a in message.attachments]
            full_text = text + (("\n" + "\n".join(atts)) if atts else "")
            if not full_text:
                return

            embed = discord.Embed(description=full_text[:4000], color=discord.Color.dark_teal())
            embed.set_author(name=message.author.display_name, icon_url=message.author.display_avatar.url)
            forwarded = await thread.send(embed=embed)
            data["msg_map"][str(forwarded.id)] = str(message.id)
            _save_mirrors(data)
        except Exception as e:
            print(f"[MIRROR] Forward error from #{message.channel.name}: {e}", flush=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(ChannelMirror(bot))
