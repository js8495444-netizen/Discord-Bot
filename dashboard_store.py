import json
from pathlib import Path
from firebase_sync import schedule_firebase_push

CONFIG_FILE = Path(__file__).parent / "dashboard_config.json"

ALL_AI_PERMISSIONS = [
    "chat",
    "warn",
    "timeout",
    "kick",
    "ban",
    "purge",
    "send_message",
    "dm_user",
    "manage_channels",
    "manage_roles",
    "webhooks",
]

ACTION_TO_PERM = {
    "none": "chat",
    "warn": "warn",
    "timeout": "timeout",
    "untimeout": "timeout",
    "kick": "kick",
    "ban": "ban",
    "unban": "ban",
    "list_bans": "ban",
    "purge": "purge",
    "send_message": "send_message",
    "pin_message": "send_message",
    "unpin_message": "send_message",
    "dm_user": "dm_user",
    "set_dm_log_channel": "dm_user",
    "create_channel": "manage_channels",
    "delete_channel": "manage_channels",
    "edit_channel": "manage_channels",
    "slowmode": "manage_channels",
    "lock_channel": "manage_channels",
    "unlock_channel": "manage_channels",
    "create_invite": "manage_channels",
    "audit_logs": "manage_channels",
    "create_role": "manage_roles",
    "delete_role": "manage_roles",
    "add_role": "manage_roles",
    "remove_role": "manage_roles",
    "set_nickname": "manage_roles",
    "list_webhooks": "webhooks",
    "create_webhook": "webhooks",
    "get_or_create_webhook": "webhooks",
    "delete_webhook": "webhooks",
    "delete_all_webhooks": "webhooks",
}

DEFAULT_CONFIG = {
    "role_access": {},
    "url_guard": {
        "enabled": True,
        "apply_to_owner": False,
        "allowed_role_ids": [],
        "allowed_user_ids": [],
    },
    "anti_spam": {
        "enabled": False,
        "max_messages": 5,
        "window_seconds": 5,
        "timeout_minutes": 5,
    },
    "welcome": {
        "enabled": False,
        "channel_id": "",
        "auto_role_id": "",
        "message": "Welcome {user} to **{server}**! Enjoy your stay.",
    },
    "audit_log": {
        "enabled": False,
        "channel_id": "",
    },
}


def load_dashboard_config() -> dict:
    if not CONFIG_FILE.exists():
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return json.loads(json.dumps(DEFAULT_CONFIG))
        for section, defaults in DEFAULT_CONFIG.items():
            if section not in data or not isinstance(data[section], dict):
                data[section] = json.loads(json.dumps(defaults))
            elif isinstance(defaults, dict):
                for k, v in defaults.items():
                    data[section].setdefault(k, v)
        return data
    except Exception:
        return json.loads(json.dumps(DEFAULT_CONFIG))


def save_dashboard_config(data: dict) -> None:
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
    schedule_firebase_push("dashboard_config", data)


def get_member_ai_policy(member, owner_id: int) -> tuple[bool, int, set[str]]:
    """Return (allowed_to_use_nmc, cooldown_seconds, allowed_permissions_set)."""
    if member.id == owner_id:
        return True, 0, set(ALL_AI_PERMISSIONS)

    cfg = load_dashboard_config()
    role_access = cfg.get("role_access", {})
    if not hasattr(member, "roles"):
        return False, 60, set()

    allowed = False
    min_cooldown = None
    perms: set[str] = set()

    for role in member.roles:
        rcfg = role_access.get(str(role.id))
        if not isinstance(rcfg, dict) or not rcfg.get("enabled", False):
            continue
        allowed = True
        cd = max(0, int(rcfg.get("cooldown_seconds", 60)))
        min_cooldown = cd if min_cooldown is None else min(min_cooldown, cd)
        rperms = rcfg.get("allowed_actions") or {}
        for pname in ALL_AI_PERMISSIONS:
            if rperms.get(pname, pname == "chat"):
                perms.add(pname)

    return allowed, (min_cooldown if min_cooldown is not None else 60), perms
