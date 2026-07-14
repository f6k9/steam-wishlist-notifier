import os
import time
import json
import threading
import requests
import urllib3
import urllib.parse
from twilio.rest import Client
from fastapi import FastAPI, Form, Response
import uvicorn

# --- CONFIGURATION ---
STEAM_ID = os.environ.get("STEAM_ID")
STEAM_API_KEY = os.environ.get("STEAM_API_KEY")
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN")
FROM_WHATSAPP = os.environ.get("FROM_WHATSAPP")
TO_WHATSAPP = os.environ.get("TO_WHATSAPP")

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
LLAMA_API_URL = os.environ.get("LLAMA_API_URL", "https://api.groq.com/openai/v1")
LLAMA_MODEL = os.environ.get("LLAMA_MODEL", "llama-3.3-70b-versatile")
PORT = int(os.environ.get("PORT", "8000"))

# --- CORE STEAM & WHATSAPP FUNCTIONS ---

PRICE_HISTORY_FILE = "price_history.json"
price_history_lock = threading.Lock()

def get_local_historical_low(appid, current_price_str, normal_price_str=None):
    """Tracks and retrieves the lowest seen price for a game app ID in local regional currency.
    Saves and updates in a local JSON file. Bootstraps using CheapShark's max historical discount applied to native normal price.
    """
    if not current_price_str:
        return "N/A"
    try:
        import re
        price_match = re.findall(r"[-+]?\d*\.\d+|\d+", current_price_str.replace(",", ""))
        if not price_match:
            return current_price_str
        current_val = float(price_match[0])
        
        # Determine the current base normal price in SAR
        normal_val = current_val
        if normal_price_str:
            normal_match = re.findall(r"[-+]?\d*\.\d+|\d+", normal_price_str.replace(",", ""))
            if normal_match:
                normal_val = float(normal_match[0])
                
        appid_str = str(appid)
        
        # 1. Quick read inside lock
        with price_history_lock:
            history = {}
            if os.path.exists(PRICE_HISTORY_FILE):
                try:
                    with open(PRICE_HISTORY_FILE, "r") as f:
                        history = json.load(f)
                except Exception:
                    pass
            saved_low_str = history.get(appid_str)
            
        # 2. If not saved, bootstrap (outside lock to avoid blocking other threads during network requests)
        if not saved_low_str:
            print(f"Bootstrapping historical low for app ID {appid} from CheapShark...")
            try:
                # 1. Lookup deals to get gameID and retail price in USD
                deals_url = f"https://www.cheapshark.com/api/1.0/deals?steamAppID={appid}"
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                r = requests.get(deals_url, verify=False, timeout=10)
                if r.status_code == 200:
                    deals = r.json()
                    if deals:
                        game_id = deals[0].get("gameID")
                        steam_deal = next((d for d in deals if d.get("storeID") == "1"), deals[0])
                        normal_usd = float(steam_deal.get("normalPrice", 59.99))
                        
                        if game_id and normal_usd > 0:
                            # 2. Get cheapest price ever in USD
                            cheapest_url = f"https://www.cheapshark.com/api/1.0/games?id={game_id}"
                            cr = requests.get(cheapest_url, verify=False, timeout=10)
                            if cr.status_code == 200:
                                cheapest_info = cr.json()
                                cheap_usd = float(cheapest_info.get("cheapestPriceEver", {}).get("price", 0))
                                
                                if cheap_usd > 0:
                                    # Simple conversion from USD to SAR using static rate
                                    conversion_rate = 3.75
                                    lowest_val_sar = cheap_usd * conversion_rate
                                    saved_low_str = f"{lowest_val_sar:.2f} SR"
            except Exception as ex:
                print(f"Failed to bootstrap historical low for app {appid}: {ex}")
                
            # If bootstrap failed, fall back to current price
            if not saved_low_str:
                saved_low_str = current_price_str
            else:
                # Ensure the bootstrapped historical low is not higher than the current price (e.g. due to regional pricing)
                try:
                    import re
                    current_match = re.findall(r"[-+]?\d*\.\d+|\d+", current_price_str.replace(",", ""))
                    bootstrapped_match = re.findall(r"[-+]?\d*\.\d+|\d+", saved_low_str.replace(",", ""))
                    if current_match and bootstrapped_match:
                        current_val = float(current_match[0])
                        bootstrapped_val = float(bootstrapped_match[0])
                        if current_val < bootstrapped_val:
                            saved_low_str = current_price_str
                except Exception:
                    pass
                
        # 3. Write/Update inside lock
        with price_history_lock:
            # Reload fresh history file (in case another thread wrote to it while we were doing HTTP calls)
            history = {}
            if os.path.exists(PRICE_HISTORY_FILE):
                try:
                    with open(PRICE_HISTORY_FILE, "r") as f:
                        history = json.load(f)
                except Exception:
                    pass
                    
            existing_low = history.get(appid_str)
            if not existing_low:
                history[appid_str] = saved_low_str
            else:
                # Compare current price with saved history
                saved_match = re.findall(r"[-+]?\d*\.\d+|\d+", existing_low.replace(",", ""))
                if saved_match:
                    saved_val = float(saved_match[0])
                    if current_val < saved_val:
                        history[appid_str] = current_price_str
                        saved_low_str = current_price_str
                    else:
                        saved_low_str = existing_low
                else:
                    history[appid_str] = current_price_str
                    saved_low_str = current_price_str
                    
            # Save the file
            with open(PRICE_HISTORY_FILE, "w") as f:
                json.dump(history, f, indent=4)
                
        return saved_low_str
    except Exception as e:
        print(f"Error tracking price history for {appid}: {e}")
        return current_price_str

