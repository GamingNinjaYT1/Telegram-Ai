import os


class Config:
    # ── Credentials (set these as Railway env vars, never hardcode) ────────────
    TELEGRAM_TOKEN: str = os.environ["TELEGRAM_TOKEN"]
    ANTHROPIC_API_KEY: str = os.environ["ANTHROPIC_API_KEY"]
    ADMIN_IDS: set[int] = {7140576750}  # Your Telegram user ID

    # ── Claude settings ────────────────────────────────────────────────────────
    MODEL: str = "claude-haiku-4-5-20251001"
    MAX_TOKENS: int = 1024
    SYSTEM_PROMPT: str = os.environ.get(
        "SYSTEM_PROMPT",
        "You are a helpful, friendly AI assistant. Keep answers concise."
    )

    # ── Rate limits (all changeable live via admin commands) ───────────────────
    USER_DAILY_LIMIT: int = 50        # max messages per user per day
    USER_COOLDOWN_SECONDS: int = 3    # seconds between messages
    GLOBAL_DAILY_LIMIT: int = 500     # max total requests across all users per day

    # ── Conversation memory ────────────────────────────────────────────────────
    MAX_HISTORY: int = 20
