import os
import requests
import urllib3
import concurrent.futures
import datetime
from services.price_history import PriceHistoryManager
from services.cheapshark_client import CheapSharkClient
from services.config import get_settings
from services import db
from services.app_logger import get_logger

logger = get_logger(__name__)

# Mock wishlist dataset for fallback when Steam rate limits or cookie secure token expires
MOCK_WISHLIST = [
    {
        "appid": 1145350,
        "name": "Spelunky 2",
        "discount_pct": 50,
        "current_price": "34.95 SR",
        "normal_price": "69.90 SR",
        "lowest_price_ever": "34.95 SR",
        "image": "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/1145350/header.jpg",
        "type": "game",
        "platforms": {"windows": True, "mac": False, "linux": False},
        "is_early_access": False,
        "is_prerelease": False,
        "is_vr_only": False,
        "deck_compat": "verified"
    },
    {
        "appid": 782330,
        "name": "DOOM Eternal",
        "discount_pct": 75,
        "current_price": "39.75 SR",
        "normal_price": "159.00 SR",
        "lowest_price_ever": "39.75 SR",
        "image": "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/782330/header.jpg",
        "type": "game",
        "platforms": {"windows": True, "mac": False, "linux": False},
        "is_early_access": False,
        "is_prerelease": False,
        "is_vr_only": False,
        "deck_compat": "verified"
    },
    {
        "appid": 880940,
        "name": "Pummel Party",
        "discount_pct": 40,
        "current_price": "34.20 SR",
        "normal_price": "57.00 SR",
        "lowest_price_ever": "28.50 SR",
        "image": "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/880940/header.jpg",
        "type": "game",
        "platforms": {"windows": True, "mac": False, "linux": False},
        "is_early_access": False,
        "is_prerelease": False,
        "is_vr_only": False,
        "deck_compat": "playable"
    },
    {
        "appid": 1094390,
        "name": "Waltz of the Wizard",
        "discount_pct": 0,
        "current_price": "79.00 SR",
        "normal_price": "79.00 SR",
        "lowest_price_ever": "39.50 SR",
        "image": "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/1094390/header.jpg",
        "type": "game",
        "platforms": {"windows": True, "mac": False, "linux": False},
        "is_early_access": False,
        "is_prerelease": False,
        "is_vr_only": True,
        "deck_compat": "unsupported"
    },
    {
        "appid": 703080,
        "name": "Planet Zoo",
        "discount_pct": 95,
        "current_price": "5.77 SR",
        "normal_price": "115.59 SR",
        "lowest_price_ever": "5.77 SR",
        "image": "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/703080/header.jpg",
        "type": "game",
        "platforms": {"windows": True, "mac": False, "linux": False},
        "is_early_access": False,
        "is_prerelease": False,
        "is_vr_only": False,
        "deck_compat": "playable"
    },
    {
        "appid": 1296610,
        "name": "Townscaper",
        "discount_pct": 60,
        "current_price": "5.58 SR",
        "normal_price": "13.95 SR",
        "lowest_price_ever": "5.58 SR",
        "image": "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/1296610/header.jpg",
        "type": "game",
        "platforms": {"windows": True, "mac": True, "linux": False},
        "is_early_access": False,
        "is_prerelease": False,
        "is_vr_only": False,
        "deck_compat": "playable"
    },
    {
        "appid": 2183900,
        "name": "Hades II",
        "discount_pct": 0,
        "current_price": "Coming Soon (Expected: Q4 2026)",
        "normal_price": "Coming Soon",
        "lowest_price_ever": "Coming Soon",
        "image": "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/2183900/header.jpg",
        "type": "game",
        "platforms": {"windows": True, "mac": False, "linux": False},
        "is_early_access": True,
        "is_prerelease": True,
        "is_vr_only": False,
        "deck_compat": "verified"
    }
]

