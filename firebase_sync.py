import asyncio
import json
import os
from pathlib import Path
import aiohttp

ROOT = Path(__file__).parent
DEFAULT_RTDB_URL = "https://sufi-ai-default-rtdb.asia-southeast1.firebasedatabase.app"
FIREBASE_DB_URL = os.getenv("FIREBASE_DB_URL", DEFAULT_RTDB_URL).strip().rstrip("/")

SYNC_NODES = {
    "dashboard_config": ROOT / "dashboard_config.json",
    "ai_providers": ROOT / "ai_providers.json",
    "dm_routes": ROOT / "dm_routes.json",
    "url_strikes": ROOT / "url_strikes.json",
}


async def pull_all_from_firebase() -> None:
    """Pull saved JSON configs from Firebase Realtime Database on startup (Render-safe)."""
    if not FIREBASE_DB_URL:
        return
    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for node, path in SYNC_NODES.items():
                url = f"{FIREBASE_DB_URL}/nmc_bot/{node}.json"
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if isinstance(data, dict) and data:
                            with open(path, "w", encoding="utf-8") as f:
                                json.dump(data, f, ensure_ascii=False, indent=2)
                            print(f"[FIREBASE] Pulled {node} from RTDB.", flush=True)
                        elif path.exists():
                            # Seed Firebase with existing local file on first boot
                            with open(path, "r", encoding="utf-8") as f:
                                local_data = json.load(f)
                            await session.put(url, json=local_data)
                            print(f"[FIREBASE] Seeded {node} to RTDB.", flush=True)
                    else:
                        print(f"[FIREBASE] Pull {node} HTTP {resp.status}", flush=True)
    except Exception as e:
        print(f"[FIREBASE] Startup sync warning: {e}", flush=True)


async def push_node_to_firebase(node: str, data: dict) -> None:
    """Push a single config node to Firebase Realtime Database."""
    if not FIREBASE_DB_URL:
        return
    url = f"{FIREBASE_DB_URL}/nmc_bot/{node}.json"
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.put(url, json=data) as resp:
                if resp.status == 200:
                    print(f"[FIREBASE] Saved {node} -> RTDB.", flush=True)
                else:
                    print(f"[FIREBASE] Save {node} failed HTTP {resp.status}", flush=True)
    except Exception as e:
        print(f"[FIREBASE] Save {node} error: {e}", flush=True)


def schedule_firebase_push(node: str, data: dict) -> None:
    """Fire-and-forget async push if an event loop is running."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(push_node_to_firebase(node, data))
    except RuntimeError:
        pass
