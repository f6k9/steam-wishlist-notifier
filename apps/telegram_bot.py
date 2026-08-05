import sys
import os
import time

# Ensure the project root is on sys.path so 'services' is importable
# regardless of which directory the bot is launched from.
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import requests

from services.env import load_env

load_env()

from services import db
from services.config import get_settings
from services.steam_client import SteamClient
from services.notifier import TelegramNotifier
from services.llama_agent import LlamaAgent
from services.app_logger import get_logger
from services.tools import (
    WishlistTool,
    GameDetailsTool,
    CompareToHistoricalLowTool,
    FindSimilarGamesTool,
    CheckBundleAvailabilityTool,
    GetReviewSummaryTool
)

logger = get_logger(__name__)

# Telegram renders legacy Markdown: *bold*, _italic_, `code`. It has no headings
# and no '**' bold, so the model is steered away from generic Markdown habits.
TELEGRAM_STYLE_RULES = (
    "TELEGRAM FORMATTING RULES (follow exactly):\n"
    "- Never write a paragraph longer than two sentences. Break information into short lines.\n"
    "- When mentioning one or more games, put each game on its own block in this shape:\n"
    "  *Game Name* - 75% off\n"
    "  39.75 SR (was 159.00 SR)\n"
    "  <one short sentence of why it matters>\n"
    "  https://store.steampowered.com/app/<appid>\n"
    "- Every game's store link belongs INSIDE that game's own block, on the last line of\n"
    "  the block, directly under its description. Each link must sit next to the game it\n"
    "  refers to.\n"
    "- NEVER collect links together at the end of the message, and never output a link\n"
    "  without the game name immediately above it.\n"
    "- Separate blocks with a blank line.\n"
    "- Use single asterisks for bold (*like this*). Never use ** or ## or markdown headings or tables.\n"
    "- Lead with a one-line answer before the blocks, and never end with a follow-up question."
)

HELP_TEXT = (
    "*Steam Wishlist Assistant*\n\n"
    "Just send me a message and I'll answer using your wishlist data.\n\n"
    "Commands:\n"
    "/deals - show what's currently discounted\n"
    "/reset - clear our conversation history\n"
    "/help - show this message\n\n"
    "Try: _what's the best deal right now?_"
)


class TelegramBot:
    """Long-polling Telegram bot that routes messages to the conversational agent.

    Uses the Bot API over plain HTTP so no additional dependency is required, in
    keeping with the rest of the services layer.
    """

    def __init__(self, bot_token=None, steam_id=None, poll_timeout=30):
        settings = get_settings()
        self.bot_token = bot_token or settings.telegram_bot_token
        self.steam_id = steam_id or settings.steam_id
        self.poll_timeout = poll_timeout
        self.offset = None

        self.steam_client = SteamClient()
        self.notifier = TelegramNotifier(bot_token=self.bot_token)

        # Same tool set as the WhatsApp and dashboard entry points.
        tools = [
            WishlistTool(steam_client=self.steam_client, default_steam_id=self.steam_id),
            GameDetailsTool(steam_client=self.steam_client),
            CompareToHistoricalLowTool(steam_client=self.steam_client),
            FindSimilarGamesTool(steam_client=self.steam_client, default_steam_id=self.steam_id),
            CheckBundleAvailabilityTool(steam_client=self.steam_client),
            GetReviewSummaryTool(steam_client=self.steam_client)
        ]
        self.agent = LlamaAgent(tools=tools, style_rules=TELEGRAM_STYLE_RULES)

    @property
    def api_url(self):
        return f"https://api.telegram.org/bot{self.bot_token}"

    def send_typing(self, chat_id):
        """Shows the 'typing...' indicator while the agent works — tool calls take seconds."""
        try:
            requests.post(
                f"{self.api_url}/sendChatAction",
                json={"chat_id": chat_id, "action": "typing"},
                timeout=10
            )
        except Exception:
            pass

    def get_updates(self):
        """Fetches new updates via long polling. Returns a list of update dicts."""
        params = {"timeout": self.poll_timeout}
        if self.offset is not None:
            params["offset"] = self.offset
        try:
            r = requests.get(
                f"{self.api_url}/getUpdates",
                params=params,
                timeout=self.poll_timeout + 15
            )
            r.raise_for_status()
            return r.json().get("result", [])
        except Exception as e:
            logger.error(f"Failed to fetch Telegram updates: {e}")
            time.sleep(5)
            return []

    def handle_command(self, command, chat_id, user_key):
        """Handles slash commands. Returns True when the message was a command."""
        command = command.split("@")[0].lower()

        if command in ("/start", "/help"):
            self.notifier.send_message(HELP_TEXT, recipient=chat_id)
            return True

        if command == "/reset":
            try:
                db.clear_chat_history(user_key)
                self.notifier.send_message("Conversation history cleared.", recipient=chat_id)
            except Exception as e:
                logger.error(f"Failed to clear chat history for '{user_key}': {e}")
                self.notifier.send_message("Couldn't clear the history, sorry.", recipient=chat_id)
            return True

        if command == "/deals":
            # Routed through the agent so the reply is formatted like every other answer.
            reply = self.agent.ask(
                "List every game currently discounted on my wishlist.",
                user_id=user_key
            )
            self.notifier.send_message(reply, recipient=chat_id)
            return True

        return False

    def handle_message(self, message):
        chat_id = message.get("chat", {}).get("id")
        text = (message.get("text") or "").strip()
        if not chat_id or not text:
            return

        # Chat history is keyed per Telegram chat, mirroring the WhatsApp 'From' key.
        user_key = f"telegram:{chat_id}"
        logger.info(f"Telegram message from chat {chat_id}: '{text}'")

        if text.startswith("/") and self.handle_command(text, chat_id, user_key):
            return

        self.send_typing(chat_id)
        try:
            reply = self.agent.ask(text, user_id=user_key)
        except Exception as e:
            logger.exception(f"Agent failed for chat {chat_id}: {e}")
            reply = "Something went wrong while looking that up. Try again in a moment."

        self.notifier.send_message(reply or "I couldn't come up with an answer.", recipient=chat_id)

    def run(self):
        if not self.bot_token:
            logger.critical("TELEGRAM_BOT_TOKEN is not configured. Telegram bot will not start.")
            return

        logger.info("Telegram bot started. Polling for updates...")
        while True:
            for update in self.get_updates():
                self.offset = update.get("update_id", 0) + 1
                message = update.get("message") or update.get("edited_message")
                if message:
                    try:
                        self.handle_message(message)
                    except Exception as e:
                        logger.exception(f"Error handling Telegram update: {e}")


if __name__ == "__main__":
    db.init_db()
    TelegramBot().run()
