import time
import threading
from services.app_logger import get_logger
from services.config import get_settings

logger = get_logger(__name__)


class WishlistMonitor:
    def __init__(self, steam_client, notifier, steam_id=None, agent=None, max_listed_deals=None):
        settings = get_settings()
        self.steam_client = steam_client
        self.notifier = notifier
        self.steam_id = steam_id or settings.steam_id
        self.agent = agent
        self.lock = threading.Lock()
        # How many games the digest describes in full. The rest are summarised
        # in one trailing line, since both channels cap message length.
        self.max_listed_deals = (
            max_listed_deals if max_listed_deals is not None else settings.digest_max_deals
        )

    def start_background_check(self):
        """Launches the daily checking loop on a separate daemon thread."""
        threading.Thread(target=self.run_daily_loop, daemon=True).start()
        logger.info("Launched background check thread.")

    def build_sale_items(self, items):
        """Formats discounted wishlist entries into message blocks.

        Returns (blocks, remaining) where `remaining` counts the deals beyond
        max_listed_deals. The overflow note is deliberately not part of the
        blocks: it is appended after the digest is written, because the model
        tends to drop or reword a line that looks like a closing sentence.
        """
        sale_items = []
        for item in items:
            if item.get("discount_pct", 0) <= 0:
                continue

            appid = item.get("appid")
            game_name = item.get("name", f"Game ID {appid}")
            game_url = f"https://store.steampowered.com/app/{appid}"

            current_val = self.steam_client.format_price_sar(item.get("current_price"))
            normal_val = self.steam_client.format_price_sar(item.get("normal_price"))
            lowest_val = self.steam_client.format_price_sar(item.get("lowest_price_ever"))

            sale_items.append(
                f"{game_name} is {item.get('discount_pct')}% OFF!\n"
                f"Current Price: {current_val}\n"
                f"Normal Price: {normal_val}\n"
                f"All-Time Low: {lowest_val}\n"
                f"Link: {game_url}"
            )

        remaining = max(0, len(sale_items) - self.max_listed_deals)
        return sale_items[:self.max_listed_deals], remaining

    def check_once(self):
        """Runs a single wishlist check and sends the digest if anything is on sale.

        Returns one of 'sent', 'no_steam_id', 'no_wishlist', 'no_deals' or
        'send_failed'. Kept separate from the loop so scheduled runners (cron,
        GitHub Actions) can invoke one pass, report accurately, and exit.
        """
        if not self.steam_id:
            logger.warning("STEAM_ID not set. Skipping check.")
            return "no_steam_id"

        logger.info("Checking Steam wishlist...")
        items = self.steam_client.get_wishlist(self.steam_id)
        if not items:
            logger.warning("Could not retrieve wishlist or wishlist is empty/private.")
            return "no_wishlist"

        logger.info(f"Wishlist returned {len(items)} items.")
        sale_items, remaining = self.build_sale_items(items)
        if not sale_items:
            logger.info("No games are on sale today.")
            return "no_deals"

        logger.info(f"Reporting {len(sale_items)} deals in full, {remaining} summarised.")
        if self.agent:
            logger.info("Generating proactive daily digest using LlamaAgent...")
            alert_message = self.agent.generate_proactive_digest(sale_items)
        else:
            alert_message = "Steam Wishlist Live Sale Alert!\n\n" + "\n\n".join(sale_items)

        if remaining:
            alert_message += (
                f"\n\n...and {remaining} more {'deal' if remaining == 1 else 'deals'} "
                "on your wishlist."
            )

        if self.notifier.check_and_send_daily_alert(alert_message):
            return "sent"

        logger.error("Deals were found but no channel accepted the message.")
        return "send_failed"

    def run_daily_loop(self):
        """Background loop that checks the wishlist and sends a deal summary once every 24 hours."""
        logger.info("Steam wishlist daily check loop has started.")
        while True:
            try:
                self.check_once()
            except Exception as e:
                logger.exception(f"Error in daily loop: {e}")

            logger.info("Sleeping for 24 hours until next check.")
            time.sleep(86400)
