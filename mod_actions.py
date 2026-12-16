from datetime import datetime, timedelta
import difflib
import json
from pathlib import Path
import re
import discord
import config

DM_LOG_FILE = Path(__file__).parent / "dm_logs.json"
DM_ROUTES_FILE = Path(__file__).parent / "dm_routes.json"
MEMORY_FILE = Path(__file__).parent / "bot_memory.json"


def log_bot_memory(prompt: str, actions_summary: str, reply: str) -> None:
    """Persist last 5 owner interactions so the bot remembers what it recently did."""
    items = get_bot_memory(limit=5)
    items.append({
        "time": datetime.now().strftime("%H:%M:%S"),
        "owner_prompt": prompt[:200],
        "actions": actions_summary[:250] if actions_summary else "none",
        "bot_reply": reply[:250],
    })
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(items[-5:], f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def get_bot_memory(limit: int = 5) -> list[dict]:
    if not MEMORY_FILE.exists():
        return []
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data[-limit:] if isinstance(data, list) else []
    except Exception:
        return []


def load_dm_routes() -> dict:
    if not DM_ROUTES_FILE.exists():
        return {"default_log_channel_id": None, "user_routes": {}, "user_threads": {}, "thread_users": {}}
    try:
        with open(DM_ROUTES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("default_log_channel_id", None)
            data.setdefault("user_routes", {})
            data.setdefault("user_threads", {})
            data.setdefault("thread_users", {})
            return data
    except Exception:
        pass
    return {"default_log_channel_id": None, "user_routes": {}, "user_threads": {}, "thread_users": {}}


def save_dm_routes(data: dict) -> None:
    try:
        with open(DM_ROUTES_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
    from firebase_sync import schedule_firebase_push
    schedule_firebase_push("dm_routes", data)


def set_dm_route(channel_id: int | str, user_ids: list[int | str] | None = None, set_default: bool = True) -> None:
    routes = load_dm_routes()
    cid = str(channel_id)
    if set_default:
        routes["default_log_channel_id"] = cid
    if user_ids:
        for u in user_ids:
            routes["user_routes"][str(u)] = cid
    save_dm_routes(routes)


def get_dm_route_channel_id(user_id: int | str) -> int | None:
    routes = load_dm_routes()
    cid = routes.get("user_routes", {}).get(str(user_id)) or routes.get("default_log_channel_id")
    return int(cid) if cid and str(cid).isdigit() else None


def set_user_thread(user_id: int | str, thread_id: int | str) -> None:
    routes = load_dm_routes()
    uid, tid = str(user_id), str(thread_id)
    routes["user_threads"][uid] = tid
    routes["thread_users"][tid] = uid
    save_dm_routes(routes)


def get_user_thread_id(user_id: int | str) -> int | None:
    routes = load_dm_routes()
    tid = routes.get("user_threads", {}).get(str(user_id))
    return int(tid) if tid and str(tid).isdigit() else None


def get_thread_user_id(thread_id: int | str) -> int | None:
    routes = load_dm_routes()
    uid = routes.get("thread_users", {}).get(str(thread_id))
    return int(uid) if uid and str(uid).isdigit() else None


def log_dm_event(direction: str, user_id: int | str, username: str, content: str) -> None:
    """Persist sent/received DM messages so the owner can query DM replies later."""
    logs = get_recent_dm_logs(limit=100)
    logs.append({
        "direction": direction,
        "user_id": str(user_id),
        "username": username,
        "content": content[:500],
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    try:
        with open(DM_LOG_FILE, "w", encoding="utf-8") as f:
            json.dump(logs[-100:], f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def get_recent_dm_logs(limit: int = 30) -> list[dict]:
    if not DM_LOG_FILE.exists():
        return []
    try:
        with open(DM_LOG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data[-limit:] if isinstance(data, list) else []
    except Exception:
        return []


def parse_duration(text: str | None) -> timedelta | None:
    """Parse duration like 30s, 10m, 2h, 1d, or plain integer (minutes)."""
    if not text:
        return None
    match = re.fullmatch(r"(\d+)\s*([smhd]?)", str(text).strip().lower())
    if not match:
        return None
    value = int(match.group(1))
    unit = match.group(2) or "m"
    if value <= 0:
        return None
    if unit == "s":
        delta = timedelta(seconds=value)
    elif unit == "m":
        delta = timedelta(minutes=value)
    elif unit == "h":
        delta = timedelta(hours=value)
    else:
        delta = timedelta(days=value)
    return min(delta, timedelta(days=28))


def get_server_stats(guild: discord.Guild | None) -> dict:
    """Collect live member, status, channel, role, and bot-permission info for the guild."""
    if not guild:
        return {"error": "DM context — no server stats."}

    members = guild.members
    total = guild.member_count or len(members)
    humans = sum(1 for m in members if not m.bot)
    bots = sum(1 for m in members if m.bot)
    online = sum(1 for m in members if m.status == discord.Status.online)
    idle = sum(1 for m in members if m.status == discord.Status.idle)
    dnd = sum(1 for m in members if m.status == discord.Status.dnd)
    offline = sum(1 for m in members if m.status == discord.Status.offline)

    channels = [
        f"{c.id}:{c.name}({c.type.name})"
        for c in guild.channels
    ][:50]

    roles = [
        f"{r.id}:{r.name}"
        for r in guild.roles
        if not r.is_default()
    ][:20]

    human_members = [
        f"{m.id}:{m.display_name}(@{m.name})"
        for m in members
        if not m.bot
    ][:25]

    routes = load_dm_routes()

    me_perms = guild.me.guild_permissions if guild.me else None
    bot_perms = {
        "administrator": bool(me_perms and me_perms.administrator),
        "manage_webhooks": bool(me_perms and me_perms.manage_webhooks),
        "manage_channels": bool(me_perms and me_perms.manage_channels),
        "manage_roles": bool(me_perms and me_perms.manage_roles),
        "manage_messages": bool(me_perms and me_perms.manage_messages),
        "moderate_members": bool(me_perms and me_perms.moderate_members),
        "kick_members": bool(me_perms and me_perms.kick_members),
        "ban_members": bool(me_perms and me_perms.ban_members),
        "view_audit_log": bool(me_perms and me_perms.view_audit_log),
    }

    return {
        "server_name": guild.name,
        "total_members": total,
        "humans": humans,
        "bots": bots,
        "online": online,
        "idle": idle,
        "dnd": dnd,
        "active_total": online + idle + dnd,
        "offline": offline,
        "active_dm_log_channel_id": routes.get("default_log_channel_id"),
        "bot_permissions": bot_perms,
        "channels": channels,
        "roles": roles,
        "members": human_members,
    }


def _resolve_channel(
    guild: discord.Guild | None,
    fallback_channel: discord.abc.Messageable | None,
    target_channel_id: str | int | None,
    channel_name: str | None = None,
) -> discord.abc.Messageable | None:
    if guild and target_channel_id:
        cleaned = re.sub(r"[<#>]", "", str(target_channel_id)).strip()
        if cleaned.isdigit():
            cid = int(cleaned)
            ch = guild.get_channel(cid) or guild.get_thread(cid)
            if ch:
                return ch
    if guild and channel_name:
        all_targets = list(guild.channels) + list(guild.threads)
        needle = channel_name.lstrip("#").strip().lower()
        norm_needle = re.sub(r"[^a-z0-9]+", "", needle)
        needle_nums = [n.lstrip("0") or "0" for n in re.findall(r"\d+", needle)]
        needle_words = [w for w in re.findall(r"[a-z]+", needle) if len(w) >= 2]

        # 1. Exact or substring match
        for ch in all_targets:
            if ch.name.lower() == needle:
                return ch
        for ch in all_targets:
            if needle in ch.name.lower():
                return ch
        # 2. Normalized alphanumeric match (ignores emojis, hyphens, spaces)
        if norm_needle:
            for ch in all_targets:
                norm_ch = re.sub(r"[^a-z0-9]+", "", ch.name.lower())
                if norm_needle in norm_ch:
                    return ch
        # 3. Smart ticket/number + keyword match (e.g. "ticket 42" -> "🎫-ticket-0042")
        if needle_nums:
            for ch in all_targets:
                ch_low = ch.name.lower()
                ch_nums = [n.lstrip("0") or "0" for n in re.findall(r"\d+", ch_low)]
                if any(num in ch_nums for num in needle_nums):
                    if not needle_words or any(w in ch_low for w in needle_words):
                        return ch
    return fallback_channel


def find_default_forum_channel(guilds: list[discord.Guild]) -> discord.ForumChannel | None:
    """Auto-discover a ForumChannel (preferring DM/ticket/forum names) if no route is saved yet."""
    preferred = ("dm", "ticket", "response", "forum", "inbox", "modmail")
    fallback = None
    for g in guilds:
        for ch in g.channels:
            if isinstance(ch, discord.ForumChannel):
                if any(k in ch.name.lower() for k in preferred):
                    return ch
                if fallback is None:
                    fallback = ch
    return fallback


def _resolve_role(guild: discord.Guild, role_id: str | int | None, role_name: str | None) -> discord.Role | None:
    if role_id:
        cleaned = re.sub(r"[<@&>]", "", str(role_id)).strip()
        if cleaned.isdigit():
            r = guild.get_role(int(cleaned))
            if r:
                return r
    if role_name:
        needle = role_name.lstrip("@").strip().lower()
        for r in guild.roles:
            if not r.is_default() and r.name.lower() == needle:
                return r
        for r in guild.roles:
            if not r.is_default() and needle in r.name.lower():
                return r
    return None


def _parse_uid(val: str | int | None) -> int | None:
    if val is None:
        return None
    cleaned = re.sub(r"[<@!>]", "", str(val)).strip()
    return int(cleaned) if cleaned.isdigit() else None


def _resolve_member(guild: discord.Guild | None, query: str | int | None) -> discord.Member | None:
    """Resolve a member by ID, mention, exact/partial username/display_name, or fuzzy spelling match."""
    if not guild or query is None:
        return None
    uid = _parse_uid(query)
    if uid:
        return guild.get_member(uid)

    needle = str(query).lstrip("@").strip().lower()
    if not needle:
        return None
    norm_needle = re.sub(r"[^a-z0-9]+", "", needle)

    for m in guild.members:
        if needle in (m.name.lower(), m.display_name.lower(), (m.global_name or "").lower()):
            return m
    for m in guild.members:
        if needle in m.name.lower() or needle in m.display_name.lower() or needle in (m.global_name or "").lower():
            return m
    if norm_needle:
        for m in guild.members:
            for cand in (m.name, m.display_name, m.global_name or ""):
                if norm_needle in re.sub(r"[^a-z0-9]+", "", cand.lower()):
                    return m
    # Fuzzy match for spelling mistakes
    candidates: dict[str, discord.Member] = {}
    for m in guild.members:
        for cand in (m.name, m.display_name, m.global_name or ""):
            if cand:
                candidates[cand.lower()] = m
    matches = difflib.get_close_matches(needle, list(candidates.keys()), n=1, cutoff=0.55)
    return candidates[matches[0]] if matches else None


async def execute_action(
    bot: discord.Client,
    channel: discord.abc.Messageable,
    guild: discord.Guild | None,
    params: dict,
    target_msg: discord.Message | None = None,
) -> str:
    """Execute a single server/moderation action dict requested by the AI."""
    action = str(params.get("action") or "none").strip().lower()
    if action == "none":
        return ""

    clean_reason = str(params.get("reason") or "Owner action").strip()
    tcid = params.get("target_channel_id")
    cname = params.get("channel_name")
    dest_cid = params.get("dest_channel_id")
    dest_cname = params.get("dest_channel_name")
    mcontent = params.get("message_content")
    rid = params.get("role_id")
    rname = params.get("role_name")
    nick = params.get("nickname")
    duration = params.get("duration")
    amount = params.get("amount")
    topic = params.get("topic")
    webhook_name = params.get("webhook_name") or "NMC-Webhook"
    channel_type = str(params.get("channel_type") or "text").strip().lower()
    uid = _parse_uid(params.get("target_user_id"))

    # --- 1. Messaging & Pins ---
    if action == "send_message":
        dest = _resolve_channel(guild, channel, tcid, cname)
        text = str(mcontent or "").strip()
        if not dest or not hasattr(dest, "send"):
            return "Target channel nahi mila."
        if not text:
            return "Send karne ke liye message content khaali hai."
        try:
            await dest.send(text[:1950])
            print(f"[ACTION] SEND_MESSAGE -> #{getattr(dest, 'name', 'channel')}: {text[:80]!r}", flush=True)
            return f"✅ Message bhej diya gaya in {getattr(dest, 'mention', 'channel')}:\n> {text[:300]}"
        except discord.Forbidden:
            return f"Bot ke paas {getattr(dest, 'mention', 'channel')} mein message bhejne ki permission nahi hai."
        except discord.HTTPException as e:
            return f"Message send fail ho gaya: `{e}`"

    if action == "purge":
        dest = _resolve_channel(guild, channel, tcid, cname)
        if not hasattr(dest, "purge"):
            return "Is channel mein purge support nahi hai."
        count_req = max(1, min(int(amount or 10), 100))
        extra = 1 if dest == channel else 0
        try:
            deleted = await dest.purge(limit=count_req + extra)
            deleted_count = max(0, len(deleted) - extra)
            print(f"[MOD] PURGE {deleted_count} messages in #{getattr(dest, 'name', 'chat')}", flush=True)
            return f"🧹 {deleted_count} messages delete kar diye gaye in {getattr(dest, 'mention', 'channel')}."
        except discord.Forbidden:
            return "Bot ke paas `Manage Messages` permission nahi hai."
        except discord.HTTPException as e:
            return f"Purge fail ho gaya: `{e}`"

    if action in ("pin_message", "unpin_message"):
        if not target_msg:
            return "Pin/Unpin karne ke liye kisi message par reply karein."
        try:
            if action == "pin_message":
                await target_msg.pin(reason=clean_reason)
                print(f"[ACTION] PIN message {target_msg.id}", flush=True)
                return "📌 Message pin kar diya gaya."
            await target_msg.unpin(reason=clean_reason)
            print(f"[ACTION] UNPIN message {target_msg.id}", flush=True)
            return "📌 Message unpin kar diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Messages` permission nahi hai."
        except discord.HTTPException as e:
            return f"Pin/Unpin fail ho gaya: `{e}`"

    if action == "dm_user":
        raw_targets = params.get("target_user_ids")
        target_ids: list[int] = []
        if isinstance(raw_targets, list):
            for item in raw_targets:
                parsed = _parse_uid(item)
                if parsed:
                    target_ids.append(parsed)
                elif guild and isinstance(item, str):
                    needle = item.lstrip("@").strip().lower()
                    for m in guild.members:
                        if not m.bot and (m.name.lower() == needle or m.display_name.lower() == needle or needle in m.display_name.lower()):
                            target_ids.append(m.id)
                            break
        if uid and uid not in target_ids:
            target_ids.append(uid)

        if not target_ids:
            return "DM ke liye target user(s) nahi mile."
        text = str(mcontent or "").strip()
        if not text:
            return "DM ke liye message content khaali hai."

        route_ch = None
        if dest_cid or dest_cname:
            route_ch = _resolve_channel(guild, None, dest_cid, dest_cname)
        elif load_dm_routes().get("default_log_channel_id"):
            route_ch = _resolve_channel(guild, None, load_dm_routes().get("default_log_channel_id"))

        sent_names = []
        failed_notes = []
        for tid in target_ids:
            try:
                user = await bot.fetch_user(tid)
                await user.send(text[:1950])
                log_dm_event("sent", user.id, user.display_name, text)
                if route_ch and hasattr(route_ch, "id"):
                    set_dm_route(route_ch.id, user_ids=[user.id], set_default=False)
                sent_names.append(f"**{user.display_name}**")
                print(f"[ACTION] DM -> {user} ({tid}): {text[:80]!r}", flush=True)
            except discord.Forbidden:
                failed_notes.append(f"`{tid}` (DMs band hain)")
            except discord.HTTPException as e:
                failed_notes.append(f"`{tid}` ({e})")

        parts = []
        if sent_names:
            msg = f"✉️ DM bhej diya gaya: {', '.join(sent_names)}"
            if route_ch and hasattr(route_ch, "mention"):
                msg += f"\n📥 Inke DM replies automatically {route_ch.mention} mein aayenge."
            parts.append(msg)
        if failed_notes:
            parts.append(f"⚠️ DM fail: {', '.join(failed_notes)}")
        return "\n".join(parts)

    if action == "set_dm_log_channel":
        dest = _resolve_channel(guild, channel, tcid or dest_cid, cname or dest_cname)
        if not dest or not hasattr(dest, "id"):
            return "DM log channel nahi mila."
        raw_targets = params.get("target_user_ids") or []
        u_ids = [u for u in (_parse_uid(x) for x in raw_targets) if u]
        set_dm_route(dest.id, user_ids=u_ids or None, set_default=True)
        print(f"[ACTION] SET_DM_LOG_CHANNEL -> #{getattr(dest, 'name', dest.id)}", flush=True)
        return f"📥 Automated DM routing {getattr(dest, 'mention', 'channel')} par set kar di gayi hai."

    if not guild:
        return "Server actions sirf server ke andar kaam karte hain."

    # --- 2. Webhooks ---
    if action == "delete_all_webhooks":
        deleted_count = 0
        checked = 0
        details = []
        for ch in guild.channels:
            if not isinstance(ch, (discord.TextChannel, discord.ForumChannel)):
                continue
            checked += 1
            try:
                hooks = await ch.webhooks()
                removed_names = []
                for h in hooks:
                    await h.delete(reason=clean_reason)
                    deleted_count += 1
                    removed_names.append(h.name)
                    print(f"[ACTION] DELETE_WEBHOOK {h.name} in #{ch.name}", flush=True)
                if removed_names:
                    details.append(f"• {ch.mention}: {', '.join(removed_names)}")
            except discord.Forbidden:
                continue
            except discord.HTTPException:
                continue
        print(f"[ACTION] DELETE_ALL_WEBHOOKS checked={checked} deleted={deleted_count}", flush=True)
        summary = f"🗑️ **{checked}** channels check kiye gaye — total **{deleted_count}** webhook(s) delete kar diye gaye."
        if details:
            summary += "\n" + "\n".join(details[:20])
        return summary

    if action in ("list_webhooks", "create_webhook", "get_or_create_webhook", "delete_webhook"):
        src = _resolve_channel(guild, channel, tcid, cname)
        if not isinstance(src, (discord.TextChannel, discord.ForumChannel)):
            return "Webhooks sirf text/forum channel par kaam karte hain."
        try:
            hooks = await src.webhooks()
        except discord.Forbidden:
            return f"Bot ke paas {src.mention} mein `Manage Webhooks` permission nahi hai."
        except discord.HTTPException as e:
            return f"Webhooks fetch fail: `{e}`"

        if action == "list_webhooks":
            print(f"[ACTION] LIST_WEBHOOKS #{src.name} -> {len(hooks)}", flush=True)
            if not hooks:
                return f"🔍 {src.mention} mein **0** webhooks hain."
            lines = [f"🔗 {src.mention} mein **{len(hooks)}** webhook(s) hain:"]
            for h in hooks:
                lines.append(f"• **{h.name}** (`{h.id}`): {h.url}")
            return "\n".join(lines)

        if action == "delete_webhook":
            target_wh = None
            for h in hooks:
                if str(h.id) == str(params.get("webhook_id") or "") or h.name.lower() == webhook_name.lower():
                    target_wh = h
                    break
            if not target_wh and hooks:
                target_wh = hooks[0]
            if not target_wh:
                return f"{src.mention} mein delete karne ke liye koi webhook nahi mila."
            try:
                await target_wh.delete(reason=clean_reason)
                print(f"[ACTION] DELETE_WEBHOOK {target_wh.name} in #{src.name}", flush=True)
                return f"🗑️ Webhook **{target_wh.name}** {src.mention} se delete kar diya gaya."
            except discord.Forbidden:
                return "Bot ke paas `Manage Webhooks` permission nahi hai."

        # create_webhook or get_or_create_webhook
        created_new = False
        chosen = hooks[0] if (action == "get_or_create_webhook" and hooks) else None
        if chosen is None:
            try:
                chosen = await src.create_webhook(name=webhook_name[:80], reason=clean_reason)
                created_new = True
                print(f"[ACTION] CREATE_WEBHOOK {chosen.name} in #{src.name}", flush=True)
            except discord.Forbidden:
                return f"Bot ke paas {src.mention} mein `Manage Webhooks` permission nahi hai."
            except discord.HTTPException as e:
                return f"Webhook create fail: `{e}`"

        status_msg = (
            f"✅ {src.mention} mein **0** webhooks the, naya webhook **{chosen.name}** create kar diya gaya:\n`{chosen.url}`"
            if created_new and action == "get_or_create_webhook"
            else (
                f"✅ {src.mention} mein naya webhook **{chosen.name}** create kar diya gaya:\n`{chosen.url}`"
                if created_new
                else f"🔗 {src.mention} mein **{len(hooks)}** webhook mila (**{chosen.name}**):\n`{chosen.url}`"
            )
        )

        if dest_cid or dest_cname:
            dest = _resolve_channel(guild, None, dest_cid, dest_cname)
            if dest and hasattr(dest, "send"):
                try:
                    await dest.send(f"🔗 Webhook URL from {src.mention} (**{chosen.name}**):\n{chosen.url}")
                    print(f"[ACTION] POSTED WEBHOOK URL -> #{getattr(dest, 'name', 'dest')}", flush=True)
                    status_msg += f"\n📨 Webhook URL {getattr(dest, 'mention', 'target channel')} mein bhej diya gaya."
                except discord.Forbidden:
                    status_msg += f"\n⚠️ {getattr(dest, 'mention', 'target channel')} mein message bhejne ki permission nahi hai."
            else:
                status_msg += "\n⚠️ Destination channel nahi mila jahan URL bhejna tha."
        return status_msg

    # --- 3. Channel Management ---
    if action == "slowmode":
        dest = _resolve_channel(guild, channel, tcid, cname)
        if not isinstance(dest, discord.TextChannel):
            return "Slowmode sirf text channel par lag sakta hai."
        secs = max(0, min(int(amount or 0), 21600))
        try:
            await dest.edit(slowmode_delay=secs, reason=clean_reason)
            print(f"[ACTION] SLOWMODE #{dest.name} -> {secs}s", flush=True)
            return f"🐢 {dest.mention} ka slowmode **{secs}s** set kar diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Channels` permission nahi hai."
        except discord.HTTPException as e:
            return f"Slowmode fail ho gaya: `{e}`"

    if action in ("lock_channel", "unlock_channel"):
        dest = _resolve_channel(guild, channel, tcid, cname)
        if not isinstance(dest, discord.TextChannel):
            return "Lock/Unlock sirf text channel par kaam karta hai."
        lock = action == "lock_channel"
        try:
            overwrite = dest.overwrites_for(guild.default_role)
            overwrite.send_messages = False if lock else None
            await dest.set_permissions(guild.default_role, overwrite=overwrite, reason=clean_reason)
            print(f"[ACTION] {'LOCK' if lock else 'UNLOCK'} #{dest.name}", flush=True)
            return f"{'🔒' if lock else '🔓'} {dest.mention} ko **{'lock' if lock else 'unlock'}** kar diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Channels` / `Manage Roles` permission nahi hai."
        except discord.HTTPException as e:
            return f"Channel lock/unlock fail ho gaya: `{e}`"

    if action == "create_channel":
        name = (cname or "new-channel").strip().lower().replace(" ", "-")
        is_private = bool(params.get("private", False))
        allowed_users_raw = params.get("allowed_user_ids") or []
        allowed_roles_raw = params.get("allowed_role_ids") or []
        set_as_dm_log = bool(params.get("set_as_dm_log", channel_type == "forum"))

        overwrites: dict = {}
        allowed_labels = []
        if is_private or allowed_users_raw or allowed_roles_raw:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
            }
            if guild.me:
                overwrites[guild.me] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True, embed_links=True
                )
            owner_member = guild.get_member(config.OWNER_ID)
            if owner_member:
                overwrites[owner_member] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True
                )
                allowed_labels.append(owner_member.mention)

            for item in allowed_users_raw:
                auid = _parse_uid(item)
                m = guild.get_member(auid) if auid else None
                if m and m not in overwrites:
                    overwrites[m] = discord.PermissionOverwrite(
                        view_channel=True, send_messages=True, read_message_history=True
                    )
                    allowed_labels.append(m.mention)

            for item in allowed_roles_raw:
                role = _resolve_role(guild, item, str(item))
                if role and role not in overwrites:
                    overwrites[role] = discord.PermissionOverwrite(
                        view_channel=True, send_messages=True, read_message_history=True
                    )
                    allowed_labels.append(role.mention)

        fallback_note = ""
        try:
            extra_kwargs = {"overwrites": overwrites} if overwrites else {}
            if channel_type == "voice":
                ch = await guild.create_voice_channel(name=name, reason=clean_reason, **extra_kwargs)
            elif channel_type == "category":
                ch = await guild.create_category(name=cname or "New Category", reason=clean_reason, **extra_kwargs)
            elif channel_type == "forum":
                try:
                    ch = await guild.create_forum(name=name, topic=topic, reason=clean_reason, **extra_kwargs)
                except discord.HTTPException:
                    ch = await guild.create_text_channel(name=name, topic=topic, reason=clean_reason, **extra_kwargs)
                    fallback_note = "\nℹ️ *(Server mein Community enabled nahi thi, isliye Text Channel + Auto-Threads mode enable kiya gaya — 2-way reply bilkul Forum ki tarah kaam karega.)*"
            else:
                ch = await guild.create_text_channel(name=name, topic=topic, reason=clean_reason, **extra_kwargs)
            print(f"[ACTION] CREATE_CHANNEL ({channel_type}, private={is_private}) #{ch.name}", flush=True)

            reply = f"✅ Naya {'private ' if overwrites else ''}{channel_type} channel {ch.mention} bana diya gaya."
            if allowed_labels:
                reply += f"\n🔐 Visible sirf: {', '.join(allowed_labels)}"
            if set_as_dm_log:
                set_dm_route(ch.id, set_default=True)
                reply += "\n📥 Automated DM Posts active: har user ka alag post/thread banega, aur aap usmein seedha likh kar bina AI ke unhein DM reply bhej sakenge."
            if fallback_note:
                reply += fallback_note
            return reply
        except discord.Forbidden:
            return "Bot ke paas `Manage Channels` / `Manage Roles` permission nahi hai."
        except discord.HTTPException as e:
            return f"Channel create fail ho gaya: `{e}`"

    if action == "delete_channel":
        dest = _resolve_channel(guild, None, tcid, cname)
        if not dest or not hasattr(dest, "delete"):
            return "Delete karne ke liye target channel nahi mila."
        try:
            ch_name = getattr(dest, "name", "channel")
            await dest.delete(reason=clean_reason)
            print(f"[ACTION] DELETE_CHANNEL #{ch_name}", flush=True)
            return f"🗑️ Channel **#{ch_name}** delete kar diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Channels` permission nahi hai."
        except discord.HTTPException as e:
            return f"Channel delete fail: `{e}`"

    if action == "edit_channel":
        dest = _resolve_channel(guild, channel, tcid, cname)
        if not isinstance(dest, discord.TextChannel):
            return "Edit sirf text channel par supported hai."
        kwargs = {"reason": clean_reason}
        if params.get("new_name"):
            kwargs["name"] = str(params["new_name"]).strip().lower().replace(" ", "-")
        if topic is not None:
            kwargs["topic"] = str(topic)
        try:
            await dest.edit(**kwargs)
            print(f"[ACTION] EDIT_CHANNEL #{dest.name}", flush=True)
            return f"✏️ {dest.mention} update kar diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Channels` permission nahi hai."
        except discord.HTTPException as e:
            return f"Channel edit fail: `{e}`"

    if action == "create_invite":
        dest = _resolve_channel(guild, channel, tcid, cname)
        if not hasattr(dest, "create_invite"):
            return "Is channel ka invite nahi ban sakta."
        try:
            inv = await dest.create_invite(max_age=86400, max_uses=0, reason=clean_reason)
            print(f"[ACTION] CREATE_INVITE #{getattr(dest, 'name', 'channel')} -> {inv.url}", flush=True)
            return f"🔗 Invite link (24h): {inv.url}"
        except discord.Forbidden:
            return "Bot ke paas `Create Instant Invite` permission nahi hai."
        except discord.HTTPException as e:
            return f"Invite create fail: `{e}`"

    # --- 4. Roles & Audit Logs ---
    if action == "create_role":
        name = (rname or "New Role").strip()
        try:
            role = await guild.create_role(name=name, reason=clean_reason)
            print(f"[ACTION] CREATE_ROLE {role.name}", flush=True)
            return f"✅ Naya role **{role.name}** (`{role.id}`) bana diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Roles` permission nahi hai."
        except discord.HTTPException as e:
            return f"Role create fail: `{e}`"

    if action == "delete_role":
        role = _resolve_role(guild, rid, rname)
        if not role:
            return "Delete karne ke liye role nahi mila."
        try:
            name = role.name
            await role.delete(reason=clean_reason)
            print(f"[ACTION] DELETE_ROLE {name}", flush=True)
            return f"🗑️ Role **{name}** delete kar diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Roles` permission nahi hai ya role bot se upar hai."
        except discord.HTTPException as e:
            return f"Role delete fail: `{e}`"

    if action == "audit_logs":
        try:
            entries = []
            async for entry in guild.audit_logs(limit=max(1, min(int(amount or 8), 20))):
                entries.append(f"• **{entry.action.name}** by {entry.user} -> {entry.target}")
            print(f"[ACTION] AUDIT_LOGS -> {len(entries)} entries", flush=True)
            return "📜 **Recent Audit Logs:**\n" + ("\n".join(entries) or "Koi entry nahi mili.")
        except discord.Forbidden:
            return "Bot ke paas `View Audit Log` permission nahi hai."
        except discord.HTTPException as e:
            return f"Audit log fetch fail: `{e}`"

    if action == "list_bans":
        try:
            bans = []
            async for b in guild.bans(limit=25):
                bans.append(f"• **{b.user}** (`{b.user.id}`) — {b.reason or 'No reason'}")
            print(f"[ACTION] LIST_BANS -> {len(bans)}", flush=True)
            return "🔨 **Banned Users:**\n" + ("\n".join(bans) or "Koi user ban nahi hai.")
        except discord.Forbidden:
            return "Bot ke paas `Ban Members` permission nahi hai."
        except discord.HTTPException as e:
            return f"Ban list fetch fail: `{e}`"

    # --- 5. Member Actions ---
    target_query = params.get("target_user_id") or params.get("target_username")
    resolved_member = _resolve_member(guild, target_query)
    if resolved_member:
        uid = resolved_member.id

    if not uid:
        return f"Target user `{target_query}` server mein nahi mila."

    if action == "unban":
        try:
            user = await bot.fetch_user(uid)
            await guild.unban(user, reason=clean_reason)
            print(f"[MOD] UNBAN {user} ({uid}) | Reason: {clean_reason}", flush=True)
            return f"✅ **{user}** (`{uid}`) ko unban kar diya gaya. Reason: {clean_reason}"
        except discord.NotFound:
            return "User ban list mein nahi mila."
        except discord.Forbidden:
            return "Bot ke paas `Ban Members` permission nahi hai."
        except discord.HTTPException as e:
            return f"Unban fail ho gaya: `{e}`"

    target = resolved_member or guild.get_member(uid)
    if target is None:
        try:
            target = await guild.fetch_member(uid)
        except discord.NotFound:
            return "Target user server mein nahi mila."
        except discord.HTTPException as e:
            return f"Member fetch fail: `{e}`"

    if action in ("add_role", "remove_role"):
        role = _resolve_role(guild, rid, rname)
        if not role:
            return "Requested role server mein nahi mila."
        try:
            if action == "add_role":
                await target.add_roles(role, reason=clean_reason)
                print(f"[ACTION] ADD_ROLE {role.name} -> {target}", flush=True)
                return f"✅ {target.mention} ko **{role.name}** role de diya gaya."
            await target.remove_roles(role, reason=clean_reason)
            print(f"[ACTION] REMOVE_ROLE {role.name} <- {target}", flush=True)
            return f"✅ {target.mention} se **{role.name}** role hata diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Manage Roles` permission nahi hai ya role bot se upar hai."
        except discord.HTTPException as e:
            return f"Role update fail ho gaya: `{e}`"

    if action == "set_nickname":
        try:
            await target.edit(nick=nick or None, reason=clean_reason)
            print(f"[ACTION] NICKNAME {target} -> {nick!r}", flush=True)
            return f"✏️ {target.mention} ka nickname update kar diya gaya: **{nick or 'Reset'}**"
        except discord.Forbidden:
            return "Bot ke paas `Manage Nicknames` permission nahi hai ya target ka role upar hai."
        except discord.HTTPException as e:
            return f"Nickname change fail ho gaya: `{e}`"

    if target.id == config.OWNER_ID:
        return "Owner ko moderate nahi kiya ja sakta."
    if bot.user and target.id == bot.user.id:
        return "Bot khud ko moderate nahi kar sakta."

    if action == "warn":
        warn_text = f"⚠️ {target.mention} — **Warning:** {clean_reason}"
        print(f"[MOD] WARN {target} ({uid}) | Reason: {clean_reason}", flush=True)
        if tcid or cname:
            dest = _resolve_channel(guild, None, tcid, cname)
            if dest and hasattr(dest, "send") and dest != channel:
                try:
                    await dest.send(warn_text)
                    return f"⚠️ {target.mention} ko {getattr(dest, 'mention', 'channel')} mein warning de di gayi."
                except discord.Forbidden:
                    return f"Bot ke paas {getattr(dest, 'mention', 'channel')} mein warning bhejne ki permission nahi hai."
        return warn_text

    if action == "timeout":
        dur_str = duration or "10m"
        delta = parse_duration(dur_str)
        if not delta:
            return f"Invalid timeout duration: `{dur_str}` (example: `10m`, `1h`, `1d`)."
        try:
            await target.timeout(delta, reason=clean_reason)
            print(f"[MOD] TIMEOUT {target} ({uid}) for {dur_str} | Reason: {clean_reason}", flush=True)
            return f"🔇 {target.mention} ko **{dur_str}** ke liye timeout kar diya gaya. Reason: {clean_reason}"
        except discord.Forbidden:
            return "Bot ke paas `Moderate Members` permission nahi hai ya target ka role upar hai."
        except discord.HTTPException as e:
            return f"Timeout fail ho gaya: `{e}`"

    if action == "untimeout":
        try:
            await target.timeout(None, reason=clean_reason)
            print(f"[MOD] UNTIMEOUT {target} ({uid})", flush=True)
            return f"🔊 {target.mention} ka timeout hata diya gaya."
        except discord.Forbidden:
            return "Bot ke paas `Moderate Members` permission nahi hai."
        except discord.HTTPException as e:
            return f"Untimeout fail ho gaya: `{e}`"

    if action == "kick":
        try:
            await target.kick(reason=clean_reason)
            print(f"[MOD] KICK {target} ({uid}) | Reason: {clean_reason}", flush=True)
            return f"👢 **{target.display_name}** ko server se kick kar diya gaya. Reason: {clean_reason}"
        except discord.Forbidden:
            return "Bot ke paas `Kick Members` permission nahi hai ya target ka role upar hai."
        except discord.HTTPException as e:
            return f"Kick fail ho gaya: `{e}`"

    if action == "ban":
        try:
            await target.ban(reason=clean_reason, delete_message_days=0)
            print(f"[MOD] BAN {target} ({uid}) | Reason: {clean_reason}", flush=True)
            return f"🔨 **{target.display_name}** ko server se ban kar diya gaya. Reason: {clean_reason}"
        except discord.Forbidden:
            return "Bot ke paas `Ban Members` permission nahi hai ya target ka role upar hai."
        except discord.HTTPException as e:
            return f"Ban fail ho gaya: `{e}`"

    return f"Unknown action: `{action}`"
