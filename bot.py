"""
Telegram bot — user-facing side.

Commands:
  /start        — register + welcome
  /setwallet    — link TON wallet to receive ad micropayments
  /deposit      — create a CryptoPay invoice (automated via @CryptoBot)
  /mydeposits   — list deposit history
  /status       — show account info
  /help         — show all commands
"""

import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)

import database as db
from ton import validate_ton_address
from oxapay import create_invoice
from config import (
    TELEGRAM_BOT_TOKEN, ADMIN_TELEGRAM_ID,
    OXAPAY_CURRENCIES, TON_SEND_AMOUNT,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ConversationHandler states
WAITING_WALLET           = 1
WAITING_DEPOSIT_CURRENCY = 2
WAITING_DEPOSIT_AMOUNT   = 3


# ── /start ────────────────────────────────────────────────────────────────────

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db.upsert_user(user.id, user.username or user.first_name)

    row = db.get_user(user.id)
    wallet_status = (
        f"✅ Wallet linked: `{row['ton_wallet']}`"
        if row["ton_wallet"]
        else "⚠️ No wallet linked yet — use /setwallet"
    )

    await update.message.reply_markdown(
        f"👋 Welcome to *TON Ad Bot*, {user.first_name}!\n\n"
        f"Earn small TON payments just by receiving promotional messages.\n\n"
        f"{wallet_status}\n\n"
        f"Use /help to see all commands."
    )


# ── /help ─────────────────────────────────────────────────────────────────────

async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_markdown(
        "*Available Commands*\n\n"
        "/start — Register / refresh your account\n"
        "/setwallet — Link your TON wallet address\n"
        "/deposit — Deposit crypto to your balance\n"
        "/mydeposits — View your deposit history\n"
        "/status — View your account info\n"
        "/help — Show this message\n\n"
        f"💡 Each ad delivery sends you *{TON_SEND_AMOUNT} TON* directly to your wallet."
    )


# ── /status ───────────────────────────────────────────────────────────────────

async def status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    row = db.get_user(user.id)
    if not row:
        await update.message.reply_text("Please /start first.")
        return

    deposits = db.get_user_deposits(user.id)
    confirmed = [d for d in deposits if d["status"] == "confirmed"]
    pending   = [d for d in deposits if d["status"] == "pending"]

    wallet_line = f"`{row['ton_wallet']}`" if row["ton_wallet"] else "_Not set_"
    await update.message.reply_markdown(
        f"*Your Account*\n\n"
        f"👤 Username: @{row['username'] or 'N/A'}\n"
        f"💎 TON Wallet: {wallet_line}\n"
        f"✅ Confirmed deposits: {len(confirmed)}\n"
        f"⏳ Pending deposits: {len(pending)}\n"
        f"📢 Ad earnings go directly to your TON wallet."
    )


# ── /setwallet ────────────────────────────────────────────────────────────────

async def setwallet_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Please send your TON wallet address (UQ... or EQ... format):"
    )
    return WAITING_WALLET


