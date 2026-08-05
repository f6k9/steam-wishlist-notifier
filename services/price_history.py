import re
import threading
from services.cheapshark_client import CheapSharkClient
from services import db
from services.app_logger import get_logger

logger = get_logger(__name__)


class PriceHistoryManager:
    def __init__(self, cheapshark_client=None):
        self.lock = threading.Lock()
        self.cheapshark_client = cheapshark_client or CheapSharkClient()

    @staticmethod
    def _parse_price(price_str):
        """Extracts the numeric value from a price string, or None if there isn't one."""
        if not price_str:
            return None
        match = re.findall(r"[-+]?\d*\.\d+|\d+", str(price_str).replace(",", ""))
        if not match:
            return None
        try:
            value = float(match[0])
            return value if value > 0 else None
        except ValueError:
            return None

    def get_historical_low(self, appid, current_price_str, normal_price_str=None):
        """Tracks and retrieves the lowest seen price for a game appid.

        Reads/writes from SQLite via db module. Bootstraps from CheapShark on
        first encounter.
        """
        if not current_price_str:
            return "N/A"
        try:
            price_match = re.findall(r"[-+]?\d*\.\d+|\d+", current_price_str.replace(",", ""))
            if not price_match:
                return current_price_str
            current_val = float(price_match[0])

            # 1. Read existing low from DB
            saved_low_str = db.get_price_low(appid)

            # 2. If nothing stored yet, bootstrap from CheapShark
            if not saved_low_str:
                logger.info(f"Bootstrapping historical low for app ID {appid} from CheapShark...")
                try:
                    deals = self.cheapshark_client.get_game_deals(appid)
                    if deals:
                        game_id = deals[0].get("gameID")
                        steam_deal = next((d for d in deals if d.get("storeID") == "1"), deals[0])
                        normal_usd = float(steam_deal.get("normalPrice", 59.99))

                        if game_id and normal_usd > 0:
                            cheapest_info = self.cheapshark_client.get_game_details_by_id(game_id)
                            cheap_usd = float(
                                cheapest_info.get("cheapestPriceEver", {}).get("price", 0)
                            )
                            if cheap_usd > 0:
                                # CheapShark reports US pricing. Steam's regional (SA)
                                # price is not a straight FX conversion, so scale the
                                # historical discount by the local full price when we
                                # know it; fall back to the pegged 3.75 SAR/USD rate.
                                normal_sar = self._parse_price(normal_price_str)
                                if normal_sar:
                                    lowest_val_sar = (cheap_usd / normal_usd) * normal_sar
                                else:
                                    lowest_val_sar = cheap_usd * 3.75
                                saved_low_str = f"{lowest_val_sar:.2f} SR"
                except Exception as ex:
                    logger.warning(f"Failed to bootstrap historical low for app {appid}: {ex}")

                # Fall back to current price if bootstrap failed
                if not saved_low_str:
                    saved_low_str = current_price_str
                else:
                    # Ensure bootstrapped value isn't higher than current (regional pricing edge-case)
                    try:
                        b_match = re.findall(r"[-+]?\d*\.\d+|\d+", saved_low_str.replace(",", ""))
                        if b_match and current_val < float(b_match[0]):
                            saved_low_str = current_price_str
                    except Exception:
                        pass

            # 3. Compare current price with stored low and update if lower
            existing_low = db.get_price_low(appid)
            if not existing_low:
                db.set_price_low(appid, saved_low_str)
            else:
                e_match = re.findall(r"[-+]?\d*\.\d+|\d+", existing_low.replace(",", ""))
                if e_match and current_val < float(e_match[0]):
                    db.set_price_low(appid, current_price_str)
                    saved_low_str = current_price_str
                else:
                    saved_low_str = existing_low

            return saved_low_str

        except Exception as e:
            logger.error(f"Error tracking price history for {appid}: {e}")
            return current_price_str
