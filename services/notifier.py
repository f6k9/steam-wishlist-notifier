import os
import time
import json
from abc import ABC, abstractmethod
from twilio.rest import Client
from services.app_logger import get_logger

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
        self.account_sid = account_sid or os.environ.get("TWILIO_ACCOUNT_SID")
        self.auth_token = auth_token or os.environ.get("TWILIO_AUTH_TOKEN")
        self.from_number = from_number or os.environ.get("FROM_WHATSAPP")
        self.to_number = to_number or os.environ.get("TO_WHATSAPP")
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
        now = time.time()
        last_sent_time = 0
        
        if os.path.exists(self.last_sent_file):
            try:
                with open(self.last_sent_file, "r") as f:
                    last_sent_time = json.load(f).get("last_sent", 0)
            except Exception:
                pass
                
        if now - last_sent_time >= 86400:
            logger.info("Deals found. Sending WhatsApp notification...")
            success = self.send_message(alert_message)
            if success:
                try:
                    with open(self.last_sent_file, "w") as f:
                        json.dump({"last_sent": now}, f)
                except Exception as ex:
                    logger.warning(f"Failed to write last_sent.json: {ex}")
            return success
        else:
            hours_remaining = (86400 - (now - last_sent_time)) / 3600
            logger.info(f"Alert skipped — last message sent recently. Next allowed in {hours_remaining:.1f} hours.")
            return False
