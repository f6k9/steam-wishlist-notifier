import requests
import urllib3

class CheapSharkClient:
    def __init__(self):
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def search_game(self, title):
        """Searches CheapShark for a game by title to get its Steam App ID and external name."""
        try:
            url = f"https://www.cheapshark.com/api/1.0/games?title={requests.utils.quote(title)}"
            r = requests.get(url, verify=False, timeout=10)
            if r.status_code == 200:
                return r.json()
        except Exception as e:
            print(f"CheapSharkClient: search error for '{title}': {e}")
        return []

    def get_game_deals(self, steam_appid):
        """Retrieves active deals for a given Steam App ID to get the CheapShark gameID."""
        try:
            url = f"https://www.cheapshark.com/api/1.0/deals?steamAppID={steam_appid}"
            r = requests.get(url, verify=False, timeout=10)
            if r.status_code == 200:
                return r.json()
        except Exception as e:
            print(f"CheapSharkClient: deals fetch error for App ID {steam_appid}: {e}")
        return []

    def get_game_rating(self, steam_appid):
        """Returns (rating_percent_str, rating_text, rating_count) for a Steam app.
        Uses onSale=0 so it returns data even when the game is not currently discounted.
        Returns ('N/A', 'N/A', '0') on failure.
        """
        try:
            url = f"https://www.cheapshark.com/api/1.0/deals?steamAppID={steam_appid}&onSale=0&storeID=1"
            r = requests.get(url, verify=False, timeout=10)
            if r.status_code == 200:
                deals = r.json()
                if deals:
                    d = deals[0]
                    rp = d.get("steamRatingPercent", "")
                    return (
                        f"{rp}%" if rp else "N/A",
                        d.get("steamRatingText", "N/A") or "N/A",
                        d.get("steamRatingCount", "0") or "0",
                    )
        except Exception as e:
            print(f"CheapSharkClient: rating fetch error for App ID {steam_appid}: {e}")
        return ("N/A", "N/A", "0")

    def get_game_details_by_id(self, cheapshark_game_id):
        """Retrieves details of a game (including cheapestPriceEver in USD) by CheapShark gameID."""
        try:
            url = f"https://www.cheapshark.com/api/1.0/games?id={cheapshark_game_id}"
            r = requests.get(url, verify=False, timeout=10)
            if r.status_code == 200:
                return r.json()
        except Exception as e:
            print(f"CheapSharkClient: game details fetch error for game ID {cheapshark_game_id}: {e}")
        return {}