def get_game_details(query):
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
            # 1. Search by title using Steam's official store search API (primary)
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
                print(f"Steam store search failed: {se}")
                
            # 2. If Steam search failed, fall back to CheapShark API
            if not appid:
                try:
                    search_url = f"https://www.cheapshark.com/api/1.0/games?title={urllib.parse.quote(query)}"
                    r = requests.get(search_url, verify=False, timeout=10)
                    if r.status_code == 200:
                        search_results = r.json()
                        if search_results:
                            match = next((item for item in search_results if item.get("steamAppID")), search_results[0])
                            appid = match.get("steamAppID")
                            title = match.get("external")
                except Exception as ce:
                    print(f"CheapShark search fallback failed: {ce}")
            
        if not appid:
            return {"error": f"Could not find Steam App ID for query '{query}'."}
            
        # Fetch pricing directly from the Saudi Steam Store (cc=SA)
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
            
        # Fetch reviews and ratings from CheapShark using steamAppID
        steam_rating_text = "N/A"
        steam_rating_percent = "N/A"
        steam_rating_count = "0"
        metacritic_score = app_data.get("metacritic", {}).get("score", "N/A")
        
        deals_url = f"https://www.cheapshark.com/api/1.0/deals?steamAppID={appid}"
        try:
            dr = requests.get(deals_url, verify=False, timeout=10)
            if dr.status_code == 200:
                deals = dr.json()
                if deals:
                    steam_deal = next((d for d in deals if d.get("storeID") == "1"), deals[0])
                    steam_rating_text = steam_deal.get("steamRatingText", steam_rating_text)
                    steam_rating_percent = f"{steam_deal.get('steamRatingPercent')}%" if steam_deal.get('steamRatingPercent') else steam_rating_percent
                    steam_rating_count = steam_deal.get("steamRatingCount", steam_rating_count)
        except Exception as re:
            print(f"Failed to fetch reviews for app {appid}: {re}")
            
        # Retrieve historical low tracked locally
        if current_price == "Free":
            lowest_price_ever = "Free"
        elif current_price == "N/A":
            lowest_price_ever = "N/A"
        else:
            lowest_price_ever = get_local_historical_low(appid, current_price, normal_price)
        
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
        print(f"Error in get_game_details: {e}")
        return {"error": f"Failed to retrieve details for game: {e}"}

