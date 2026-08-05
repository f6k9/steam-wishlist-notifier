import os
import time
import threading
import requests
import urllib3
from services.app_logger import get_logger

logger = get_logger(__name__)

# CheapShark rejects requests without a descriptive User-Agent, so every call
# must identify this client or the API returns an error payload instead of data.
DEFAULT_USER_AGENT = os.environ.get(
    "CHEAPSHARK_USER_AGENT",
    "SteamWishlistNotifier/1.0 (https://github.com/f6k9/steam-wishlist-notifier)"
)


# A wishlist refresh fans out over many app IDs at once; without pacing, CheapShark
# answers HTTP 429 and the price history silently degrades. Shared across instances
# and threads so the whole process respects one request budget.
_REQUEST_INTERVAL = float(os.environ.get("CHEAPSHARK_REQUEST_INTERVAL", "0.4"))
_rate_lock = threading.Lock()
_last_request_at = 0.0


class CheapSharkClient:
    MAX_RETRIES = 3

    def __init__(self, user_agent=None):
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        self.headers = {"User-Agent": user_agent or DEFAULT_USER_AGENT}

    @staticmethod
    def _throttle():
        """Spaces outgoing requests by at least _REQUEST_INTERVAL seconds."""
        global _last_request_at
        with _rate_lock:
            wait = _REQUEST_INTERVAL - (time.monotonic() - _last_request_at)
            if wait > 0:
                time.sleep(wait)
            _last_request_at = time.monotonic()

    def _get(self, url, context):
        """Performs a rate-limited CheapShark GET, surfacing API errors in the log."""
        for attempt in range(self.MAX_RETRIES):
            self._throttle()
            try:
                r = requests.get(url, headers=self.headers, verify=False, timeout=10)

                if r.status_code == 429:
                    # Back off progressively; the block is temporary.
                    backoff = 2 ** attempt
                    logger.warning(
                        f"CheapShark {context}: rate limited, retrying in {backoff}s "
                        f"(attempt {attempt + 1}/{self.MAX_RETRIES})"
                    )
                    time.sleep(backoff)
                    continue

                if r.status_code != 200:
                    logger.warning(f"CheapShark {context}: HTTP {r.status_code} - {r.text[:200]}")
                    return None

                data = r.json()
                # The API answers 200 with an {"error": ...} body for rejected requests.
                if isinstance(data, dict) and data.get("error"):
                    logger.warning(f"CheapShark {context}: API error - {data['error']}")
                    return None
                return data

            except Exception as e:
                logger.warning(f"CheapShark {context}: request failed - {e}")
                return None

        logger.warning(f"CheapShark {context}: giving up after {self.MAX_RETRIES} rate-limited attempts.")
        return None

    def search_game(self, title):
        """Searches CheapShark for a game by title to get its Steam App ID and external name."""
        url = f"https://www.cheapshark.com/api/1.0/games?title={requests.utils.quote(title)}"
        return self._get(url, f"search '{title}'") or []

    def get_game_deals(self, steam_appid):
        """Retrieves deals for a given Steam App ID to get the CheapShark gameID.

        Uses onSale=0 so games that are not currently discounted still resolve —
        otherwise their price history could never be looked up.
        """
        url = f"https://www.cheapshark.com/api/1.0/deals?steamAppID={steam_appid}&onSale=0"
        return self._get(url, f"deals for App ID {steam_appid}") or []

    def get_game_rating(self, steam_appid):
        """Returns (rating_percent_str, rating_text, rating_count) for a Steam app.
        Uses onSale=0 so it returns data even when the game is not currently discounted.
        Returns ('N/A', 'N/A', '0') on failure.
        """
        url = f"https://www.cheapshark.com/api/1.0/deals?steamAppID={steam_appid}&onSale=0&storeID=1"
        deals = self._get(url, f"rating for App ID {steam_appid}")
        if deals:
            d = deals[0]
            rp = d.get("steamRatingPercent", "")
            return (
                f"{rp}%" if rp else "N/A",
                d.get("steamRatingText", "N/A") or "N/A",
                d.get("steamRatingCount", "0") or "0",
            )
        return ("N/A", "N/A", "0")

    def get_game_details_by_id(self, cheapshark_game_id):
        """Retrieves details of a game (including cheapestPriceEver in USD) by CheapShark gameID."""
        url = f"https://www.cheapshark.com/api/1.0/games?id={cheapshark_game_id}"
        return self._get(url, f"game details for game ID {cheapshark_game_id}") or {}
