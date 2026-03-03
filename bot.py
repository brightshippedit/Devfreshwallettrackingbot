"""
Solana Dev Wallet Tracker Bot
Tracks fresh wallets connected to developer/creator wallets on Solana
"""

import asyncio
import logging
import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from tracker import WalletTracker

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Load from environment
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN")
HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "YOUR_HELIUS_API_KEY")

tracker = WalletTracker(HELIUS_API_KEY)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = (
        "👋 *Solana Dev Wallet Tracker*\n\n"
        "Track fresh wallets connected to dev/creator wallets.\n\n"
        "*Commands:*\n"
        "/watch `<wallet>` — Start tracking a dev wallet\n"
        "/unwatch `<wallet>` — Stop tracking a wallet\n"
        "/list — Show all watched wallets\n"
        "/scan `<wallet>` — One-time scan for connected wallets\n"
        "/status — Bot status\n"
        "/help — Show this message"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def watch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /watch <wallet_address>")
        return

    wallet = context.args[0].strip()
    chat_id = update.effective_chat.id

    if not tracker.is_valid_solana_address(wallet):
        await update.message.reply_text("❌ Invalid Solana wallet address.")
        return

    tracker.add_watched_wallet(wallet, chat_id)
    await update.message.reply_text(
        f"✅ Now watching:\n`{wallet}`\n\nYou'll be alerted when:\n"
        "• Fresh wallets are funded from this wallet\n"
        "• Connected wallets buy/sell tokens\n"
        "• New tokens are deployed\n"
        "• Suspicious funding patterns are detected",
        parse_mode="Markdown"
    )


async def unwatch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /unwatch <wallet_address>")
        return

    wallet = context.args[0].strip()
    chat_id = update.effective_chat.id
    removed = tracker.remove_watched_wallet(wallet, chat_id)

    if removed:
        await update.message.reply_text(f"🛑 Stopped watching `{wallet}`", parse_mode="Markdown")
    else:
        await update.message.reply_text("Wallet not found in your watch list.")


async def list_wallets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    wallets = tracker.get_watched_wallets(chat_id)

    if not wallets:
        await update.message.reply_text("You have no wallets being watched. Use /watch <address>")
        return

    lines = ["👀 *Watched Wallets:*\n"]
    for i, w in enumerate(wallets, 1):
        lines.append(f"{i}. `{w}`")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def scan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /scan <wallet_address>")
        return

    wallet = context.args[0].strip()
    if not tracker.is_valid_solana_address(wallet):
        await update.message.reply_text("❌ Invalid Solana wallet address.")
        return

    await update.message.reply_text(f"🔍 Scanning `{wallet}`...", parse_mode="Markdown")

    try:
        result = await tracker.scan_wallet(wallet)
        await update.message.reply_text(result, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Scan error: {e}")
        await update.message.reply_text(f"❌ Scan failed: {str(e)}")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    total = tracker.get_total_watched()
    await update.message.reply_text(
        f"🟢 *Bot Status*\n\n"
        f"• Status: Running\n"
        f"• Total wallets tracked: {total}\n"
        f"• RPC: Helius\n"
        f"• Network: Mainnet",
        parse_mode="Markdown"
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)


async def monitor_loop(app: Application):
    """Background loop that monitors watched wallets and sends alerts"""
    await asyncio.sleep(10)  # Wait for bot to start
    logger.info("Monitor loop started")

    while True:
        try:
            alerts = await tracker.check_all_wallets()
            for chat_id, message in alerts:
                try:
                    await app.bot.send_message(
                        chat_id=chat_id,
                        text=message,
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logger.error(f"Failed to send alert to {chat_id}: {e}")
        except Exception as e:
            logger.error(f"Monitor loop error: {e}")

        await asyncio.sleep(30)  # Poll every 30 seconds


def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("watch", watch))
    app.add_handler(CommandHandler("unwatch", unwatch))
    app.add_handler(CommandHandler("list", list_wallets))
    app.add_handler(CommandHandler("scan", scan))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("help", help_cmd))

    loop = asyncio.get_event_loop()
    loop.create_task(monitor_loop(app))

    logger.info("Bot started...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