def get_steam_wishlist(steam_id):
    """Fetches wishlist data. 
    1. First tries Store wishlistdata using STEAM_COOKIE_SECURE (for private profiles + names).
    2. Falls back to IWishlistService + public App Details API (for cookie-free public retrieval + names + active discounts).
    Tracks historical lows locally in price_history.json in SAR.
    """
    cookie_val = os.environ.get("STEAM_COOKIE_SECURE")
    if cookie_val:
        # Try cookie-based store endpoint first
        try:
            url = f"https://store.steampowered.com/wishlist/profiles/{steam_id}/wishlistdata/"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            }
            cookies = {}
            import urllib.parse
            decoded_cookie = urllib.parse.unquote(cookie_val)
            cookies["steamLoginSecure"] = decoded_cookie
            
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
                            import datetime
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
                        lowest_price_ever = get_local_historical_low(appid, current_price, normal_price)
                    
                    items.append({
                        "appid": appid,
                        "name": name,
                        "discount_pct": discount_pct,
                        "current_price": current_price,
                        "normal_price": normal_price,
                        "lowest_price_ever": lowest_price_ever,
                        "image": image_url
                    })
                return items
        except Exception as e:
            print(f"Store wishlist cookie-based fetch failed: {e}. Trying public API fallback...")

    # 2. Public API + App Details API Fallback (runs without cookies, gets names + accurate discounts in SAR)
    url = "https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
    params = {"steamid": steam_id}
    if STEAM_API_KEY:
        params["key"] = STEAM_API_KEY
    try:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        response = requests.get(url, params=params, verify=False, timeout=15)
        response.raise_for_status()
        data = response.json()
        raw_items = data.get("response", {}).get("items", [])
        if not raw_items:
            return []
            
        appids = [item.get("appid") for item in raw_items if item.get("appid")]
        print(f"Public API: Retrieved {len(appids)} app IDs. Fetching prices...")
        
        items = []
        import concurrent.futures
        
        def fetch_single_game(aid):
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
                            lowest_price_ever = get_local_historical_low(aid, current_price, normal_price)
                        
                        return {
                            "appid": aid,
                            "name": name,
                            "discount_pct": discount_pct,
                            "current_price": current_price,
                            "normal_price": normal_price,
                            "lowest_price_ever": lowest_price_ever,
                            "image": image_url
                        }
            except Exception as e:
                print(f"Failed to fetch details for App ID {aid}: {e}")
            return None

        # Fetch in parallel
        print(f"Public API: Fetching full details for {len(appids)} games in parallel...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            results = list(executor.map(fetch_single_game, appids))
            
        for res in results:
            if res:
                items.append(res)
                
        return items
    except Exception as e:
        print(f"Public API fallback failed: {e}")
        return None

def format_price_sar(price_str):
    if not price_str:
        return "Coming Soon"
    if price_str.lower() in ["free", "free to play"]:
        return "Free"
    if "coming soon" in price_str.lower():
        return price_str
    # Remove SAR, SR, symbols and spaces, then standardize to "X SR"
    import re
    cleaned = price_str.replace("SAR", "").replace("SR", "").replace("sr", "").replace("sar", "").strip()
    # Try parsing numerical value to ensure clean floating point or integer representation
    price_match = re.findall(r"[-+]?\d*\.\d+|\d+", cleaned.replace(",", ""))
    if price_match:
        try:
            val = float(price_match[0])
            # If it's a whole number, format without .00, otherwise keep decimals
            if val.is_integer():
                return f"{int(val)} SR"
            return f"{val:.2f} SR"
        except ValueError:
            pass
    return f"{cleaned} SR"

def send_whatsapp_message(text, recipient=None):
    """Sends a WhatsApp message via Twilio."""
    target_number = recipient or TO_WHATSAPP
    if not target_number:
        print("Error: No recipient phone number configured or provided.")
        return
    client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
    try:
        message = client.messages.create(
            from_=FROM_WHATSAPP,
            body=text,
            to=target_number
        )
        print(f"Message sent successfully to {target_number}! SID: {message.sid}")
    except Exception as e:
        print(f"Error sending WhatsApp message to {target_number}: {e}")

# --- THE DAILY LOOP BACKGROUND TASK ---

def run_daily_loop():
    """Background loop that checks the wishlist and sends a deal summary once every 24 hours."""
    print("Background thread: Steam wishlist daily check loop has started.")
    while True:
        try:
            if not STEAM_ID:
                print("Background thread warning: STEAM_ID environment variable not set. Skipping check.")
            else:
                print("Background thread: Checking Steam wishlist...")
                items = get_steam_wishlist(STEAM_ID)
                if not items:
                    print("Background thread: Could not retrieve wishlist or wishlist is empty/private.")
                else:
                    sale_items = []
                    for item in items:
                        appid = item.get("appid")
                        discount_pct = item.get("discount_pct", 0)
                        
                        # Trigger if the game is actually discounted
                        if discount_pct > 0:
                            game_name = item.get("name", f"Game ID {appid}")
                            game_url = f"https://store.steampowered.com/app/{appid}"
                            
                            current_val = format_price_sar(item.get("current_price"))
                            normal_val = format_price_sar(item.get("normal_price"))
                            lowest_val = format_price_sar(item.get("lowest_price_ever"))
                            
                            msg = (
                                f"🎉 {game_name} is {discount_pct}% OFF!\n"
                                f"💰 Current Price: {current_val}\n"
                                f"🏷️ Normal Price: {normal_val}\n"
                                f"📉 All-Time Low: {lowest_val}\n"
                                f"🔗 Link: {game_url}"
                            )
                            sale_items.append(msg)
                    
                    if len(sale_items) > 5:
                        sale_items = sale_items[:5]
                        sale_items.append("⚠️ ...and more deals are live! Check your Steam app.")
                    
                    if sale_items:
                        alert_message = "🕹️ Steam Wishlist Live Sale Alert! 🕹️\n\n" + "\n\n".join(sale_items)
                        
                        # Read last sent timestamp to prevent duplicates on startup/restart
                        now = time.time()
                        last_sent_time = 0
                        if os.path.exists("last_sent.json"):
                            try:
                                with open("last_sent.json", "r") as f:
                                    last_sent_time = json.load(f).get("last_sent", 0)
                            except Exception:
                                pass
                                
                        if now - last_sent_time >= 86400:
                            print("Background thread: Deals found. Sending WhatsApp notification...")
                            send_whatsapp_message(alert_message)
                            try:
                                with open("last_sent.json", "w") as f:
                                    json.dump({"last_sent": now}, f)
                            except Exception as ex:
                                print(f"Failed to write last_sent.json: {ex}")
                        else:
                            hours_remaining = (86400 - (now - last_sent_time)) / 3600
                            print(f"Background thread: Deals found, but WhatsApp message skipped. Last message sent recently. Next message allowed in {hours_remaining:.1f} hours.")
                    else:
                        print("Background thread: No games are on sale today.")
        except Exception as e:
            print(f"Background thread error in daily loop: {e}")
        
        # Sleep for 24 hours
        print("Background thread: Sleeping for 24 hours until next check.")
        time.sleep(86400)

# --- Llama / GROQ INTERACTION AGENT ---

def ask_llama_agent(user_message):
    """Sends the message to the Llama (Groq) API with tool definitions for get_steam_wishlist and get_game_details.
    If Llama invokes a tool, it executes it and submits the raw results back to Llama.
    """
    if not GROQ_API_KEY:
        return "Error: GROQ_API_KEY is not configured in the backend environment."

    url = f"{LLAMA_API_URL.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    system_prompt = (
        "You are an interactive Steam Wishlist Assistant. You have access to tools to check a user's wishlist or search for game details/reviews.\n"
        "Call get_steam_wishlist when asked about wishlist deals. Call get_game_details with the title when asked about details/reviews for a specific game."
    )

    tool_definition_wishlist = {
        "type": "function",
        "function": {
            "name": "get_steam_wishlist",
            "description": f"Fetches the list of items in the user's Steam wishlist. Returns item appids, names, discount percentages, prices, ratings, and lowest ever. The default user's Steam ID is {STEAM_ID}.",
            "parameters": {
                "type": "object",
                "properties": {
                    "steam_id": {
                        "type": "string",
                        "description": f"The 17-digit Steam Community ID. Optional; defaults to {STEAM_ID}."
                    }
                },
                "required": []
            }
        }
    }

    tool_definition_details = {
        "type": "function",
        "function": {
            "name": "get_game_details",
            "description": "Searches for a specific Steam game by title or App ID and retrieves its pricing, reviews, and historical low details.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The title of the game or its Steam App ID."
                    }
                },
                "required": ["query"]
            }
        }
    }

    max_retries = 3
    last_error = None

    for attempt in range(max_retries):
        try:
            # We recreate messages state on each attempt to avoid appending multiple times on retry
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message}
            ]

            payload = {
                "model": LLAMA_MODEL,
                "messages": messages,
                "tools": [tool_definition_wishlist, tool_definition_details],
                "tool_choice": "auto"
            }

            print(f"Sending prompt to Llama (Attempt {attempt + 1}/{max_retries}): '{user_message}'")
            response = requests.post(url, headers=headers, json=payload, timeout=30)
            if response.status_code != 200:
                print(f"Groq API Error Status: {response.status_code}. Response: {response.text}")
            response.raise_for_status()
            data = response.json()

            choice = data.get("choices", [{}])[0]
            assistant_message = choice.get("message", {})
            tool_calls = assistant_message.get("tool_calls")

            if tool_calls:
                print(f"Llama requested tool calling: {tool_calls}")
                messages.append(assistant_message)

                for tool_call in tool_calls:
                    func_name = tool_call.get("function", {}).get("name")
                    if func_name == "get_steam_wishlist":
                        args_str = tool_call.get("function", {}).get("arguments", "{}")
                        try:
                            args = json.loads(args_str)
                        except Exception:
                            args = {}
                        
                        target_id = args.get("steam_id") or STEAM_ID
                        if not target_id:
                            tool_result = {"error": "No Steam ID provided and no default STEAM_ID configured."}
                        else:
                            print(f"Executing get_steam_wishlist for {target_id}")
                            raw_wishlist = get_steam_wishlist(target_id)
                            if raw_wishlist is None:
                                tool_result = {"error": "Failed to retrieve wishlist."}
                            else:
                                tool_result = [
                                    {
                                        "appid": item.get("appid"),
                                        "name": item.get("name", f"Game ID {item.get('appid')}"),
                                        "discount_pct": item.get("discount_pct", 0),
                                        "current_price": item.get("current_price"),
                                        "normal_price": item.get("normal_price"),
                                        "lowest_price_ever": item.get("lowest_price_ever"),
                                        "store_url": f"https://store.steampowered.com/app/{item.get('appid')}"
                                    }
                                    for item in raw_wishlist
                                ]
                        
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.get("id"),
                            "name": func_name,
                            "content": json.dumps(tool_result)
                        })
                    elif func_name == "get_game_details":
                        args_str = tool_call.get("function", {}).get("arguments", "{}")
                        try:
                            args = json.loads(args_str)
                        except Exception:
                            args = {}
                        
                        query_val = args.get("query")
                        if not query_val:
                            tool_result = {"error": "No query provided for game details."}
                        else:
                            print(f"Executing get_game_details for '{query_val}'")
                            details = get_game_details(query_val)
                            tool_result = details
                        
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.get("id"),
                            "name": func_name,
                            "content": json.dumps(tool_result)
                        })

                system_prompt_format = (
                    "You are an interactive Steam Wishlist Assistant.\n"
                    "RULES FOR FINAL RESPONSE:\n"
                    "- If the user asked about checking wishlist deals, use the header: 🕹️ Steam Wishlist Live Sale Alert! 🕹️\n"
                    "- If the user asked to search or get details for a specific game (e.g. Elden Ring), use the header: 🔍 Steam Game Details 🔍\n\n"
                    "For each game block, follow this structure:\n"
                    "- If the game is ON SALE (discount_pct > 0):\n"
                    "  🎉 *<game_name>* is <discount_pct>% OFF!\n"
                    "  💰 Current Price: <current_price>\n"
                    "  🏷️ Normal Price: <normal_price>\n"
                    "- If the game is NOT on sale (discount_pct == 0):\n"
                    "  *<game_name>*\n"
                    "  💰 Current Price: <current_price>\n"
                    "📉 All-Time Low: <lowest_price_ever>\n"
                    "🔗 Link: <store_url>\n"
                    "If reviews and ratings details are requested or available, append them below the link like this:\n"
                    "👍 Reviews: <steam_rating_text> (<steam_rating_percent> from <steam_rating_count> reviews)\n"
                    "🔍 Metacritic: <metacritic_score>\n\n"
                    "- If the user asks for the 'best deal', compare wishlist discounts and highlight the absolute best one based on discount percentage and savings.\n"
                    "- Keep final responses clean, concise, and formatted for WhatsApp using bold text only for game names."
                )
                messages[0] = {"role": "system", "content": system_prompt_format}

                second_payload = {
                    "model": LLAMA_MODEL,
                    "messages": messages
                }
                print("Sending tool output back to Llama...")
                second_response = requests.post(url, headers=headers, json=second_payload, timeout=30)
                if second_response.status_code != 200:
                    print(f"Groq API Second Call Error Status: {second_response.status_code}. Response: {second_response.text}")
                second_response.raise_for_status()
                second_data = second_response.json()
                
                final_content = second_data.get("choices", [{}])[0].get("message", {}).get("content", "")
                return final_content
            else:
                return assistant_message.get("content", "")

        except Exception as e:
            last_error = e
            if 'response' in locals() and hasattr(response, 'text'):
                print(f"Error on attempt {attempt + 1}: {e}. Response body: {response.text}")
            elif 'second_response' in locals() and hasattr(second_response, 'text'):
                print(f"Error on attempt {attempt + 1} (second call): {e}. Response body: {second_response.text}")
            else:
                print(f"Error on attempt {attempt + 1}: {e}")
            import time
            time.sleep(0.5)

    return f"Sorry, I couldn't process that request due to a Llama API connection issue: {last_error}"

