"""
main.py — starts everything together:
  - Telegram bot (polling)
  - Background ad scheduler
  - FastAPI web server (uvicorn)

Run: python main.py
"""

import asyncio
import threading
import uvicorn
import logging

from bot import build_app
from scheduler import scheduler_loop
from web import app as fastapi_app
from config import WEB_HOST, WEB_PORT
import database as db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


def run_webserver():
    """Run FastAPI in a separate thread."""
    uvicorn.run(fastapi_app, host=WEB_HOST, port=WEB_PORT, log_level="warning")


async def run_bot_and_scheduler():
    """Run the Telegram bot and the scheduler concurrently."""
    db.init_db()
    telegram_app = build_app()

    async with telegram_app:
        await telegram_app.initialize()
        await telegram_app.start()

        bot = telegram_app.bot

        # Start scheduler as background task
        asyncio.create_task(scheduler_loop(bot))

        logger.info("🤖 Telegram bot started.")
        logger.info(f"🌐 Web UI running at http://{WEB_HOST}:{WEB_PORT}")
        logger.info("🔑 Admin panel: http://localhost:8000/admin/login  (default pw: admin1234)")

        # Keep the bot running
        await telegram_app.updater.start_polling(drop_pending_updates=True)
        await asyncio.Event().wait()   # block forever

        await telegram_app.updater.stop()
        await telegram_app.stop()


if __name__ == "__main__":
    # Start web server in background thread
    web_thread = threading.Thread(target=run_webserver, daemon=True)
    web_thread.start()

    # Run bot + scheduler in the main async loop
    asyncio.run(run_bot_and_scheduler())