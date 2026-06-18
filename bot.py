import os
import logging
from telegram import Update
from telegram.ext import (
    ApplicationBuilder, MessageHandler, CommandHandler,
    filters, ContextTypes
)
from config import Config
from rate_limiter import RateLimiter
from admin import AdminManager
import anthropic

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

claude = anthropic.Anthropic(api_key=Config.ANTHROPIC_API_KEY)
rate_limiter = RateLimiter()
admin = AdminManager()
conversations: dict[int, list] = {}


def get_history(user_id: int) -> list:
    if user_id not in conversations:
        conversations[user_id] = []
    return conversations[user_id]


# ── Admin decorator ────────────────────────────────────────────────────────────
def admin_only(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_user.id not in Config.ADMIN_IDS:
            await update.message.reply_text("🚫 Admin only.")
            return
        return await func(update, context)
    return wrapper


# ── Message handler ────────────────────────────────────────────────────────────
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    text = update.message.text

    if admin.is_paused and user_id not in Config.ADMIN_IDS:
        await update.message.reply_text("⚠️ The bot is currently paused for maintenance. Please try again later.")
        return

    if admin.is_banned(user_id):
        await update.message.reply_text("🚫 You have been banned from using this bot.")
        return

    if rate_limiter.global_limit_reached():
        await update.message.reply_text("🔴 The bot has reached its daily usage limit. Please try again tomorrow.")
        logger.warning(f"Global daily limit reached ({Config.GLOBAL_DAILY_LIMIT})")
        return

    allowed, wait = rate_limiter.check_user(user_id)
    if not allowed:
        if wait > 0:
            await update.message.reply_text(f"⏳ Please wait {wait}s before sending another message.")
        else:
            await update.message.reply_text(
                f"📵 You've reached your daily limit of {Config.USER_DAILY_LIMIT} messages. Try again tomorrow!"
            )
        return

    history = get_history(user_id)
    history.append({"role": "user", "content": text})
    if len(history) > Config.MAX_HISTORY:
        conversations[user_id] = history[-Config.MAX_HISTORY:]
        history = conversations[user_id]

    try:
        await update.message.chat.send_action("typing")
        response = claude.messages.create(
            model=Config.MODEL,
            max_tokens=Config.MAX_TOKENS,
            system=Config.SYSTEM_PROMPT,
            messages=history,
        )
        reply = response.content[0].text
        rate_limiter.record_request(user_id)
        history.append({"role": "assistant", "content": reply})
        await update.message.reply_text(reply)

    except anthropic.RateLimitError:
        await update.message.reply_text("⚠️ API rate limit hit. Please wait a moment.")
    except anthropic.APIError as e:
        logger.error(f"Anthropic API error: {e}")
        await update.message.reply_text("❌ Something went wrong. Please try again.")


# ── User commands ──────────────────────────────────────────────────────────────
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Hello! I'm an AI assistant powered by Claude.\n\n"
        "Just send me a message to chat!\n\n"
        "Commands:\n"
        "/reset — Clear your conversation history\n"
        "/usage — See your daily usage stats"
    )

async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conversations.pop(update.effective_user.id, None)
    await update.message.reply_text("✅ Conversation cleared.")

async def cmd_usage(update: Update, context: ContextTypes.DEFAULT_TYPE):
    stats = rate_limiter.user_stats(update.effective_user.id)
    await update.message.reply_text(
        f"📊 Your usage today:\n"
        f"• Messages sent: {stats['count']}\n"
        f"• Remaining: {stats['remaining']} / {Config.USER_DAILY_LIMIT}"
    )


# ── Admin commands ─────────────────────────────────────────────────────────────
@admin_only
async def cmd_pause(update: Update, context: ContextTypes.DEFAULT_TYPE):
    admin.pause()
    await update.message.reply_text("⏸ Bot PAUSED. Users see maintenance message.")

@admin_only
async def cmd_resume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    admin.resume()
    await update.message.reply_text("▶️ Bot RESUMED.")

@admin_only
async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s = rate_limiter.global_stats()
    top = rate_limiter.top_users(5)
    top_lines = "\n".join([f"  • {uid}: {count} msgs" for uid, count in top]) or "  None yet"
    await update.message.reply_text(
        f"📈 Global Stats\n"
        f"• Total today: {s['total_today']} / {Config.GLOBAL_DAILY_LIMIT}\n"
        f"• Remaining: {s['remaining']}\n"
        f"• Active users: {s['active_users']}\n"
        f"• Per-user limit: {Config.USER_DAILY_LIMIT} msg/day\n"
        f"• Cooldown: {Config.USER_COOLDOWN_SECONDS}s\n"
        f"• Bot paused: {'Yes ⏸' if admin.is_paused else 'No ▶️'}\n"
        f"• Banned users: {admin.banned_count()}\n\n"
        f"🏆 Top users today:\n{top_lines}"
    )

