import json
import re
import time
import discord
from discord.ext import commands
import config
from ai_engine import ask_ai
from dashboard_store import ACTION_TO_PERM, get_member_ai_policy
from mod_actions import (
    execute_action,
    find_default_forum_channel,
    get_bot_memory,
    get_dm_route_channel_id,
    get_recent_dm_logs,
    get_server_stats,
    get_thread_user_id,
    get_user_thread_id,
    log_bot_memory,
    log_dm_event,
    set_dm_route,
    set_user_thread,
)


class SmartAnswer(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cooldowns: dict[int, float] = {}

    async def _process_prompt(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild | None,
        source_msg: discord.Message,
        note: str,
        target_msg: discord.Message | None,
        target_user: discord.User | discord.Member | None,
        allowed_perms: set[str] | None = None,
    ) -> None:
        is_bot_reply = bool(target_user and self.bot.user and target_user.id == self.bot.user.id)

        try:
            await source_msg.add_reaction("⏳")
        except discord.HTTPException:
            pass

        user_history = []
        owner_history = []
        recent_chat = []
        recent_users = {}

        async for m in channel.history(limit=40):
            if m.id == source_msg.id or not m.content.strip():
                continue
            if not m.author.bot and str(m.author.id) not in recent_users and len(recent_users) < 8:
                recent_users[str(m.author.id)] = f"{m.author.id}:{m.author.display_name}"
            if len(recent_chat) < 8:
                recent_chat.append(f"{m.author.display_name}: {m.content.strip()[:120]}")
            if target_user and not is_bot_reply and m.author.id == target_user.id and len(user_history) < 5:
                user_history.append(m.content.strip()[:150])
            elif m.author.id == config.OWNER_ID and len(owner_history) < 5:
                owner_history.append(m.content.strip()[:150])

        user_history.reverse()
        owner_history.reverse()
        recent_chat.reverse()

        stats = get_server_stats(guild)
        rules = config.load_rules()

        system_prompt = (
            f"You are the official AI moderation & assistant agent of a Discord server owned by {config.OWNER_USERNAME}.\n"
            "Capabilities:\n"
            "- Answer questions clearly, continue conversations when the owner replies to your message, "
            "read live server stats, explain/reply to user messages, AND execute moderation actions when the owner asks in natural language "
            "(even with spelling mistakes or Roman Urdu).\n"
            "- You know Discord deeply (servers, channels, roles, permissions, embeds, mentions `<@id>`, timeouts, kicks, bans, AI/tech/gaming terms).\n"
            "- Always check the full context (including what message the target user was replying to) so you never misinterpret the topic.\n"
            "- Fix any spelling/grammar mistakes in moderation reasons so they look clean and professional.\n\n"
            "Discord Formatting Rules for the `reply` field (VERY IMPORTANT):\n"
            "- NEVER cram lists, stats, or multi-point explanations into one long single-line paragraph.\n"
            "- Use `\\n` for clean line breaks between sections and items.\n"
            "- Use `**bold**` for headings, names, and key highlights.\n"
            "- Use `• ` or `- ` bullet points (one item per line) whenever listing multiple items, models, rules, or steps.\n"
            "- Use `` `code` `` for commands, IDs, or technical terms, and `> ` for quoting a message.\n"
            "- Keep the tone sharp, witty, confident, and human-like with attitude — NEVER sound like a polite robot. You can banter or roast playfully when appropriate.\n"
            "- FORMATTING RULE: Keep replies tight and compact. Do NOT add excessive blank lines or empty spacing between every sentence.\n"
            "- LANGUAGE RULE (STRICT): Always reply in **English** by default! Never use Roman Urdu unless the requester explicitly asks for Roman Urdu / Urdu.\n"
            "- ADDRESSING RULE (STRICT): Check `IS_OWNER` in the prompt. NEVER call non-owner users 'Boss' or 'Owner' — address non-owners normally by their name. Only address the actual server owner (`IS_OWNER: true`) as Boss/Owner if appropriate.\n"
            "- DEFAULT CHANNEL RULE: If the requester asks for an action (e.g. purge, slowmode, warn, send_message) without specifying a channel, leave `target_channel_id: null` and `channel_name: null` so it executes in the current channel automatically.\n"
            "- Stay under 1800 characters.\n\n"
            "Return ONLY a valid JSON object with NO extra text outside the JSON:\n"
            "{\n"
            '  "actions": [\n'
            "    {\n"
            '      "action": "none | send_message | dm_user | set_dm_log_channel | pin_message | unpin_message | list_webhooks | create_webhook | get_or_create_webhook | delete_webhook | delete_all_webhooks | create_channel | delete_channel | edit_channel | slowmode | lock_channel | unlock_channel | create_invite | create_role | delete_role | add_role | remove_role | set_nickname | audit_logs | list_bans | warn | timeout | untimeout | kick | ban | unban | purge",\n'
            '      "target_user_id": "string user ID, @mention, or exact/approx username/display_name if ID not in list",\n'
            '      "target_user_ids": ["list of user IDs or usernames (for dm_user to multiple users / set_dm_log_channel)"] ,\n'
            '      "target_channel_id": "string channel ID (from <#id> or LIVE SERVER STATS channels) or null",\n'
            '      "channel_name": "source/target channel name if no ID or for create_channel, else null",\n'
            '      "dest_channel_id": "destination channel ID (e.g. webhook post / DM log channel) or null",\n'
            '      "dest_channel_name": "destination channel name (e.g. script-logs) or null",\n'
            '      "channel_type": "text | forum | voice | category (for create_channel; use forum for DM ticketing/form channels)",\n'
            '      "private": true,\n'
            '      "allowed_user_ids": ["extra user IDs allowed to view a private channel (owner & bot are always allowed)"],\n'
            '      "allowed_role_ids": ["role IDs or names allowed to view a private channel"],\n'
            '      "set_as_dm_log": true,\n'
            '      "new_name": "new channel name (for edit_channel) or null",\n'
            '      "topic": "channel topic (for create_channel / edit_channel) or null",\n'
            '      "webhook_name": "webhook name (for create_webhook / get_or_create_webhook / delete_webhook) or null",\n'
            '      "webhook_id": "webhook ID (for delete_webhook) or null",\n'
            '      "message_content": "exact message text to send (for send_message / dm_user) or null",\n'
            '      "role_id": "string role ID or null",\n'
            '      "role_name": "role name (for create_role / delete_role / add_role / remove_role) or null",\n'
            '      "nickname": "new nickname (for set_nickname) or null",\n'
            '      "duration": "10m | 1h | 1d | 30s or null (only for timeout)",\n'
            '      "amount": 10,\n'
            '      "reason": "clean fixed reason or null"\n'
            "    }\n"
            "  ],\n"
            '  "reply": "well-formatted Discord markdown reply using \\n, **bold**, and bullet points"\n'
            "}\n"
            "Action Rules (CRITICAL):\n"
            "- For webhook check/create+post requests (e.g. 'check webhooks in X, if 0 create and send URL to Y'): use `get_or_create_webhook` with `channel_name`/`target_channel_id` for X and `dest_channel_name`/`dest_channel_id` for Y! It handles checking, creating if 0, and posting the URL to Y automatically.\n"
            "- For removing all webhooks across the whole server, use ONE `delete_all_webhooks` action (do NOT list every channel separately).\n"
            "- For automated DM campaigns / forum ticketing (e.g. 'DM Rehan & Shayan and create a private forum/form channel so each user gets their own post and I can reply directly without AI'):\n"
            "  Step 1: `create_channel` with `channel_type: 'forum'`, `private: true`, `set_as_dm_log: true`, `channel_name` (e.g. `dm-tickets`), and `allowed_user_ids` (if owner mentions specific users who can view it).\n"
            "  Step 2: `dm_user` with `target_user_ids` (resolve IDs from `LIVE SERVER STATS -> members` or mentions) and `message_content`. Each user who replies gets their own forum post/thread, and owner messages in that thread go straight back to the user's DM with zero AI usage!\n"
            "- You can put multiple actions inside `actions` array to run tasks in sequence.\n"
            "- NEVER claim in `reply` that you executed an action, checked webhooks, sent a message, or changed anything if `actions` is empty or `action` is `'none'`! When executing actions, keep `reply` short or empty because the bot posts the real execution results.\n"
            "- For normal questions, explanations, follow-ups on your own message, or server stats queries, set `actions: []`.\n"
            "- If replying to another user's question (no action requested), address that user directly."
        )

        parent_context = ""
        if target_msg and target_msg.reference and target_msg.reference.message_id:
            try:
                parent_msg = await channel.fetch_message(target_msg.reference.message_id)
                parent_context = f"\nPARENT MESSAGE TARGET WAS REPLYING TO ({parent_msg.author.display_name}): {parent_msg.content[:300]}"
            except discord.HTTPException:
                pass

        if is_bot_reply and target_msg:
            target_block = (
                f"BOT'S PREVIOUS MESSAGE THAT OWNER REPLIED TO:\n{target_msg.content}\n"
                "(Owner is continuing this conversation or giving a follow-up instruction on your message.)"
            )
            effective_target = None
        elif target_user:
            target_block = (
                f"TARGET USER: {target_user.display_name} (ID: {target_user.id})\n"
                f"TARGET MESSAGE: {target_msg.content if target_msg else 'None'}"
                f"{parent_context}\n"
                f"TARGET USER RECENT MESSAGES:\n" + ("\n".join(f"- {x}" for x in user_history) or "None")
            )
            effective_target = target_user
        else:
            target_block = "TARGET USER: None (Direct owner prompt)"
            effective_target = None

        is_req_owner = source_msg.author.id == config.OWNER_ID
        user_prompt = (
            f"REQUESTER: {source_msg.author.display_name} (ID: {source_msg.author.id}, IS_OWNER: {is_req_owner})\n"
            f"CURRENT CHANNEL: #{getattr(channel, 'name', 'dm')} (ID: {getattr(channel, 'id', 'none')})\n\n"
            f"LIVE SERVER STATS:\n{json.dumps(stats, ensure_ascii=False)}\n\n"
            f"RECENT 5 OWNER INTERACTIONS (MEMORY):\n{json.dumps(get_bot_memory(5), ensure_ascii=False)}\n\n"
            f"RECENT DM LOGS:\n{json.dumps(get_recent_dm_logs(8), ensure_ascii=False)}\n\n"
            f"SERVER RULES:\n{rules}\n\n"
            f"RECENT CHANNEL USERS:\n{json.dumps(list(recent_users.values()), ensure_ascii=False)}\n\n"
            f"{target_block}\n\n"
            f"RECENT CHANNEL CHAT:\n" + ("\n".join(recent_chat) or "None") + "\n\n"
            f"OWNER ({config.OWNER_USERNAME}) RECENT MESSAGES:\n" + ("\n".join(f"- {x}" for x in owner_history) or "None") + "\n\n"
            f"OWNER PROMPT / INSTRUCTION:\n{note if note else 'Answer the target message clearly based on context.'}"
        )

        try:
            mode_label = "Bot-Reply" if is_bot_reply else (target_user.display_name if target_user else "Direct")
            print(f"[ANSWER] Mode: {mode_label} | Prompt: {note[:80]!r}", flush=True)

            raw = await ask_ai(system_prompt, user_prompt, prefer="groq")
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
            match = re.search(r"\{.*\}", cleaned, re.DOTALL)

            action_result = ""
            reply_text = raw
            if match:
                try:
                    data = json.loads(match.group(0))
                except json.JSONDecodeError as je:
                    print(f"[ANSWER] JSON parse error: {je}", flush=True)
                    await channel.send("AI ka response format toot gaya (bohot lamba JSON ban gaya tha). Thoda short/specific bol kar dubara try karein.")
                    try:
                        await source_msg.remove_reaction("⏳", self.bot.user)
                    except discord.HTTPException:
                        pass
                    return
                reply_text = str(data.get("reply") or "").strip()
                action_list = data.get("actions")
                if not isinstance(action_list, list):
                    action_list = [data] if data.get("action") else []

                results = []
                any_blocked = False
                for step in action_list:
                    if not isinstance(step, dict):
                        continue
                    act = str(step.get("action") or "none").strip().lower()
                    if act == "none":
                        continue
                    if allowed_perms is not None:
                        req_perm = ACTION_TO_PERM.get(act, "manage_channels")
                        if req_perm not in allowed_perms:
                            any_blocked = True
                            results.append(f"⛔ Permission denied: your role cannot execute `{act}` (`{req_perm}`).")
                            print(f"[PERM-BLOCK] {source_msg.author} tried `{act}` (missing `{req_perm}`)", flush=True)
                            continue
                    if not step.get("target_user_id") and effective_target:
                        step["target_user_id"] = str(effective_target.id)
                    print(f"[AI-ACTION] {json.dumps(step, ensure_ascii=False)}", flush=True)
                    res = await execute_action(
                        self.bot,
                        channel,
                        guild,
                        params=step,
                        target_msg=target_msg,
                    )
                    if res:
                        results.append(res)

                action_result = "\n".join(results)
                if any_blocked:
                    reply_text = ""

            final_parts = [p for p in (action_result, reply_text) if p]
            final_msg = "\n".join(final_parts)[:1950] or "Done."

            log_bot_memory(note or "reply", action_result, final_msg)

            if is_bot_reply:
                await source_msg.reply(final_msg, mention_author=False)
            elif target_msg and (not action_result or action_result.startswith("⚠️")):
                await target_msg.reply(final_msg, mention_author=True)
            else:
                await channel.send(final_msg)

            try:
                await source_msg.remove_reaction("⏳", self.bot.user)
                await source_msg.add_reaction("✅")
            except discord.HTTPException:
                pass
        except Exception as e:
            print(f"[ANSWER] Error: {e}", flush=True)
            try:
                await source_msg.remove_reaction("⏳", self.bot.user)
            except discord.HTTPException:
                pass
            await channel.send(f"Reply/Action mein error aaya: `{e}`")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return

        if isinstance(message.channel, discord.DMChannel):
            content = message.content.strip()
            attachment_urls = [a.url for a in message.attachments]
            if not content and not attachment_urls:
                return
            full_text = content + (("\n" + "\n".join(attachment_urls)) if attachment_urls else "")
            log_dm_event("received", message.author.id, message.author.display_name, full_text)
            print(f"[DM-INBOX] {message.author.display_name} ({message.author.id}): {full_text[:100]!r}", flush=True)

            route_cid = get_dm_route_channel_id(message.author.id)
            if not route_cid:
                auto_forum = find_default_forum_channel(list(self.bot.guilds))
                if auto_forum:
                    set_dm_route(auto_forum.id, set_default=True)
                    route_cid = auto_forum.id
                    print(f"[DM-ROUTE] Auto-linked Forum channel #{auto_forum.name} ({auto_forum.id})", flush=True)
                else:
                    print("[DM-ROUTE] No DM route or Forum channel found to forward DM.", flush=True)
            if route_cid:
                try:
                    embed = discord.Embed(
                        description=full_text[:4000],
                        color=discord.Color.blurple(),
                    )
                    embed.set_author(
                        name=message.author.display_name,
                        icon_url=message.author.display_avatar.url,
                    )

                    existing_tid = get_user_thread_id(message.author.id)
                    sent_to_thread = False
                    if existing_tid:
                        try:
                            thread = self.bot.get_channel(existing_tid) or await self.bot.fetch_channel(existing_tid)
                            if isinstance(thread, discord.Thread):
                                if thread.archived:
                                    await thread.edit(archived=False)
                                await thread.send(embed=embed)
                                sent_to_thread = True
                                print(f"[DM-ROUTE] Forwarded DM from {message.author.display_name} -> existing thread #{thread.name}", flush=True)
                        except discord.HTTPException:
                            pass

                    if not sent_to_thread:
                        dest_ch = None
                        try:
                            dest_ch = self.bot.get_channel(route_cid) or await self.bot.fetch_channel(route_cid)
                        except discord.HTTPException:
                            dest_ch = None

                        if dest_ch is None:
                            auto_forum = find_default_forum_channel(list(self.bot.guilds))
                            if auto_forum:
                                set_dm_route(auto_forum.id, user_ids=[message.author.id], set_default=True)
                                dest_ch = auto_forum
                                print(f"[DM-ROUTE] Recovered stale route -> #{auto_forum.name} ({auto_forum.id})", flush=True)

                        thread_title = f"{message.author.display_name} (@{message.author.name})"[:100]
                        if isinstance(dest_ch, discord.ForumChannel):
                            created = await dest_ch.create_thread(
                                name=thread_title,
                                content=f"📩 **New DM from {message.author.mention}**",
                                embed=embed,
                            )
                            set_user_thread(message.author.id, created.thread.id)
                            print(f"[DM-ROUTE] Created Forum post '{thread_title}' for {message.author.display_name}", flush=True)
                        elif isinstance(dest_ch, discord.TextChannel):
                            posted = await dest_ch.send(embed=embed)
                            thread = await posted.create_thread(name=thread_title)
                            set_user_thread(message.author.id, thread.id)
                            print(f"[DM-ROUTE] Created Thread '{thread_title}' in #{dest_ch.name}", flush=True)
                        elif dest_ch and hasattr(dest_ch, "send"):
                            await dest_ch.send(embed=embed)
                except Exception as e:
                    print(f"[DM-ROUTE] Forward failed: {e}", flush=True)
            return

        if message.author.id == config.OWNER_ID and isinstance(message.channel, discord.Thread) and not message.content.strip().startswith("!"):
            target_uid = get_thread_user_id(message.channel.id)
            if target_uid:
                relay_text = message.content.strip()
                att_urls = [a.url for a in message.attachments]
                full_relay = relay_text + (("\n" + "\n".join(att_urls)) if att_urls else "")
                if not full_relay:
                    return
                try:
                    target_user = await self.bot.fetch_user(target_uid)
                    await target_user.send(full_relay[:1950])
                    log_dm_event("sent", target_user.id, target_user.display_name, full_relay)
                    await message.add_reaction("✅")
                    print(f"[DM-RELAY] Owner -> {target_user.display_name} ({target_uid}) [NO AI]: {full_relay[:80]!r}", flush=True)
                except discord.Forbidden:
                    await message.channel.send("⚠️ User ke DMs band hain, message deliver nahi hua.")
                except discord.HTTPException as e:
                    await message.channel.send(f"⚠️ DM send fail: `{e}`")
                return
        if message.content.strip().startswith("!"):
            return
        if not message.reference or not message.reference.message_id:
            return
        if not self.bot.user:
            return

        allowed, cooldown_sec, allowed_perms = get_member_ai_policy(message.author, config.OWNER_ID)
        if not allowed:
            return

        try:
            ref_msg = await message.channel.fetch_message(message.reference.message_id)
        except discord.HTTPException:
            return

        if ref_msg.author.id != self.bot.user.id:
            return

        if cooldown_sec > 0 and message.author.id != config.OWNER_ID:
            now = time.time()
            last_used = self._cooldowns.get(message.author.id, 0.0)
            remaining = int(cooldown_sec - (now - last_used))
            if remaining > 0:
                await message.reply(
                    f"⏳ **Timeout active!** Please wait **{remaining}s** before chatting with AI again.",
                    mention_author=False,
                    delete_after=min(remaining + 2, 15),
                )
                return
            self._cooldowns[message.author.id] = now

        await self._process_prompt(
            channel=message.channel,
            guild=message.guild,
            source_msg=message,
            note=message.content.strip(),
            target_msg=ref_msg,
            target_user=ref_msg.author,
            allowed_perms=None if message.author.id == config.OWNER_ID else allowed_perms,
        )

    @commands.command(name="nmc")
    async def nmc_command(self, ctx: commands.Context, *, note: str = ""):
        member = ctx.author
        if ctx.guild and not isinstance(member, discord.Member):
            member = ctx.guild.get_member(ctx.author.id) or member
        allowed, cooldown_sec, allowed_perms = get_member_ai_policy(member, config.OWNER_ID)
        if not allowed:
            print(f"[NMC] Denied {member} ({member.id}) — no enabled role in dashboard_config.json", flush=True)
            return

        if cooldown_sec > 0 and ctx.author.id != config.OWNER_ID:
            now = time.time()
            last_used = self._cooldowns.get(ctx.author.id, 0.0)
            remaining = int(cooldown_sec - (now - last_used))
            if remaining > 0:
                await ctx.reply(
                    f"⏳ **Timeout active!** Please wait **{remaining}s** before using `!nmc` again.",
                    mention_author=False,
                    delete_after=min(remaining + 2, 15),
                )
                return
            self._cooldowns[ctx.author.id] = now

        target_msg = None
        target_user = None

        if ctx.message.reference and ctx.message.reference.message_id:
            try:
                target_msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
                target_user = target_msg.author
            except discord.NotFound:
                await ctx.send("Replied message nahi mila.")
                return
        elif ctx.message.mentions:
            target_user = ctx.message.mentions[0]
            note = re.sub(r"<@!?\d+>", "", note).strip()
            async for m in ctx.channel.history(limit=80):
                if m.author.id == target_user.id and m.content.strip():
                    target_msg = m
                    break

        if not target_msg and not target_user and not note.strip():
            await ctx.send(
                "Use karein:\n"
                "• Kisi message par **Reply** karke `!nmc` (ya `!nmc esko warn/timeout/kick/ban karo`)\n"
                "• Bot ke message par seedha **Reply** karein\n"
                "• `!nmc @username [prompt]`\n"
                "• Direct prompt: `!nmc server mein kitne log online hain?`"
            )
            return

        await self._process_prompt(
            channel=ctx.channel,
            guild=ctx.guild,
            source_msg=ctx.message,
            note=note,
            target_msg=target_msg,
            target_user=target_user,
            allowed_perms=None if ctx.author.id == config.OWNER_ID else allowed_perms,
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(SmartAnswer(bot))
