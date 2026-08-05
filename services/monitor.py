import time
import threading
from services.app_logger import get_logger

logger = get_logger(__name__)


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

    def run_daily_loop(self):
        """Background loop that checks the wishlist and sends a deal summary once every 24 hours."""
        logger.info("Steam wishlist daily check loop has started.")
        while True:
            try:
                if not self.steam_id:
                    logger.warning("STEAM_ID not set. Skipping check.")
                else:
                    logger.info("Checking Steam wishlist...")
                    items = self.steam_client.get_wishlist(self.steam_id)
                    if not items:
                        logger.warning("Could not retrieve wishlist or wishlist is empty/private.")
                    else:
                        sale_items = []
                        for item in items:
                            appid = item.get("appid")
                            discount_pct = item.get("discount_pct", 0)

                            if discount_pct > 0:
                                game_name = item.get("name", f"Game ID {appid}")
                                game_url = f"https://store.steampowered.com/app/{appid}"

                                current_val = self.steam_client.format_price_sar(item.get("current_price"))
                                normal_val = self.steam_client.format_price_sar(item.get("normal_price"))
                                lowest_val = self.steam_client.format_price_sar(item.get("lowest_price_ever"))

                                msg = (
                                    f"{game_name} is {discount_pct}% OFF!\n"
                                    f"Current Price: {current_val}\n"
                                    f"Normal Price: {normal_val}\n"
                                    f"All-Time Low: {lowest_val}\n"
                                    f"Link: {game_url}"
                                )
                                sale_items.append(msg)

                        if len(sale_items) > 5:
                            extra = len(sale_items) - 5
                            sale_items = sale_items[:5]
                            sale_items.append(
                                f"...and {extra} more {'deal' if extra == 1 else 'deals'} on your wishlist."
                            )

                        if sale_items:
                            if self.agent:
                                logger.info("Generating proactive daily digest using LlamaAgent...")
                                alert_message = self.agent.generate_proactive_digest(sale_items)
                            else:
                                alert_message = "Steam Wishlist Live Sale Alert!\n\n" + "\n\n".join(sale_items)

                            self.notifier.check_and_send_daily_alert(alert_message)
                        else:
                            logger.info("No games are on sale today.")
            except Exception as e:
                logger.exception(f"Error in daily loop: {e}")

            logger.info("Sleeping for 24 hours until next check.")
            time.sleep(86400)
