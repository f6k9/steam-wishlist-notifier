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
from services.config import get_settings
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


def build_notifier(settings):
    """Assembles every channel that is fully configured."""
    channels = []

    if settings.whatsapp_configured:
        channels.append(WhatsAppNotifier())
    if settings.telegram_configured:
        channels.append(TelegramNotifier())

    return CompositeNotifier(channels), len(channels)


def main():
    settings = get_settings()
    logger.info(f"Configuration: {settings.describe()}")

    # Validate everything up front: on a scheduled runner this log is the only
    # way to tell a missing secret from a genuine delivery failure.
    problems = settings.problems()
    for problem in problems:
        logger.error(problem)
    if any(p.startswith(("STEAM_ID", "No notification")) for p in problems):
        return 1

    db.init_db()

    steam_id = settings.steam_id
    notifier, _ = build_notifier(settings)
    steam_client = SteamClient()

    agent = None
    if settings.llm_configured:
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
