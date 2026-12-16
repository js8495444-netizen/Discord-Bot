# NMC Bot — All Commands & Features

## 1. AI & Moderation Commands

| Command | Aliases / Case | Who Can Use | Explanation |
| :--- | :--- | :--- | :--- |
| `!nmc <prompt>` | `!NMC`, `!Nmc` (case-insensitive) | Owner + Roles enabled in Dashboard | Main AI command. Ask questions, check live server stats, reply to a user's message, or give natural-language server instructions (`warn`, `timeout`, `kick`, `ban`, `purge`, `send_message`, `dm_user`, channels, roles, webhooks). Non-owner roles follow their Dashboard **cooldown timer** (default 60s) and **per-action permissions**. |
| `!scan [limit]` | `!SCAN` | Owner Only | Reads the last `limit` (5–200, default 50) messages in 1 batch AI call against `rules.txt` and politely warns rule breakers. |
| `!mirror` | `!chenal` | Owner Only | Creates a private Forum channel (`#channel-mirror`) visible only to the Owner with 1 post per text channel for live 2-way zero-AI sync. |
| `!cmds` | `!help` | Owner Only | Shows the quick command list inside Discord. |

---

## 2. URL Guard Commands (Non-AI, Low RAM)

| Command | Alternative | Who Can Use | Explanation |
| :--- | :--- | :--- | :--- |
| `/url @user` or `/url @role` | `!url @user` / `!url @role` | Owner Only | Adds a user or role to the URL allow list so their links are not deleted. |
| `/unurl @user` or `/unurl @role` | `!unurl @user` / `!unurl @role` | Owner Only | Removes a user or role from the URL allow list so URL Guard blocks their links again. |

### How Auto URL Guard Works
- **Startup Catch-Up (No AI):** When the bot starts up, it scans today's channel messages (streaming, low RAM) and deletes any disallowed `http://` / `https://` messages sent while the bot was offline.
- **Live Same-Day Escalation:**
  1. **1st URL:** Deletes message + short, respectful English reminder (no warning).
  2. **2nd URL (same day):** Deletes message + **Warning (2/4)**.
  3. **3rd URL (same day):** Deletes message + **Last Warning (3/4)**.
  4. **4th URL (same day):** Deletes message + **Automatic Ban**.

---

## 3. Automated Zero-AI Systems
- **DM Forum Ticketing:** When a user replies to the bot's DM, the bot creates/updates their own post in your private Forum channel. Any message you type inside that post goes straight back to that user's DM with **0 AI calls**.
- **Web Dashboard (`http://localhost:8080` or Render `PORT`):**
  - **AI APIs:** Switch `active_profile`, toggle `auto_fallback`, edit models & API keys live.
  - **Roles & Permissions:** View all live server roles, enable `!nmc` per role, set cooldown seconds, and toggle individual AI action permissions.
  - **URL Guard:** Toggle URL Guard ON/OFF, toggle Owner protection ON/OFF, manage allowed roles & users.
  - **All Commands:** Built-in command reference page.
