"""One-shot daily digest run, for cron schedulers such as GitHub Actions.

Performs a single wishlist check and exits, unlike the long-running monitor
thread inside the FastAPI app. Channels are enabled purely by which credentials
are present, so the same script serves WhatsApp only, Telegram only, or both.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.env import load_env

load_env()

from services import db
from services.app_logger import get_logger
from services.steam_client import SteamClient
from services.notifier import WhatsAppNotifier, TelegramNotifier, CompositeNotifier
from services.llama_agent import LlamaAgent
from services.monitor import WishlistMonitor
from services.tools import (
    WishlistTool,
    GameDetailsTool,
    CompareToHistoricalLowTool,
    FindSimilarGamesTool,
    CheckBundleAvailabilityTool,
    GetReviewSummaryTool,
)

logger = get_logger("daily_digest")


def build_notifier():
    """Assembles every channel that has credentials configured."""
    channels = []

    whatsapp_ready = bool(
        os.environ.get("TWILIO_ACCOUNT_SID")
        and os.environ.get("TWILIO_AUTH_TOKEN")
        and os.environ.get("FROM_WHATSAPP")
        and os.environ.get("TO_WHATSAPP")
    )
    telegram_ready = bool(
        os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")
    )

    # Spell out what is and is not configured: on a scheduled runner this log is
    # the only way to tell a missing secret from a delivery failure.
    logger.info(f"WhatsApp configured: {whatsapp_ready}")
    logger.info(f"Telegram configured: {telegram_ready}")

    if whatsapp_ready:
        channels.append(WhatsAppNotifier())
    if telegram_ready:
        channels.append(TelegramNotifier())

    return CompositeNotifier(channels), len(channels)


def main():
    db.init_db()

    steam_id = os.environ.get("STEAM_ID")
    if not steam_id:
        logger.critical("STEAM_ID is not configured. Nothing to check.")
        return 1

    notifier, channel_count = build_notifier()
    if not channel_count:
        logger.critical(
            "No notification channel configured. Set Twilio (WhatsApp) or "
            "TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID."
        )
        return 1

    steam_client = SteamClient()

    agent = None
    if os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("GROQ_API_KEY"):
        tools = [
            WishlistTool(steam_client=steam_client, default_steam_id=steam_id),
            GameDetailsTool(steam_client=steam_client),
            CompareToHistoricalLowTool(steam_client=steam_client),
            FindSimilarGamesTool(steam_client=steam_client, default_steam_id=steam_id),
            CheckBundleAvailabilityTool(steam_client=steam_client),
            GetReviewSummaryTool(steam_client=steam_client),
        ]
        agent = LlamaAgent(tools=tools)
    else:
        logger.warning("No LLM key configured. Sending the plain deal list instead of a digest.")

    monitor = WishlistMonitor(
        steam_client=steam_client,
        notifier=notifier,
        steam_id=steam_id,
        agent=agent,
    )

    result = monitor.check_once()
    logger.info(f"Result: {result}")

    # A quiet day is a success; a delivery failure must not look like one, or a
    # scheduled run stays green while no message ever arrives.
    if result == "sent":
        return 0
    if result in ("no_deals", "no_wishlist"):
        return 0

    logger.critical(f"Run finished without sending a digest ({result}).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
