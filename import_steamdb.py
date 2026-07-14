import os
import re
import sys
import json

PRICE_HISTORY_FILE = "price_history.json"

def import_from_html(filepath, override_appid=None):
    if not os.path.exists(filepath):
        print(f"Error: {filepath} not found.")
        return
        
    print(f"Reading {filepath}...")
    with open(filepath, "r", encoding="utf-8") as f:
        html_content = f.read()
        
    # Regex to find app id
    appid = override_appid
    if not appid:
        appid_match = re.search(r"data-appid=\"(\d+)\"", html_content)
        if appid_match:
            appid = appid_match.group(1)
        else:
            link_match = re.search(r"/app/(\d+)/", html_content)
            if link_match:
                appid = link_match.group(1)
                
    if not appid:
        appid = "1245620" # Elden Ring default
        
    print(f"Target Steam App ID: {appid}")
    
    # Extract the lowest price cell using regex
    lowest_match = re.search(r"data-sort-column-key=\"b\"[^>]*>([^<]+)</td>", html_content)
    if not lowest_match:
        lowest_match = re.search(r"<td[^>]*data-sort-column-key=\"b\"[^>]*>([^<]+)</td>", html_content)
        
    if not lowest_match:
        print("Error: Could not parse cell data-sort-column-key=\"b\" from HTML.")
        return
        
    lowest_price = lowest_match.group(1).strip()
    save_price(appid, lowest_price)

def save_price(appid, lowest_price):
    print(f"Extracted historical lowest price: {lowest_price}")
    cleaned = lowest_price.replace("SAR", "").replace("SR", "").strip()
    formatted_price = f"{cleaned} SR"
    
    history = {}
    if os.path.exists(PRICE_HISTORY_FILE):
        try:
            with open(PRICE_HISTORY_FILE, "r") as f:
                history = json.load(f)
        except Exception:
            history = {}
            
    history[str(appid)] = formatted_price
    
    with open(PRICE_HISTORY_FILE, "w") as f:
        json.dump(history, f, indent=4)
        
    print(f"Successfully saved historical low for App ID {appid} ({formatted_price}) to {PRICE_HISTORY_FILE}!")

if __name__ == "__main__":
    override_id = sys.argv[1] if len(sys.argv) > 1 else None
    import_from_html("steamdb.html", override_id)