@admin_only
async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /ban <user_id>")
        return
    uid = int(context.args[0])
    admin.ban(uid)
    conversations.pop(uid, None)
    await update.message.reply_text(f"🚫 User {uid} banned.")

@admin_only
async def cmd_unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /unban <user_id>")
        return
    uid = int(context.args[0])
    admin.unban(uid)
    await update.message.reply_text(f"✅ User {uid} unbanned.")

@admin_only
async def cmd_setuserlimit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Change per-user daily message limit live."""
    if not context.args:
        await update.message.reply_text(
            f"Usage: /setuserlimit <number>\n"
            f"Current: {Config.USER_DAILY_LIMIT} msg/user/day"
        )
        return
    try:
        new = int(context.args[0])
        if new < 1:
            raise ValueError
        Config.USER_DAILY_LIMIT = new
        await update.message.reply_text(f"✅ Per-user daily limit → {new} messages/day")
    except ValueError:
        await update.message.reply_text("❌ Provide a positive number. E.g. /setuserlimit 30")

@admin_only
async def cmd_setgloballimit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Change global daily request limit live."""
    if not context.args:
        await update.message.reply_text(
            f"Usage: /setgloballimit <number>\n"
            f"Current: {Config.GLOBAL_DAILY_LIMIT} total requests/day"
        )
        return
    try:
        new = int(context.args[0])
        if new < 1:
            raise ValueError
        Config.GLOBAL_DAILY_LIMIT = new
        await update.message.reply_text(f"✅ Global daily limit → {new} total requests/day")
    except ValueError:
        await update.message.reply_text("❌ Provide a positive number. E.g. /setgloballimit 200")

@admin_only
async def cmd_setcooldown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Change per-message cooldown live."""
    if not context.args:
        await update.message.reply_text(
            f"Usage: /setcooldown <seconds>\n"
            f"Current: {Config.USER_COOLDOWN_SECONDS}s between messages"
        )
        return
    try:
        new = int(context.args[0])
        if new < 0:
            raise ValueError
        Config.USER_COOLDOWN_SECONDS = new
        await update.message.reply_text(f"✅ Cooldown → {new}s between messages")
    except ValueError:
        await update.message.reply_text("❌ Provide a non-negative number. E.g. /setcooldown 5")

@admin_only
async def cmd_resetlimits(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Reset all counters (clears today's usage for everyone)."""
    rate_limiter.reset_all()
    await update.message.reply_text("🔄 All usage counters reset.")

@admin_only
async def cmd_resetuser(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Reset one user's usage counter."""
    if not context.args:
        await update.message.reply_text("Usage: /resetuser <user_id>")
        return
    uid = int(context.args[0])
    rate_limiter.reset_user(uid)
    await update.message.reply_text(f"🔄 Usage counter reset for user {uid}.")

@admin_only
async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /broadcast <message>")
        return
    msg = " ".join(context.args)
    uids = rate_limiter.all_user_ids()
    sent = 0
    for uid in uids:
        try:
            await context.bot.send_message(chat_id=uid, text=f"📢 {msg}")
            sent += 1
        except Exception:
            pass
    await update.message.reply_text(f"✅ Broadcast sent to {sent} users.")

@admin_only
async def cmd_adminhelp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🛠 Admin Commands\n\n"
        "── Bot control ──\n"
        "/pause — Pause bot for all users\n"
        "/resume — Resume bot\n"
        "/stats — Full usage stats + top users\n"
        "/broadcast <msg> — Message all users\n\n"
        "── Rate limits (live, no restart needed) ──\n"
        "/setuserlimit <n> — Daily msg limit per user\n"
        "/setgloballimit <n> — Total daily limit (all users)\n"
        "/setcooldown <s> — Seconds between messages\n"
        "/resetlimits — Reset all counters to zero\n"
        "/resetuser <id> — Reset one user's counter\n\n"
        "── User management ──\n"
        "/ban <user_id> — Ban a user\n"
        "/unban <user_id> — Unban a user\n\n"
        "/adminhelp — This menu"
    )


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    app = ApplicationBuilder().token(Config.TELEGRAM_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("reset", cmd_reset))
    app.add_handler(CommandHandler("usage", cmd_usage))

    app.add_handler(CommandHandler("pause", cmd_pause))
    app.add_handler(CommandHandler("resume", cmd_resume))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("ban", cmd_ban))
    app.add_handler(CommandHandler("unban", cmd_unban))
    app.add_handler(CommandHandler("setuserlimit", cmd_setuserlimit))
    app.add_handler(CommandHandler("setgloballimit", cmd_setgloballimit))
    app.add_handler(CommandHandler("setcooldown", cmd_setcooldown))
    app.add_handler(CommandHandler("resetlimits", cmd_resetlimits))
    app.add_handler(CommandHandler("resetuser", cmd_resetuser))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("adminhelp", cmd_adminhelp))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot started.")
    app.run_polling()


if __name__ == "__main__":
    main()
