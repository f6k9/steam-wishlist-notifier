import os
import subprocess
import sys
import time
from services.env import load_env

load_env()

from services import db
from services.app_logger import get_logger

logger = get_logger("orchestrator")

def main():
    # Initialise SQLite schema on first run (idempotent)
    db.init_db()
    logger.info("Database initialised.")
    logger.info("Starting services...")

    # Start FastAPI on port 8000
    logger.info("Starting FastAPI WhatsApp Webhook server on port 8000...")
    fastapi_proc = subprocess.Popen(
        ["uvicorn", "apps.wishlist_app:app", "--host", "0.0.0.0", "--port", "8000"],
        stdout=sys.stdout,
        stderr=sys.stderr
    )

    # Start Streamlit on port 8501
    logger.info("Starting Streamlit Dashboard on port 8501...")
    streamlit_proc = subprocess.Popen(
        ["streamlit", "run", "apps/dashboard_app.py", "--server.port", "8501", "--server.address", "0.0.0.0"],
        stdout=sys.stdout,
        stderr=sys.stderr
    )

    # Start Discord Bot if token is configured
    discord_proc = None
    discord_token = os.environ.get("DISCORD_BOT_TOKEN")
    if discord_token:
        logger.info("Starting Discord Bot background service...")
        discord_proc = subprocess.Popen(
            ["python", "apps/discord_bot.py"],
            stdout=sys.stdout,
            stderr=sys.stderr
        )
    else:
        logger.info("DISCORD_BOT_TOKEN not configured. Discord Bot service will not start.")

    # Start Telegram Bot if token is configured
    telegram_proc = None
    telegram_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if telegram_token:
        logger.info("Starting Telegram Bot background service...")
        telegram_proc = subprocess.Popen(
            ["python", "apps/telegram_bot.py"],
            stdout=sys.stdout,
            stderr=sys.stderr
        )
    else:
        logger.info("TELEGRAM_BOT_TOKEN not configured. Telegram Bot service will not start.")

    try:
        while True:
            if fastapi_proc.poll() is not None:
                logger.critical("FastAPI server has stopped unexpectedly. Exiting...")
                sys.exit(1)

            if streamlit_proc.poll() is not None:
                logger.critical("Streamlit dashboard has stopped unexpectedly. Exiting...")
                sys.exit(1)

            if discord_proc and discord_proc.poll() is not None:
                logger.critical("Discord bot has stopped unexpectedly. Exiting...")
                sys.exit(1)

            if telegram_proc and telegram_proc.poll() is not None:
                logger.critical("Telegram bot has stopped unexpectedly. Exiting...")
                sys.exit(1)

            time.sleep(2)
    except KeyboardInterrupt:
        logger.info("Shutting down services...")
        fastapi_proc.terminate()
        streamlit_proc.terminate()
        if discord_proc:
            discord_proc.terminate()
        if telegram_proc:
            telegram_proc.terminate()
        fastapi_proc.wait()
        streamlit_proc.wait()
        if discord_proc:
            discord_proc.wait()
        if telegram_proc:
            telegram_proc.wait()
        logger.info("All services terminated.")



if __name__ == "__main__":
    main()