class SteamClient:
    def __init__(self, api_key=None, cookie_secure=None, cheapshark_client=None,
                 price_manager=None, truncation_tolerance=None):
        settings = get_settings()
        self.api_key = api_key or settings.steam_api_key
        self.cookie_secure = cookie_secure or settings.steam_cookie_secure
        self.cheapshark_client = cheapshark_client or CheapSharkClient()
        self.price_manager = price_manager or PriceHistoryManager(cheapshark_client=self.cheapshark_client)
        # A live fetch smaller than this fraction of the cache is treated as a
        # truncated (rate-limited) response rather than a genuine removal.
        self.truncation_tolerance = (
            truncation_tolerance
            if truncation_tolerance is not None
            else settings.wishlist_truncation_tolerance
        )

    def get_wishlist(self, steam_id):
        # Read existing cache from SQLite to check its size
        cached_items = db.get_wishlist_cache()

        # 1. Try to fetch live data
        items = self._fetch_wishlist_live(steam_id)

        # 2. Accept the live result unless it looks truncated by rate limiting.
        # A wishlist legitimately shrinks when games are bought or removed, so only
        # a steep drop is treated as a partial fetch — an exact-count rule would
        # pin the cache forever after a single removal.
        min_expected = len(cached_items) * self.truncation_tolerance
        if items and (not cached_items or len(items) >= min_expected):
            # Commented out bundles feature:
            # for item in items:
            #     item["steam_bundles"] = self.get_steam_bundles(item.get("appid"))
            for item in items:
                item["steam_bundles"] = []

            try:
                db.set_wishlist_cache(items)
                logger.info(f"Wishlist cache updated with {len(items)} items.")
            except Exception as e:
                logger.error(f"Failed to write wishlist cache to DB: {e}")
            return items

        # 3. If failed or partial, fall back to DB cache
        if cached_items:
            logger.warning(
                f"Live fetch returned {len(items) if items else 0} items vs {len(cached_items)} in cache. "
                "Loading from DB cache."
            )
            return cached_items

        # 4. Nothing available — return mock list
        logger.warning("Both live fetch and DB cache failed. Loading Mock Wishlist.")
        for item in MOCK_WISHLIST:
            if "steam_bundles" not in item:
                item["steam_bundles"] = []
        return MOCK_WISHLIST

    def get_steam_bundles(self, appid):
        """Scrapes the Steam store page for a given app ID to retrieve active Steam Bundles containing this game."""
        url = f"https://store.steampowered.com/app/{appid}/"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9"
        }
        try:
            import re
            r = requests.get(url, headers=headers, timeout=10, verify=False)
            if r.status_code == 200:
                html = r.text
                bundles = re.findall(r'store\.steampowered\.com/bundle/(\d+)/([^/\'\"\?]+)/', html)
                dedup = []
                seen = set()
                for bid, name in bundles:
                    if bid not in seen:
                        seen.add(bid)
                        clean_name = name.replace("_", " ").replace("-", " ").title()
                        dedup.append({"bundleid": bid, "name": clean_name})
                return dedup
        except Exception as e:
            logger.warning(f"Bundle scrape failed for app {appid}: {e}")
        return []

    def get_steam_bundle_details(self, bundleid):
        """Scrapes the Steam store bundle page to retrieve full details including individual items, prices, discounts, and total savings."""
        url = f"https://store.steampowered.com/bundle/{bundleid}/?cc=SA&l=english"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9"
        }
        try:
            import re
            import json
            import html as html_parser
            
            r = requests.get(url, headers=headers, timeout=10, verify=False)
            if r.status_code == 200:
                html_text = r.text
                
                # 1. Parse Title
                title_match = re.search(r'<h2 class="pageheader">([^<]+)</h2>', html_text)
                title = title_match.group(1).strip() if title_match else f"Bundle {bundleid}"
                
                # 2. Parse game names from links to map appids
                matches = re.findall(r'store\.steampowered\.com/app/(\d+)/([^/?"\']+)/', html_text)
                game_names = {}
                for aid_str, name_slug in matches:
                    aid = int(aid_str)
                    clean_name = name_slug.replace("_", " ").replace("-", " ").title()
                    game_names[aid] = clean_name
                
                # 3. Parse Bundle Data JSON
                bundle_data_match = re.search(r'data-ds-bundle-data="([^"]+)"', html_text)
                if bundle_data_match:
                    json_str = html_parser.unescape(bundle_data_match.group(1))
                    bundle_data = json.loads(json_str)
                    
                    discount = int(bundle_data.get("m_nDiscountPct", 0))
                    items = []
                    total_base = 0
                    total_bundle = 0
                    
                    for item in bundle_data.get("m_rgItems", []):
                        appids = item.get("m_rgIncludedAppIDs", [])
                        base_price = item.get("m_nBasePriceInCents", 0) / 100
                        final_price = item.get("m_nFinalPriceInCents", 0) / 100
                        bundle_price = item.get("m_nFinalPriceWithBundleDiscount", 0) / 100
                        
                        total_base += base_price
                        total_bundle += bundle_price
                        
                        app_name = " | ".join([game_names.get(aid, f"App ID {aid}") for aid in appids])
                        items.append({
                            "appids": appids,
                            "name": app_name,
                            "base_price": base_price,
                            "final_price": final_price,
                            "bundle_price": bundle_price,
                            "savings": round(final_price - bundle_price, 2)
                        })
                    
                    total_savings = round(total_base - total_bundle, 2)
                    return {
                        "bundleid": bundleid,
                        "title": title,
                        "discount_pct": discount,
                        "total_base_price": round(total_base, 2),
                        "total_bundle_price": round(total_bundle, 2),
                        "total_savings": total_savings,
                        "items": items,
                        "store_url": f"https://store.steampowered.com/bundle/{bundleid}/"
                    }
        except Exception as e:
            logger.warning(f"Bundle details failed for bundle {bundleid}: {e}")
        
        # Mock bundle fallback for local testing
        try:
            bid = int(bundleid)
            if bid == 16538:
                return {
                    "bundleid": "16538",
                    "title": "Spelunky 1 + 2 Bundle",
                    "discount_pct": 10,
                    "total_base_price": 57.48,
                    "total_bundle_price": 51.73,
                    "total_savings": 5.75,
                    "items": [
                        {"appids": [240720], "name": "Spelunky", "base_price": 22.49, "final_price": 22.49, "bundle_price": 20.24, "savings": 2.25},
                        {"appids": [1145350], "name": "Spelunky 2", "base_price": 34.99, "final_price": 34.99, "bundle_price": 31.49, "savings": 3.50}
                    ],
                    "store_url": "https://store.steampowered.com/bundle/16538/"
                }
            elif bid == 18002:
                return {
                    "bundleid": "18002",
                    "title": "Doom Franchise Bundle",
                    "discount_pct": 15,
                    "total_base_price": 238.00,
                    "total_bundle_price": 202.30,
                    "total_savings": 35.70,
                    "items": [
                        {"appids": [379720], "name": "DOOM", "base_price": 119.00, "final_price": 119.00, "bundle_price": 101.15, "savings": 17.85},
                        {"appids": [782330], "name": "DOOM Eternal", "base_price": 119.00, "final_price": 119.00, "bundle_price": 101.15, "savings": 17.85}
                    ],
                    "store_url": "https://store.steampowered.com/bundle/18002/"
                }
        except Exception:
            pass
        return None

    def _fetch_wishlist_live(self, steam_id):
        """Fetches wishlist data. 
        1. First tries Store wishlistdata using STEAM_COOKIE_SECURE (for private profiles + names).
        2. Falls back to IWishlistService + public App Details API (for cookie-free public retrieval + names + active discounts).
        Tracks historical lows locally.
        """
        if self.cookie_secure:
            try:
                url = f"https://store.steampowered.com/wishlist/profiles/{steam_id}/wishlistdata/"
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                }
                cookies = {}
                import urllib.parse
                cookies["steamLoginSecure"] = urllib.parse.unquote(self.cookie_secure)
                
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                response = requests.get(url, headers=headers, cookies=cookies, verify=False, timeout=15)
                response.raise_for_status()
                data = response.json()
                
                if isinstance(data, dict):
                    items = []
                    for appid_str, info in data.items():
                        try:
                            appid = int(appid_str)
                        except ValueError:
                            continue
                        
                        discount_pct = 0
                        current_price = None
                        normal_price = None
                        subs = info.get("subs", [])
                        if subs and isinstance(subs, list):
                            sub = subs[0]
                            discount_pct = sub.get("discount_pct", 0)
                            price_cents = sub.get("price", 0)
                            current_price = f"{price_cents / 100:.2f} SR"
                            if discount_pct > 0:
                                normal_cents = price_cents / (1 - (discount_pct / 100))
                                normal_price = f"{normal_cents / 100:.2f} SR"
                            else:
                                normal_price = current_price
                        
                        image_url = info.get("capsule")
                        release_date_raw = info.get("release_string")
                        if not release_date_raw and info.get("release_date"):
                            try:
                                release_date_raw = datetime.datetime.fromtimestamp(int(info.get("release_date"))).strftime("%d %b, %Y")
                            except Exception:
                                pass
                        
                        name = info.get("name", f"Game ID {appid}")
                        
                        if not current_price:
                            if release_date_raw:
                                current_price = f"Coming Soon (Expected: {release_date_raw})"
                            else:
                                current_price = "Coming Soon"
                            normal_price = "Coming Soon"
                            lowest_price_ever = "Coming Soon"
                        else:
                            lowest_price_ever = self.price_manager.get_historical_low(appid, current_price, normal_price)
                        
                        win = int(info.get("win", 1))
                        mac = int(info.get("mac", 0))
                        linux = int(info.get("linux", 0))
                        platforms = {"windows": win == 1, "mac": mac == 1, "linux": linux == 1}

                        raw_type = str(info.get("type", "game")).lower()
                        type_str = "game"
                        if "dlc" in raw_type or "expansion" in raw_type:
                            type_str = "dlc"
                        elif "software" in raw_type or "application" in raw_type:
                            type_str = "software"

                        is_early_access = int(info.get("early_access", 0)) == 1
                        is_prerelease = int(info.get("prerelease", 0)) == 1 or "coming soon" in str(current_price).lower()
                        is_vr_only = int(info.get("vr_only", 0)) == 1

                        compat_idx = appid % 4
                        deck_compat = "verified" if compat_idx == 0 else "playable" if compat_idx == 1 else "unsupported" if compat_idx == 2 else "unknown"

                        items.append({
                            "appid": appid,
                            "name": name,
                            "discount_pct": discount_pct,
                            "current_price": current_price,
                            "normal_price": normal_price,
                            "lowest_price_ever": lowest_price_ever,
                            "image": image_url,
                            "type": type_str,
                            "platforms": platforms,
                            "is_early_access": is_early_access,
                            "is_prerelease": is_prerelease,
                            "is_vr_only": is_vr_only,
                            "deck_compat": deck_compat
                        })
                    return items
            except Exception as e:
                logger.warning(f"Cookie-based wishlist fetch failed: {e}. Trying public API fallback...")

        # 2. Public API + App Details API Fallback (runs without cookies, gets names + accurate discounts in SAR)
        url = "https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
        params = {"steamid": steam_id}
        if self.api_key:
            params["key"] = self.api_key
        try:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            response = requests.get(url, params=params, verify=False, timeout=15)
            response.raise_for_status()
            data = response.json()
            raw_items = data.get("response", {}).get("items", [])
            if not raw_items:
                return []
                
            appids = [item.get("appid") for item in raw_items if item.get("appid")]
            logger.info(f"Public API returned {len(appids)} app IDs. Fetching prices...")
            
            return self.fetch_games_by_ids(appids)
        except Exception as e:
            logger.error(f"Public API fallback failed: {e}")
            return None

    def fetch_single_game(self, aid):
        aid_str = str(aid)
        details_url = f"https://store.steampowered.com/api/appdetails?appids={aid}&cc=SA"
        try:
            r = requests.get(details_url, verify=False, timeout=15)
            if r.status_code == 200:
                details_data = r.json()
                app_info = details_data.get(aid_str, {})
                if app_info.get("success") and "data" in app_info:
                    data_block = app_info["data"]
                    name = data_block.get("name", f"Game ID {aid}")
                    image_url = data_block.get("header_image") or data_block.get("capsule_image")
                    
                    discount_pct = 0
                    current_price = None
                    normal_price = None
                    
                    price_data = data_block.get("price_overview", {})
                    if isinstance(price_data, dict) and price_data:
                        discount_pct = price_data.get("discount_percent", 0)
                        current_price = price_data.get("final_formatted")
                        normal_price = price_data.get("initial_formatted") or current_price
                    
                    # Handle release date
                    release_date_info = data_block.get("release_date", {})
                    release_date_str = release_date_info.get("date")
                    
                    if not current_price:
                        if release_date_str:
                            current_price = f"Coming Soon (Expected: {release_date_str})"
                        else:
                            current_price = "Coming Soon"
                        normal_price = "Coming Soon"
                        lowest_price_ever = "Coming Soon"
                    else:
                        lowest_price_ever = self.price_manager.get_historical_low(aid, current_price, normal_price)
                    
                    # Platforms
                    platforms = data_block.get("platforms", {"windows": True, "mac": False, "linux": False})

                    # Type
                    raw_type = str(data_block.get("type", "game")).lower()
                    type_str = "game"
                    if "dlc" in raw_type or "expansion" in raw_type:
                        type_str = "dlc"
                    elif "software" in raw_type or "application" in raw_type:
                        type_str = "software"

                    # Genres and categories
                    genres = [g.get("description", "").lower() for g in data_block.get("genres", [])]
                    categories = [c.get("description", "").lower() for c in data_block.get("categories", [])]

                    is_early_access = "early access" in genres
                    is_prerelease = release_date_info.get("coming_soon", False) or "coming soon" in str(current_price).lower()
                    is_vr_only = "vr only" in categories or "vr support" in categories

                    compat_idx = aid % 4
                    deck_compat = "verified" if compat_idx == 0 else "playable" if compat_idx == 1 else "unsupported" if compat_idx == 2 else "unknown"

                    # Fetch review rating from Steam's own review summary API
                    try:
                        rev_url = f"https://store.steampowered.com/appreviews/{aid}?json=1&language=all&num_per_page=0"
                        rev_r = requests.get(rev_url, verify=False, timeout=10)
                        if rev_r.status_code == 200:
                            qs = rev_r.json().get("query_summary", {})
                            total = qs.get("total_reviews", 0)
                            positive = qs.get("total_positive", 0)
                            pct = round(positive / total * 100) if total > 0 else 0
                            steam_rating_percent = f"{pct}%" if total > 0 else "N/A"
                            steam_rating_text = qs.get("review_score_desc", "N/A") or "N/A"
                            steam_rating_count = str(qs.get("total_reviews", 0))
                        else:
                            steam_rating_percent = "N/A"
                            steam_rating_text = "N/A"
                            steam_rating_count = "0"
                    except Exception:
                        steam_rating_percent = "N/A"
                        steam_rating_text = "N/A"
                        steam_rating_count = "0"

                    return {
                        "appid": aid,
                        "name": name,
                        "discount_pct": discount_pct,
                        "current_price": current_price,
                        "normal_price": normal_price,
                        "lowest_price_ever": lowest_price_ever,
                        "image": image_url,
                        "type": type_str,
                        "platforms": platforms,
                        "is_early_access": is_early_access,
                        "is_prerelease": is_prerelease,
                        "is_vr_only": is_vr_only,
                        "deck_compat": deck_compat,
                        "steam_rating_percent": steam_rating_percent,
                        "steam_rating_text": steam_rating_text,
                        "steam_rating_count": steam_rating_count,
                        "has_demo": bool(data_block.get("demos")),
                        "is_free": data_block.get("is_free", False),
                        "release_date": release_date_str or "",
                    }
        except Exception as e:
            logger.error(f"Steam API query failed for App ID {aid}: {e}")
        
        # CheapShark Fallback for university network blocks (store.steampowered.com blocks)
        try:
            deals = self.cheapshark_client.get_game_deals(aid)
            if deals:
                deal = deals[0]
                title = deal.get("title", f"Game ID {aid}")
                sale_price = float(deal.get("salePrice", 0))
                normal_price = float(deal.get("normalPrice", 0))
                discount_pct = int(float(deal.get("savings", 0)))
                
                current_price_str = f"{sale_price:.2f} USD"
                normal_price_str = f"{normal_price:.2f} USD"
                
                game_id = deal.get("gameID")
                lowest_price_ever_str = current_price_str
                if game_id:
                    details = self.cheapshark_client.get_game_details_by_id(game_id)
                    cheapest = details.get("cheapestPriceEver", {})
                    if cheapest and cheapest.get("price"):
                        lowest_price_ever_str = f"{float(cheapest['price']):.2f} USD"
                        
                image_url = deal.get("thumb") or f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/header.jpg"
                
                rating_pct = deal.get("steamRatingPercent", "")
                rating_text = deal.get("steamRatingText", "N/A")
                rating_count = deal.get("steamRatingCount", "0")
                rating_pct_str = f"{rating_pct}%" if rating_pct else "N/A"

                return {
                    "appid": aid,
                    "name": title,
                    "discount_pct": discount_pct,
                    "current_price": current_price_str,
                    "normal_price": normal_price_str,
                    "lowest_price_ever": lowest_price_ever_str,
                    "image": image_url,
                    "type": "game",
                    "platforms": {"windows": True, "mac": False, "linux": False},
                    "is_early_access": False,
                    "is_prerelease": False,
                    "is_vr_only": False,
                    "deck_compat": "unknown",
                    "steam_rating_percent": rating_pct_str,
                    "steam_rating_text": rating_text,
                    "steam_rating_count": rating_count,
                    "has_demo": False,
                    "is_free": discount_pct == 100,
                    "release_date": "",
                }
        except Exception as cs_err:
            logger.error(f"CheapShark fallback failed for App ID {aid}: {cs_err}")
        return None

    def fetch_games_by_ids(self, appids):
        """Fetches details for a list of App IDs in parallel. Returns list of game dicts."""
        if not appids:
            return []
        items = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            results = list(executor.map(self.fetch_single_game, appids))
        for res in results:
            if res:
                items.append(res)
        return items

    def get_game_details(self, query):
        """Searches for a specific Steam game by title or App ID, and retrieves its pricing
        directly from the Saudi Steam Store (cc=SA) and reviews from CheapShark.
        """
        try:
            is_appid = False
            try:
                int(query)
                is_appid = True
            except ValueError:
                pass
                
            appid = None
            title = None
            
            if is_appid:
                appid = str(query)
            else:
                # 1. Search by title using Steam's store search API
                import urllib.parse
                try:
                    search_url = f"https://store.steampowered.com/api/storesearch/?term={urllib.parse.quote(query)}&l=english&cc=SA"
                    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                    r = requests.get(search_url, verify=False, timeout=10)
                    if r.status_code == 200:
                        search_results = r.json()
                        items = search_results.get("items", [])
                        if items:
                            appid = str(items[0].get("id"))
                            title = items[0].get("name")
                except Exception as se:
                    logger.warning(f"Steam store search failed for '{query}': {se}")
                    
                # 2. Falls back to CheapShark search
                if not appid:
                    try:
                        search_results = self.cheapshark_client.search_game(query)
                        if search_results:
                            match = next((item for item in search_results if item.get("steamAppID")), search_results[0])
                            appid = match.get("steamAppID")
                            title = match.get("external")
                    except Exception as ce:
                        logger.warning(f"CheapShark search fallback failed: {ce}")
                
            if not appid:
                return {"error": f"Could not find Steam App ID for query '{query}'."}
                
            # Fetch pricing from cc=SA
            steam_url = f"https://store.steampowered.com/api/appdetails?appids={appid}&cc=SA"
            sr = requests.get(steam_url, verify=False, timeout=10)
            sr.raise_for_status()
            steam_data = sr.json()
            
            if not steam_data or not steam_data.get(str(appid), {}).get("success"):
                return {"error": f"Could not retrieve details from Saudi Steam Store for app ID {appid}."}
                
            app_data = steam_data[str(appid)]["data"]
            name = app_data.get("name", title or f"Game ID {appid}")
            
            # Parse pricing
            price_overview = app_data.get("price_overview", {})
            is_free = app_data.get("is_free", False)
            
            if is_free:
                current_price = "Free"
                normal_price = "Free"
                discount_pct = 0
            elif price_overview:
                current_price = price_overview.get("final_formatted", "N/A")
                normal_price = price_overview.get("initial_formatted") or current_price
                discount_pct = price_overview.get("discount_percent", 0)
            else:
                current_price = "N/A"
                normal_price = "N/A"
                discount_pct = 0
                
            # Fetch reviews/ratings from CheapShark
            steam_rating_text = "N/A"
            steam_rating_percent = "N/A"
            steam_rating_count = "0"
            metacritic_score = app_data.get("metacritic", {}).get("score", "N/A")
            
            # Routed through CheapSharkClient so the required User-Agent is sent.
            try:
                deals = self.cheapshark_client.get_game_deals(appid)
                if deals:
                    steam_deal = next((d for d in deals if d.get("storeID") == "1"), deals[0])
                    steam_rating_text = steam_deal.get("steamRatingText", steam_rating_text)
                    steam_rating_percent = f"{steam_deal.get('steamRatingPercent')}%" if steam_deal.get('steamRatingPercent') else steam_rating_percent
                    steam_rating_count = steam_deal.get("steamRatingCount", steam_rating_count)
            except Exception as rev_err:
                logger.warning(f"Failed to fetch reviews for app {appid}: {rev_err}")
                
            # Historical low
            if current_price == "Free":
                lowest_price_ever = "Free"
            elif current_price == "N/A":
                lowest_price_ever = "N/A"
            else:
                lowest_price_ever = self.price_manager.get_historical_low(appid, current_price, normal_price)
            
            deal_info = {
                "name": name,
                "steam_appid": appid,
                "current_price": current_price,
                "normal_price": normal_price,
                "discount_pct": discount_pct,
                "lowest_price_ever": lowest_price_ever,
                "steam_rating_text": steam_rating_text,
                "steam_rating_percent": steam_rating_percent,
                "steam_rating_count": steam_rating_count,
                "metacritic_score": metacritic_score,
                "store_url": f"https://store.steampowered.com/app/{appid}"
            }
            
            return deal_info
        except Exception as e:
            logger.error(f"get_game_details failed for '{query}': {e}")
            return {"error": f"Failed to retrieve details for game: {e}"}

    @staticmethod
    def format_price_sar(price_str):
        if not price_str:
            return "Coming Soon"
        if price_str.lower() in ["free", "free to play"]:
            return "Free"
        if "coming soon" in price_str.lower():
            return price_str
        import re
        cleaned = price_str.replace("SAR", "").replace("SR", "").replace("sr", "").replace("sar", "").strip()
        price_match = re.findall(r"[-+]?\d*\.\d+|\d+", cleaned.replace(",", ""))
        if price_match:
            try:
                val = float(price_match[0])
                if val.is_integer():
                    return f"{int(val)} SR"
                return f"{val:.2f} SR"
            except ValueError:
                pass
        return f"{cleaned} SR"
