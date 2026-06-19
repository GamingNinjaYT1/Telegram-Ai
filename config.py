import os


class Config:
    # ── Credentials ────────────────────────────────────────────────────────────
    TELEGRAM_TOKEN: str = os.environ["TELEGRAM_TOKEN"]
    GROQ_API_KEY: str = os.environ["GROQ_API_KEY"]
    ADMIN_IDS: set[int] = {7140576750}

    # ── Groq settings ──────────────────────────────────────────────────────────
    MODEL: str = "llama-3.3-70b-versatile"  # Best free model on Groq
    SYSTEM_PROMPT: str = os.environ.get(
        "SYSTEM_PROMPT",
        "You are a helpful, friendly AI assistant. Keep answers concise."
    )

    # ── Rate limits (all changeable live via admin commands) ───────────────────
    USER_DAILY_LIMIT: int = 50
    USER_COOLDOWN_SECONDS: int = 3
    GLOBAL_DAILY_LIMIT: int = 500

    # ── Conversation memory ────────────────────────────────────────────────────
    MAX_HISTORY: int = 20