# --- FASTAPI WEB SERVER INTERFACE ---

app = FastAPI()

@app.on_event("startup")
def startup_event():
    """Launches the daily checking loop on a separate daemon thread when the FastAPI server starts."""
    threading.Thread(target=run_daily_loop, daemon=True).start()
    print("FastAPI Startup: Launched background thread for run_daily_loop.")

@app.post("/whatsapp-webhook")
async def whatsapp_webhook(Body: str = Form(...), From: str = Form(...)):
    """Webhook endpoint for Twilio to send incoming WhatsApp messages.
    Processes the request in the background and responds asynchronously.
    """
    print(f"FastAPI Webhook: Received message from '{From}' -> '{Body}'")
    
    # Run the interactive agent logic
    reply_text = ask_llama_agent(Body)
    
    print(f"--- GENERATED REPLY ---\n{reply_text}\n-----------------------")
    
    # Send the response back asynchronously to the sender
    send_whatsapp_message(reply_text, recipient=From)
    
    # Return empty TwiML to satisfy Twilio webhook requirements
    twiml = "<Response></Response>"
    return Response(content=twiml, media_type="application/xml")

# --- APP RUNNER ---

if __name__ == "__main__":
    # Validate critical variables
    missing_vars = []
    if not STEAM_ID: missing_vars.append("STEAM_ID")
    if not TWILIO_ACCOUNT_SID: missing_vars.append("TWILIO_ACCOUNT_SID")
    if not TWILIO_AUTH_TOKEN: missing_vars.append("TWILIO_AUTH_TOKEN")
    if not FROM_WHATSAPP: missing_vars.append("FROM_WHATSAPP")
    if not TO_WHATSAPP: missing_vars.append("TO_WHATSAPP")
    if not GROQ_API_KEY: missing_vars.append("GROQ_API_KEY")
    
    if missing_vars:
        print(f"WARNING: The following environment variables are missing: {', '.join(missing_vars)}")
        print("Please check your .env file or configuration.")
    
    print(f"Starting server on port {PORT}...")
    uvicorn.run("main:app", host="0.0.0.0", port=PORT, reload=False)