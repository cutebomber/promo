"""
Scheduler — two background loops:

1. poll_payments_loop  — checks pending OxaPay invoices every 10 seconds
                         and confirms them when paid (replaces webhook)

2. scheduler_loop      — every AD_SEND_INTERVAL seconds:
                         a. checks admin wallet balance
                         b. sends TON + memo to eligible users for active campaigns
"""

import asyncio
import logging

import database as db
from ton import send_ton, get_wallet_balance
from oxapay import get_invoice
from config import AD_SEND_INTERVAL, ADMIN_TON_WALLET, TELEGRAM_BOT_TOKEN

logger = logging.getLogger(__name__)

POLL_INTERVAL = 10  # seconds between invoice status checks


# ── Payment polling loop ──────────────────────────────────────────────────────

async def _confirm_invoice(deposit, bot):
    """Mark a deposit confirmed and notify the user/advertiser."""
    invoice_id  = deposit["invoice_id"]
    telegram_id = deposit["telegram_id"]
    amount      = deposit["amount"]
    currency    = deposit["currency"]

    db.confirm_deposit_by_invoice(invoice_id)
    logger.info(f"✅ Payment confirmed — invoice {invoice_id} | {amount} {currency}")

    if telegram_id < 0:
        # Advertiser top-up — credit their ad balance
        adv_id = -telegram_id
        db.update_advertiser_balance(adv_id, amount)
        logger.info(f"💳 Credited {amount} {currency} to advertiser #{adv_id}")
    else:
        # Regular user deposit — notify them in Telegram
        if bot:
            try:
                await bot.send_message(
                    telegram_id,
                    f"✅ *Deposit Confirmed!*\n\n"
                    f"💰 *{amount} {currency}* has been received.\n"
                    f"Thank you for supporting the platform!",
                    parse_mode="Markdown",
                )
            except Exception as e:
                logger.warning(f"Could not notify user {telegram_id}: {e}")


async def poll_payments_loop(bot=None):
    """
    Every POLL_INTERVAL seconds, fetch all pending deposits and check
    their status on OxaPay. Confirm any that are paid.
    """
    logger.info("💳 Payment polling loop started.")
    while True:
        try:
            pending = db.get_all_pending_deposits()
            for deposit in pending:
                if not deposit["invoice_id"]:
                    continue
                try:
                    data = await get_invoice(str(deposit["invoice_id"]))
                    status = data.get("status", "")
                    if status == "paid":
                        await _confirm_invoice(deposit, bot)
                    elif status in ("expired", "cancelled"):
                        # Clean up dead invoices so they don't keep getting polled
                        db.reject_deposit(deposit["id"])
                        logger.info(f"🗑️  Invoice {deposit['invoice_id']} {status} — removed.")
                except Exception as e:
                    logger.warning(f"Could not check invoice {deposit['invoice_id']}: {e}")

        except Exception as e:
            logger.error(f"Payment poll error: {e}", exc_info=True)

        await asyncio.sleep(POLL_INTERVAL)


# ── Ad delivery loop ──────────────────────────────────────────────────────────

async def _deliver_campaign(campaign, users, bot):
    """Deliver one campaign to all eligible users."""
    from bot import notify_user_ad_sent

    cost_per_user  = campaign["cost_per_user"]
    fee_per_user   = campaign["fee_per_user"]
    total_per_user = cost_per_user + fee_per_user
    memo           = campaign["memo_text"]
    campaign_id    = campaign["id"]

    import database as _db
    conn = _db.get_conn()

    for user in users:
        tid    = user["telegram_id"]
        wallet = user["ton_wallet"]

        if db.already_delivered(campaign_id, tid):
            continue

        # Re-read budget to stay accurate across iterations
        row = conn.execute(
            "SELECT budget_ton FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if not row or row["budget_ton"] < total_per_user:
            logger.info(f"Campaign {campaign_id} budget exhausted.")
            conn.execute("UPDATE campaigns SET status='completed' WHERE id=?", (campaign_id,))
            conn.commit()
            break

        delivery_id = db.log_delivery(campaign_id, tid, wallet, cost_per_user)
        result      = await send_ton(wallet, cost_per_user, memo)

        if result["success"]:
            db.update_delivery(delivery_id, result["tx_hash"], "sent")
            conn.execute(
                "UPDATE campaigns SET budget_ton=budget_ton-?, users_reached=users_reached+1 WHERE id=?",
                (total_per_user, campaign_id),
            )
            conn.commit()
            logger.info(f"✅ Sent {cost_per_user} TON → {wallet} | tx={result['tx_hash']}")

            if bot:
                await notify_user_ad_sent(bot, tid, cost_per_user, memo)
        else:
            db.update_delivery(delivery_id, None, "failed")
            logger.warning(f"❌ Failed to send to {wallet}: {result['error']}")

        await asyncio.sleep(1)  # brief pause between sends to avoid rate limits

    conn.close()


async def scheduler_loop(bot=None):
    """Main ad delivery loop."""
    logger.info("🕐 Ad scheduler started.")
    while True:
        try:
            balance = await get_wallet_balance(ADMIN_TON_WALLET)
            logger.info(f"Admin wallet balance: {balance:.4f} TON")

            if balance < 0.05:
                logger.warning("⚠️  Wallet balance low — top up to continue deliveries.")
            else:
                campaigns = db.get_active_campaigns()
                users     = db.get_all_active_users_with_wallet()

                if campaigns and users:
                    logger.info(f"Delivering {len(campaigns)} campaign(s) to {len(users)} users.")
                    for campaign in campaigns:
                        await _deliver_campaign(campaign, users, bot)
                else:
                    logger.info("No active campaigns or eligible users — sleeping.")

        except Exception as e:
            logger.error(f"Scheduler error: {e}", exc_info=True)

        await asyncio.sleep(AD_SEND_INTERVAL)


def start_scheduler(bot=None):
    """Start both loops as background asyncio tasks."""
    loop = asyncio.get_event_loop()
    loop.create_task(poll_payments_loop(bot))
    loop.create_task(scheduler_loop(bot))