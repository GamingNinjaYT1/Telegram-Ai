import logging
import asyncio
from telegram import Update
from telegram.ext import (
    ApplicationBuilder, MessageHandler, CommandHandler,
    filters, ContextTypes
)
from config import Config
from rate_limiter import RateLimiter
from admin import AdminManager
from google import genai
from google.genai import types

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

client = genai.Client(api_key=Config.GEMINI_API_KEY)
rate_limiter = RateLimiter()
admin = AdminManager()
# history: {user_id: [{"role": "user"|"model", "parts": [{"text": "..."}]}]}
conversations: dict[int, list] = {}


def get_history(user_id: int) -> list:
    if user_id not in conversations:
        conversations[user_id] = []
    return conversations[user_id]


def admin_only(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_user.id not in Config.ADMIN_IDS:
            await update.message.reply_text("🚫 Admin only.")
            return
        return await func(update, context)
    return wrapper


# ── Message handler ────────────────────────────────────────────────────────────
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text

    if admin.is_paused and user_id not in Config.ADMIN_IDS:
        await update.message.reply_text("⚠️ The bot is currently paused. Please try again later.")
        return

    if admin.is_banned(user_id):
        await update.message.reply_text("🚫 You have been banned from using this bot.")
        return

    if rate_limiter.global_limit_reached():
        await update.message.reply_text("🔴 Daily usage limit reached. Try again tomorrow.")
        return

    allowed, wait = rate_limiter.check_user(user_id)
    if not allowed:
        if wait > 0:
            await update.message.reply_text(f"⏳ Please wait {wait}s before sending another message.")
        else:
            await update.message.reply_text(f"📵 Daily limit of {Config.USER_DAILY_LIMIT} messages reached. Try tomorrow!")
        return

    history = get_history(user_id)
    if len(history) >= Config.MAX_HISTORY:
        conversations[user_id] = history[-(Config.MAX_HISTORY - 1):]
        history = conversations[user_id]

    # Build contents for this request (history + new message)
    contents = history + [types.Content(role="user", parts=[types.Part(text=text)])]

    try:
        await update.message.chat.send_action("typing")

        reply = None
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=Config.MODEL,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=Config.SYSTEM_PROMPT,
                        max_output_tokens=1024,
                    )
                )
                reply = response.text
                break
            except Exception as e:
                err = str(e).lower()
                if ("quota" in err or "rate" in err or "429" in err) and attempt < 2:
                    wait_time = 5 * (attempt + 1)
                    logger.warning(f"Rate limit, retrying in {wait_time}s...")
                    await asyncio.sleep(wait_time)
                    await update.message.chat.send_action("typing")
                else:
                    raise

        if reply:
            history.append(types.Content(role="user", parts=[types.Part(text=text)]))
            history.append(types.Content(role="model", parts=[types.Part(text=reply)]))
            rate_limiter.record_request(user_id)
            await update.message.reply_text(reply)

    except Exception as e:
        err = str(e).lower()
        if "quota" in err or "rate" in err or "429" in err:
            await update.message.reply_text("⚠️ Gemini is busy. Please wait a minute and try again.")
        else:
            logger.error(f"Gemini error: {e}")
            await update.message.reply_text("❌ Something went wrong. Please try again.")


# ── User commands ──────────────────────────────────────────────────────────────
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Hello! I'm an AI assistant powered by Gemini.\n\n"
        "Just send me a message to chat!\n\n"
        "/reset — Clear conversation history\n"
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
    await update.message.reply_text("⏸ Bot PAUSED.")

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
        f"• Model: {Config.MODEL}\n"
        f"• Paused: {'Yes ⏸' if admin.is_paused else 'No ▶️'}\n"
        f"• Banned users: {admin.banned_count()}\n\n"
        f"🏆 Top users:\n{top_lines}"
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
    if not context.args:
        await update.message.reply_text(f"Usage: /setuserlimit <n>\nCurrent: {Config.USER_DAILY_LIMIT}/day")
        return
    Config.USER_DAILY_LIMIT = int(context.args[0])
    await update.message.reply_text(f"✅ Per-user limit → {Config.USER_DAILY_LIMIT}/day")

@admin_only
async def cmd_setgloballimit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(f"Usage: /setgloballimit <n>\nCurrent: {Config.GLOBAL_DAILY_LIMIT}/day")
        return
    Config.GLOBAL_DAILY_LIMIT = int(context.args[0])
    await update.message.reply_text(f"✅ Global limit → {Config.GLOBAL_DAILY_LIMIT}/day")

@admin_only
async def cmd_setcooldown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(f"Usage: /setcooldown <seconds>\nCurrent: {Config.USER_COOLDOWN_SECONDS}s")
        return
    Config.USER_COOLDOWN_SECONDS = int(context.args[0])
    await update.message.reply_text(f"✅ Cooldown → {Config.USER_COOLDOWN_SECONDS}s")

@admin_only
async def cmd_resetlimits(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rate_limiter.reset_all()
    await update.message.reply_text("🔄 All counters reset.")

@admin_only
async def cmd_resetuser(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /resetuser <user_id>")
        return
    rate_limiter.reset_user(int(context.args[0]))
    await update.message.reply_text(f"🔄 Counter reset for user {context.args[0]}.")

@admin_only
async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /broadcast <message>")
        return
    msg = " ".join(context.args)
    sent = 0
    for uid in rate_limiter.all_user_ids():
        try:
            await context.bot.send_message(chat_id=uid, text=f"📢 {msg}")
            sent += 1
        except Exception:
            pass
    await update.message.reply_text(f"✅ Sent to {sent} users.")

@admin_only
async def cmd_adminhelp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🛠 Admin Commands\n\n"
        "── Bot control ──\n"
        "/pause — Pause bot\n"
        "/resume — Resume bot\n"
        "/stats — Usage stats\n"
        "/broadcast <msg> — Message all users\n\n"
        "── Rate limits (live) ──\n"
        "/setuserlimit <n> — Daily limit per user\n"
        "/setgloballimit <n> — Total daily limit\n"
        "/setcooldown <s> — Seconds between messages\n"
        "/resetlimits — Reset all counters\n"
        "/resetuser <id> — Reset one user\n\n"
        "── Users ──\n"
        "/ban <id> — Ban user\n"
        "/unban <id> — Unban user"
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

    logger.info("Bot started with Gemini (google-genai).")
    app.run_polling()


if __name__ == "__main__":
    main()
