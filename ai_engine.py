import asyncio
import json
import os
import time
from pathlib import Path
import aiohttp
import config

PROVIDERS_FILE = Path(__file__).parent / "ai_providers.json"


def _log(msg: str) -> None:
    print(f"[AI] {msg}", flush=True)


def _resolve_api_key(raw_key: str) -> str:
    key = (raw_key or "").strip()
    if key.startswith("ENV:"):
        env_name = key.split(":", 1)[1].strip()
        return os.getenv(env_name, "").strip()
    return key


def _load_providers() -> list[dict]:
    if PROVIDERS_FILE.exists():
        try:
            with open(PROVIDERS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Profile-based format: active_profile + profiles dict (each profile can be a dict with api_keys list, or a list of dicts)
            profiles = data.get("profiles")
            if isinstance(profiles, dict):
                active = str(data.get("active_profile") or "groq").strip()
                auto_fallback = bool(data.get("auto_fallback", True))
                ordered: list[dict] = []

                def _expand(entry: dict) -> list[dict]:
                    if not entry.get("enabled", True):
                        return []
                    keys = entry.get("api_keys")
                    if isinstance(keys, list):
                        out = []
                        for i, k in enumerate(keys, start=1):
                            item = dict(entry)
                            item["api_key"] = k
                            item["name"] = f"{entry.get('name', 'Provider')} #{i}"
                            out.append(item)
                        return out
                    return [entry]

                active_key = None
                for pname, val in profiles.items():
                    if pname.lower() == active.lower():
                        active_key = pname
                        break
                    if isinstance(val, dict) and (
                        str(val.get("type", "")).lower() == active.lower()
                        or str(val.get("name", "")).lower() == active.lower()
                    ):
                        active_key = pname
                        break

                if active_key and active_key in profiles:
                    val = profiles[active_key]
                    for item in (val if isinstance(val, list) else [val]):
                        if isinstance(item, dict):
                            ordered.extend(_expand(item))
                if auto_fallback:
                    for pname, val in profiles.items():
                        if pname == active_key:
                            continue
                        for item in (val if isinstance(val, list) else [val]):
                            if isinstance(item, dict):
                                ordered.extend(_expand(item))
                return ordered

            # Legacy flat list fallback
            providers = data.get("providers") or []
            return [p for p in providers if p.get("enabled", True)]
        except Exception as e:
            _log(f"ai_providers.json read error ({e}), using .env fallback")

    return [
        {"name": "Groq", "type": "groq", "api_key": config.GROQ_API_KEY, "model": config.GROQ_MODEL},
        {"name": "Gemini", "type": "gemini", "api_key": config.GEMINI_API_KEY, "model": config.GEMINI_MODEL},
    ]


async def _call_gemini(
    session: aiohttp.ClientSession, api_key: str, model: str, system_prompt: str, user_prompt: str
) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": 0.4},
    }
    timeout = aiohttp.ClientTimeout(total=45)
    async with session.post(url, json=payload, timeout=timeout) as resp:
        data = await resp.json()
        if resp.status != 200:
            raise RuntimeError(f"Gemini {resp.status}: {data}")
        candidates = data.get("candidates") or []
        if not candidates or "content" not in candidates[0]:
            raise RuntimeError(f"Gemini returned no content: {data}")
        parts = candidates[0]["content"].get("parts") or []
        if not parts or "text" not in parts[0]:
            raise RuntimeError(f"Gemini returned empty parts: {data}")
        return parts[0]["text"].strip()


async def _call_openai_style(
    session: aiohttp.ClientSession,
    url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "temperature": 0.4,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    timeout = aiohttp.ClientTimeout(total=45)
    async with session.post(url, headers=headers, json=payload, timeout=timeout) as resp:
        data = await resp.json()
        if resp.status != 200:
            raise RuntimeError(f"API {resp.status}: {data}")
        return data["choices"][0]["message"]["content"].strip()


async def ask_ai(system_prompt: str, user_prompt: str, prefer: str = "gemini") -> str:
    providers = _load_providers()
    if not providers:
        raise RuntimeError("ai_providers.json mein koi enabled provider nahi hai.")

    errors = []
    async with aiohttp.ClientSession() as session:
        for idx, p in enumerate(providers, start=1):
            name = p.get("name", f"Provider-{idx}")
            ptype = str(p.get("type", "groq")).strip().lower()
            model = str(p.get("model", "")).strip()
            api_key = _resolve_api_key(str(p.get("api_key", "")))

            if not api_key or api_key.startswith("APNI_"):
                _log(f"[{idx}] {name} skipped (API key set nahi hai)")
                errors.append(f"{name}: API key missing")
                continue

            start = time.perf_counter()
            last_err = None
            for attempt in range(2):
                try:
                    _log(f"[{idx}] Calling {name} ({model})...")
                    if ptype == "gemini":
                        text = await _call_gemini(session, api_key, model, system_prompt, user_prompt)
                    elif ptype == "groq":
                        text = await _call_openai_style(
                            session,
                            "https://api.groq.com/openai/v1/chat/completions",
                            api_key,
                            model,
                            system_prompt,
                            user_prompt,
                        )
                    else:
                        base_url = str(p.get("base_url") or "").strip()
                        if not base_url:
                            raise RuntimeError("base_url missing for openai_compatible")
                        text = await _call_openai_style(session, base_url, api_key, model, system_prompt, user_prompt)

                    _log(f"[{idx}] {name} OK ({time.perf_counter() - start:.2f}s, {len(text)} chars)")
                    return text
                except Exception as e:
                    last_err = e
                    if attempt == 0 and ("503" in str(e) or "UNAVAILABLE" in str(e)):
                        _log(f"[{idx}] {name} temporary 503, retrying in 1.5s...")
                        await asyncio.sleep(1.5)
                        continue
                    break

            _log(f"[{idx}] {name} failed -> switching to next ({last_err})")
            errors.append(f"{name}: {last_err}")

    raise RuntimeError("All AI providers failed: " + " | ".join(errors))