async def setwallet_receive(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    address = update.message.text.strip()
    valid = await validate_ton_address(address)

    if not valid:
        await update.message.reply_text(
            "❌ That doesn't look like a valid TON address. Try again or /cancel."
        )
        return WAITING_WALLET

    db.set_user_wallet(update.effective_user.id, address)
    await update.message.reply_markdown(
        f"✅ Wallet linked!\n`{address}`\n\nYou'll now receive TON payments for ads."
    )
    return ConversationHandler.END


# ── /deposit — CryptoPay automated invoice flow ───────────────────────────────

async def deposit_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db.upsert_user(user.id, user.username or user.first_name)

    buttons = [
        [InlineKeyboardButton(c, callback_data=f"dep_cur_{c}")]
        for c in OXAPAY_CURRENCIES
    ]
    await update.message.reply_text(
        "💳 Select the currency you want to deposit:",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return WAITING_DEPOSIT_CURRENCY


async def deposit_currency_chosen(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    currency = query.data.replace("dep_cur_", "")
    ctx.user_data["dep_currency"] = currency

    await query.edit_message_text(
        f"💰 How much *{currency}* do you want to deposit?\n\n"
        f"Reply with a number (e.g. `0.5`):",
        parse_mode="Markdown",
    )
    return WAITING_DEPOSIT_AMOUNT


async def deposit_amount_received(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        amount = float(update.message.text.strip())
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Please enter a valid positive number:")
        return WAITING_DEPOSIT_AMOUNT

    currency = ctx.user_data.get("dep_currency", "TON")
    uid      = update.effective_user.id

    await update.message.reply_text("⏳ Creating your invoice...")

    try:
        invoice = await create_invoice(
            amount=amount,
            currency=currency,
            order_id=str(uid),     # echoed back in webhook so we know which user paid
            description=f"TON Ad Bot deposit — {amount} {currency}",
            lifetime=60,           # 60 minutes
        )
    except Exception as e:
        logger.error(f"OxaPay invoice creation failed: {e}")
        await update.message.reply_text(
            "❌ Failed to create invoice. Please try again later."
        )
        return ConversationHandler.END

    # Save as pending deposit in DB (will be confirmed automatically via webhook)
    db.create_deposit(
        telegram_id=uid,
        currency=currency,
        amount=amount,
        invoice_id=invoice.get("track_id"),
    )

    pay_link = invoice["pay_link"]
    await update.message.reply_markdown(
        f"✅ *Invoice created!*\n\n"
        f"Amount: *{amount} {currency}*\n"
        f"Expires in: 1 hour\n\n"
        f"👉 [Pay now via OxaPay]({pay_link})\n\n"
        f"Your balance will be credited automatically once payment is confirmed.",
        disable_web_page_preview=True,
    )
    return ConversationHandler.END


# ── /mydeposits ───────────────────────────────────────────────────────────────

async def my_deposits(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    deposits = db.get_user_deposits(update.effective_user.id)
    if not deposits:
        await update.message.reply_text("You have no deposit records yet.")
        return

    lines = ["*Your Deposits:*\n"]
    for d in deposits[:10]:
        emoji = {"confirmed": "✅", "pending": "⏳", "rejected": "❌"}.get(d["status"], "❓")
        lines.append(f"{emoji} {d['amount']} {d['currency']} — {d['status']}")

    await update.message.reply_markdown("\n".join(lines))


# ── Cancel ────────────────────────────────────────────────────────────────────

async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END


# ── Admin notify helper (called by scheduler) ─────────────────────────────────

async def notify_user_ad_sent(bot, telegram_id: int, amount: float, memo: str):
    try:
        await bot.send_message(
            telegram_id,
            f"📢 *Ad Payment Received!*\n\n"
            f"💎 You received *{amount} TON* to your wallet.\n\n"
            f"📝 *Message:* {memo}",
            parse_mode="Markdown",
        )
    except Exception as e:
        logger.warning(f"Could not notify user {telegram_id}: {e}")


# ── App builder ───────────────────────────────────────────────────────────────

def build_app():
    db.init_db()
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    wallet_conv = ConversationHandler(
        entry_points=[CommandHandler("setwallet", setwallet_start)],
        states={
            WAITING_WALLET: [MessageHandler(filters.TEXT & ~filters.COMMAND, setwallet_receive)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    deposit_conv = ConversationHandler(
        entry_points=[CommandHandler("deposit", deposit_start)],
        states={
            WAITING_DEPOSIT_CURRENCY: [
                CallbackQueryHandler(deposit_currency_chosen, pattern="^dep_cur_"),
            ],
            WAITING_DEPOSIT_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, deposit_amount_received),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(CommandHandler("start",      start))
    app.add_handler(CommandHandler("help",       help_cmd))
    app.add_handler(CommandHandler("status",     status))
    app.add_handler(CommandHandler("mydeposits", my_deposits))
    app.add_handler(wallet_conv)
    app.add_handler(deposit_conv)

    return app


if __name__ == "__main__":
    build_app().run_polling()