import os


class Config:
    # ── Credentials ────────────────────────────────────────────────────────────
    TELEGRAM_TOKEN: str = os.environ["TELEGRAM_TOKEN"]
    GEMINI_API_KEY: str = os.environ["GEMINI_API_KEY"]
    ADMIN_IDS: set[int] = {7140576750}

    # ── Gemini settings ────────────────────────────────────────────────────────
    MODEL: str = "gemini-1.5-flash"   # Fast and free-tier friendly
    SYSTEM_PROMPT: str = os.environ.get(
        "SYSTEM_PROMPT",
        "You are a helpful, friendly AI assistant. Keep answers concise."
    )

    # ── Rate limits (all changeable live via admin commands) ───────────────────
    USER_DAILY_LIMIT: int = 50
    USER_COOLDOWN_SECONDS: int = 3
    GLOBAL_DAILY_LIMIT: int = 500

    # ── Conversation memory ────────────────────────────────────────────────────
    MAX_HISTORY: int = 20   # pairs of messages kept per user
