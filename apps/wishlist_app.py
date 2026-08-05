import sys
import os

# Ensure the project root is on sys.path so 'services' is importable
# regardless of which directory uvicorn is invoked from.
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import uvicorn
from fastapi import FastAPI, Form, Response
from services.env import load_env

load_env()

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
    GetReviewSummaryTool
)

logger = get_logger(__name__)


class WishlistApp:
    def __init__(self):
        self.app = FastAPI()
        settings = get_settings()
        self.steam_id = settings.steam_id

        # Instantiate core services (shared across monitor and agent)
        self.steam_client = SteamClient()

        # WhatsApp replies stay on the Twilio notifier; the daily digest fans out
        # to every channel that is configured.
        self.notifier = WhatsAppNotifier()
        digest_channels = [self.notifier]
        if settings.telegram_configured:
            digest_channels.append(TelegramNotifier())
        self.digest_notifier = CompositeNotifier(digest_channels)

        # Instantiate tool implementations and inject dependencies
        tools = [
            WishlistTool(steam_client=self.steam_client, default_steam_id=self.steam_id),
            GameDetailsTool(steam_client=self.steam_client),
            CompareToHistoricalLowTool(steam_client=self.steam_client),
            FindSimilarGamesTool(steam_client=self.steam_client, default_steam_id=self.steam_id),
            CheckBundleAvailabilityTool(steam_client=self.steam_client),
            GetReviewSummaryTool(steam_client=self.steam_client)
        ]

        # LlamaAgent receives a tool list — no concrete SteamClient coupling
        self.agent = LlamaAgent(tools=tools)

        # WishlistMonitor manages background scheduling — separate from FastAPI lifecycle
        self.monitor = WishlistMonitor(
            steam_client=self.steam_client,
            notifier=self.digest_notifier,
            steam_id=self.steam_id,
            agent=self.agent
        )

        self.setup_routes()

    def setup_routes(self):
        self.app.on_event("startup")(self.on_startup)
        self.app.post("/whatsapp-webhook")(self.whatsapp_webhook)

    def on_startup(self):
        """Delegates background scheduling to WishlistMonitor on FastAPI startup."""
        self.monitor.start_background_check()
        print("WishlistApp: FastAPI startup complete. Background monitor launched.")

    async def whatsapp_webhook(self, Body: str = Form(...), From: str = Form(...)):
        """Webhook endpoint for Twilio to send incoming WhatsApp messages."""
        print(f"WishlistApp: Received message from '{From}' -> '{Body}'")

        reply_text = self.agent.ask(Body, user_id=From)

        print(f"--- GENERATED REPLY ---\n{reply_text}\n-----------------------")

        self.notifier.send_message(reply_text, recipient=From)

        twiml = "<Response></Response>"
        return Response(content=twiml, media_type="application/xml")


# Module-level constants kept for dashboard_app.py, which imports them.
STEAM_ID = get_settings().steam_id
GROQ_API_KEY = get_settings().llm_api_key
TWILIO_ACCOUNT_SID = get_settings().twilio_account_sid

# Create global instance for uvicorn runner
wishlist_app = WishlistApp()
app = wishlist_app.app

if __name__ == "__main__":
    settings = get_settings()

    for problem in settings.problems():
        logger.warning(problem)
    logger.info(f"Configuration: {settings.describe()}")

    port = int(os.environ.get("PORT", "8000"))
    logger.info(f"Starting server on port {port}...")
    uvicorn.run("apps.wishlist_app:app", host="0.0.0.0", port=port, reload=False)
