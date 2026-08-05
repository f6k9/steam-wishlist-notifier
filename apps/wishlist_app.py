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

class WishlistApp:
    def __init__(self):
        self.app = FastAPI()
        self.steam_id = os.environ.get("STEAM_ID")

        # Instantiate core services (shared across monitor and agent)
        self.steam_client = SteamClient()

        # WhatsApp replies stay on the Twilio notifier; the daily digest fans out
        # to every channel that is configured.
        self.notifier = WhatsAppNotifier()
        digest_channels = [self.notifier]
        if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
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


# Export module-level constants for imports in dashboard_app.py
STEAM_ID = os.environ.get("STEAM_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")

# Create global instance for uvicorn runner
wishlist_app = WishlistApp()
app = wishlist_app.app

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))

    missing_vars = []
    if not STEAM_ID: missing_vars.append("STEAM_ID")
    if not TWILIO_ACCOUNT_SID: missing_vars.append("TWILIO_ACCOUNT_SID")
    if not os.environ.get("TWILIO_AUTH_TOKEN"): missing_vars.append("TWILIO_AUTH_TOKEN")
    if not os.environ.get("FROM_WHATSAPP"): missing_vars.append("FROM_WHATSAPP")
    if not os.environ.get("TO_WHATSAPP"): missing_vars.append("TO_WHATSAPP")
    if not GROQ_API_KEY: missing_vars.append("GROQ_API_KEY")

    if missing_vars:
        print(f"WARNING: The following environment variables are missing: {', '.join(missing_vars)}")
        print("Please check your .env file or configuration.")

    print(f"Starting server on port {port}...")
    uvicorn.run("apps.wishlist_app:app", host="0.0.0.0", port=port, reload=False)
