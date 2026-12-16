import os
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID") or "1477484876406984815")
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "nth_nothing.").strip()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

GEMINI_MODEL = "gemini-2.5-flash"
GROQ_MODEL = "openai/gpt-oss-120b"


def is_owner(ctx) -> bool:
    """Return True only if the command author matches OWNER_ID."""
    return ctx.author.id == OWNER_ID


def load_rules() -> str:
    try:
        with open("rules.txt", "r", encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return "1. No abusive language or disrespect.\n2. No spam or unauthorized promotions."