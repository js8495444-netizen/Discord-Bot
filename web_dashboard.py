import json
import os
from pathlib import Path
from aiohttp import web
from dashboard_store import ALL_AI_PERMISSIONS, load_dashboard_config, save_dashboard_config
from firebase_sync import schedule_firebase_push

ROOT = Path(__file__).parent
PROVIDERS_FILE = ROOT / "ai_providers.json"
HTML_FILE = ROOT / "dashboard" / "index.html"


def _check_auth(request: web.Request) -> bool:
    pw = os.getenv("DASHBOARD_PASSWORD", "").strip()
    if not pw:
        return True
    return request.headers.get("X-Dashboard-Key", "") == pw or request.query.get("key", "") == pw


def _read_providers() -> dict:
    if not PROVIDERS_FILE.exists():
        return {"active_profile": "groq", "auto_fallback": False, "profiles": {}}
    try:
        with open(PROVIDERS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"active_profile": "groq", "auto_fallback": False, "profiles": {}}


def _write_providers(data: dict) -> None:
    with open(PROVIDERS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    schedule_firebase_push("ai_providers", data)


async def start_dashboard(bot) -> web.AppRunner:
    app = web.Application()

    async def handle_index(request: web.Request):
        if not HTML_FILE.exists():
            return web.Response(text="dashboard/index.html missing", status=404)
        return web.FileResponse(HTML_FILE)

    async def handle_health(request: web.Request):
        return web.json_response({"status": "ok", "bot": str(bot.user) if bot.user else "starting"})

    async def handle_state(request: web.Request):
        if not _check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        guilds_data = []
        for g in bot.guilds:
            roles = [
                {"id": str(r.id), "name": r.name, "color": str(r.color)}
                for r in reversed(g.roles)
                if not r.is_default()
            ]
            channels = [
                {"id": str(c.id), "name": c.name}
                for c in g.text_channels
            ]
            guilds_data.append({"id": str(g.id), "name": g.name, "roles": roles, "channels": channels})

        return web.json_response({
            "bot": str(bot.user) if bot.user else "Offline",
            "guilds": guilds_data,
            "all_permissions": ALL_AI_PERMISSIONS,
            "dashboard_config": load_dashboard_config(),
            "ai_providers": _read_providers(),
        })

    async def handle_save_providers(request: web.Request):
        if not _check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                return web.json_response({"error": "Root JSON must be an object"}, status=400)
        except Exception as e:
            return web.json_response({"error": f"Invalid JSON: {e}"}, status=400)
        _write_providers(body)
        print("[DASHBOARD] Updated ai_providers.json", flush=True)
        return web.json_response({"ok": True})

    async def handle_save_config(request: web.Request):
        if not _check_auth(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        body = await request.json()
        save_dashboard_config(body)
        print("[DASHBOARD] Updated dashboard_config.json", flush=True)
        return web.json_response({"ok": True})

    app.router.add_get("/", handle_index)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/api/state", handle_state)
    app.router.add_post("/api/providers", handle_save_providers)
    app.router.add_post("/api/config", handle_save_config)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"[DASHBOARD] Running on http://localhost:{port} (0.0.0.0:{port})", flush=True)
    return runner
