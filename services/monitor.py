import time
import threading
from services.app_logger import get_logger

logger = get_logger(__name__)

MAX_LISTED_DEALS = 5


class WishlistMonitor:
    def __init__(self, steam_client, notifier, steam_id=None, agent=None):
        self.steam_client = steam_client
        self.notifier = notifier
        self.steam_id = steam_id
        self.agent = agent
        self.lock = threading.Lock()

    def start_background_check(self):
        """Launches the daily checking loop on a separate daemon thread."""
        threading.Thread(target=self.run_daily_loop, daemon=True).start()
        logger.info("Launched background check thread.")

    def build_sale_items(self, items):
        """Formats the discounted entries of a wishlist into message blocks."""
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

        if len(sale_items) > MAX_LISTED_DEALS:
            extra = len(sale_items) - MAX_LISTED_DEALS
            sale_items = sale_items[:MAX_LISTED_DEALS]
            sale_items.append(
                f"...and {extra} more {'deal' if extra == 1 else 'deals'} on your wishlist."
            )

        return sale_items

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
        sale_items = self.build_sale_items(items)
        if not sale_items:
            logger.info("No games are on sale today.")
            return "no_deals"

        logger.info(f"{len(sale_items)} deal blocks to report.")
        if self.agent:
            logger.info("Generating proactive daily digest using LlamaAgent...")
            alert_message = self.agent.generate_proactive_digest(sale_items)
        else:
            alert_message = "Steam Wishlist Live Sale Alert!\n\n" + "\n\n".join(sale_items)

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
