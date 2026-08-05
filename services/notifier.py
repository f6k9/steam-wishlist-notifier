import os
import re
import time
import json
import requests
from abc import ABC, abstractmethod
from twilio.rest import Client
from services.app_logger import get_logger
from services.config import get_settings

logger = get_logger(__name__)

class BaseNotifier(ABC):
    """Abstract base class for notification channels. Implement this to add Email, Telegram, Slack, etc."""
    
    @abstractmethod
    def send_message(self, text, recipient=None) -> bool:
        """Sends a notification message. Returns True on success."""
        pass

    @abstractmethod
    def check_and_send_daily_alert(self, alert_message) -> bool:
        """Rate-limited alert: only sends once per 24 hours. Returns True if sent."""
        pass


class WhatsAppNotifier(BaseNotifier):
    def __init__(self, account_sid=None, auth_token=None, from_number=None, to_number=None, last_sent_file="last_sent.json"):
        settings = get_settings()
        self.account_sid = account_sid or settings.twilio_account_sid
        self.auth_token = auth_token or settings.twilio_auth_token
        self.from_number = from_number or settings.from_whatsapp
        self.to_number = to_number or settings.to_whatsapp
        self.last_sent_file = last_sent_file

    def send_message(self, text, recipient=None):
        """Sends a WhatsApp message via Twilio."""
        target_number = recipient or self.to_number
        if not target_number:
            logger.error("No recipient phone number configured or provided.")
            return False
        if not self.account_sid or not self.auth_token or not self.from_number:
            logger.error("Twilio credentials are not configured.")
            return False

        client = Client(self.account_sid, self.auth_token)
        try:
            message = client.messages.create(
                from_=self.from_number,
                body=text,
                to=target_number
            )
            logger.info(f"Message sent successfully to {target_number}. SID: {message.sid}")
            return True
        except Exception as e:
            logger.error(f"Error sending WhatsApp message to {target_number}: {e}")
            return False

    def check_and_send_daily_alert(self, alert_message):
        """Checks last_sent.json to prevent duplicate notifications within 24 hours.
        Returns True if sent, False if skipped.
        """
        return _send_if_due(self, alert_message, "WhatsApp")


class TelegramNotifier(BaseNotifier):
    """Sends notifications through the Telegram Bot API (HTTP, no extra dependency)."""

    MAX_MESSAGE_LEN = 4096

    def __init__(self, bot_token=None, chat_id=None, last_sent_file="last_sent_telegram.json"):
        settings = get_settings()
        self.bot_token = bot_token or settings.telegram_bot_token
        self.chat_id = chat_id or settings.telegram_chat_id
        self.last_sent_file = last_sent_file

    @property
    def api_url(self):
        return f"https://api.telegram.org/bot{self.bot_token}"

    @staticmethod
    def to_telegram_markdown(text):
        """Converts common LLM Markdown habits into Telegram's legacy Markdown dialect.

        Telegram rejects the whole message when an entity is left open, so the
        result is only allowed to keep formatting it can prove is balanced.
        """
        # Bullet markers must go first: a leading '* ' is not bold, but it makes
        # the asterisk count odd and takes the rest of the message down with it.
        text = re.sub(r"^\s{0,4}[*+-]\s+", "", text, flags=re.MULTILINE)

        # '**bold**' and '### Heading' are not Telegram Markdown; they would render
        # as literal characters. Downgrade them to the supported '*bold*'.
        text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text, flags=re.DOTALL)
        text = re.sub(r"^\s{0,3}#{1,6}\s*(.+?)\s*$", r"*\1*", text, flags=re.MULTILINE)

        # Collapse runs of blank lines so replies stay compact on a phone screen.
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()

        # Any stray '*' or '_' left unpaired would break parsing for the entire
        # message, so drop that style rather than lose the send.
        for marker in ("*", "_"):
            if text.count(marker) % 2:
                text = text.replace(marker, "")

        return text

    def send_message(self, text, recipient=None):
        """Sends a Telegram message, splitting anything over Telegram's 4096-char limit."""
        text = self.to_telegram_markdown(text)
        target_chat = recipient or self.chat_id
        if not self.bot_token:
            logger.error("TELEGRAM_BOT_TOKEN is not configured.")
            return False
        if not target_chat:
            logger.error("No Telegram chat ID configured or provided.")
            return False

        chunks = [
            text[i:i + self.MAX_MESSAGE_LEN]
            for i in range(0, len(text) or 1, self.MAX_MESSAGE_LEN)
        ] or [text]

        for chunk in chunks:
            payload = {
                "chat_id": str(target_chat),
                "text": chunk,
                "parse_mode": "Markdown",
                # Deal lists carry many links; a preview card for the first one
                # would dwarf the message itself.
                "disable_web_page_preview": True,
            }
            try:
                r = requests.post(f"{self.api_url}/sendMessage", json=payload, timeout=15)
                if r.status_code == 400:
                    # The agent's Markdown is not always valid Telegram Markdown —
                    # retry once as plain text rather than dropping the alert.
                    logger.warning(f"Telegram rejected Markdown ({r.text}). Retrying as plain text.")
                    payload.pop("parse_mode")
                    r = requests.post(f"{self.api_url}/sendMessage", json=payload, timeout=15)
                r.raise_for_status()
            except Exception as e:
                logger.error(f"Error sending Telegram message to chat {target_chat}: {e}")
                return False

        logger.info(f"Telegram message sent successfully to chat {target_chat}.")
        return True

    def check_and_send_daily_alert(self, alert_message):
        """Rate-limited daily alert, tracked separately from the WhatsApp channel."""
        return _send_if_due(self, alert_message, "Telegram")


class CompositeNotifier(BaseNotifier):
    """Fans a notification out to every configured channel (WhatsApp, Telegram, ...).

    Each child keeps its own 24-hour rate-limit state, so adding or removing a
    channel never suppresses the others.
    """

    def __init__(self, notifiers=None):
        self.notifiers = [n for n in (notifiers or []) if n is not None]

    def send_message(self, text, recipient=None):
        results = [n.send_message(text, recipient=recipient) for n in self.notifiers]
        return any(results)

    def check_and_send_daily_alert(self, alert_message):
        results = []
        for notifier in self.notifiers:
            channel = type(notifier).__name__
            try:
                ok = notifier.check_and_send_daily_alert(alert_message)
            except Exception as e:
                logger.error(f"{channel} raised while sending: {e}")
                ok = False
            logger.info(f"{channel}: {'sent' if ok else 'not sent'}")
            results.append(ok)
        return any(results)


def _send_if_due(notifier, alert_message, channel_name):
    """Shared 24-hour gate: sends only if the channel's last send was over a day ago."""
    now = time.time()
    last_sent_time = 0

    if os.path.exists(notifier.last_sent_file):
        try:
            with open(notifier.last_sent_file, "r") as f:
                last_sent_time = json.load(f).get("last_sent", 0)
        except Exception:
            pass

    if now - last_sent_time >= 86400:
        logger.info(f"Deals found. Sending {channel_name} notification...")
        success = notifier.send_message(alert_message)
        if success:
            try:
                with open(notifier.last_sent_file, "w") as f:
                    json.dump({"last_sent": now}, f)
            except Exception as ex:
                logger.warning(f"Failed to write {notifier.last_sent_file}: {ex}")
        return success

    hours_remaining = (86400 - (now - last_sent_time)) / 3600
    logger.info(
        f"{channel_name} alert skipped — last message sent recently. "
        f"Next allowed in {hours_remaining:.1f} hours."
    )
    return False
