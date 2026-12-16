import json
import re
from discord.ext import commands
import config
from ai_engine import ask_ai


class RuleScanner(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="scan")
    @commands.check(config.is_owner)
    async def scan_chat(self, ctx: commands.Context, limit: int = 50):

        limit = max(5, min(limit, 200))
        print(f"[SCAN] #{ctx.channel.name}: Scanning last {limit} messages...", flush=True)
        status_msg = await ctx.send(f"Pichle {limit} messages scan kar raha hoon...")

        chat_log = []
        async for msg in ctx.channel.history(limit=limit + 2):
            if msg.id in (ctx.message.id, status_msg.id):
                continue
            if msg.author.bot or msg.author.id == config.OWNER_ID:
                continue
            content = msg.content.strip()
            if not content:
                continue
            chat_log.append({
                "user_id": str(msg.author.id),
                "username": msg.author.display_name,
                "msg": content[:300],
            })

        chat_log.reverse()
        if not chat_log:
            await status_msg.edit(content="Scan karne ke liye koi user messages nahi mile.")
            return

        rules = config.load_rules()
        system_prompt = (
            "You are a fair, polite, and firm Discord moderation assistant. "
            "Review the chat JSON against the server rules. "
            "Ignore harmless jokes or normal banter unless a clear rule is broken. "
            "Return ONLY a valid JSON array with no extra text. "
            "Format: [{\"user_id\": \"123\", \"rule\": \"short rule broken\", "
            "\"warning\": \"polite, clear warning in Roman Urdu or English matching the user's language\"}]. "
            "If nobody broke any rules, return exactly: []"
        )
        user_prompt = f"SERVER RULES:\n{rules}\n\nCHAT MESSAGES:\n{json.dumps(chat_log, ensure_ascii=False)}"

        try:
            print(f"[SCAN] Sending {len(chat_log)} messages to AI for rule check...", flush=True)
            raw = await ask_ai(system_prompt, user_prompt, prefer="gemini")
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
            match = re.search(r"\[.*\]", cleaned, re.DOTALL)
            violations = json.loads(match.group(0) if match else cleaned)
            print(f"[SCAN] AI finished. Violations found: {len(violations)}", flush=True)
        except Exception as e:
            print(f"[SCAN] Error: {e}", flush=True)
            await status_msg.edit(content=f"Scan fail ho gaya: `{e}`")
            return

        if not violations:
            await status_msg.edit(content=f"Last {len(chat_log)} messages check kar liye — koi rule violation nahi mili.")
            return

        lines = ["**Rule Check Warnings:**\n"]
        seen_users = set()
        for item in violations:
            uid = str(item.get("user_id", "")).strip()
            if not uid or uid in seen_users:
                continue
            seen_users.add(uid)
            rule = item.get("rule", "Server Rule")
            warning = item.get("warning", "Please server rules follow karein.")
            lines.append(f"<@{uid}> — **{rule}**\n> {warning}\n")

        output = "\n".join(lines)
        await status_msg.delete()

        for i in range(0, len(output), 1900):
            await ctx.send(output[i:i + 1900])


async def setup(bot: commands.Bot):
    await bot.add_cog(RuleScanner(bot))