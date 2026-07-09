import os
import requests
import urllib3
from twilio.rest import Client

# --- CONFIGURATION ---
STEAM_ID = os.environ.get("STEAM_ID")
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN")
FROM_WHATSAPP = os.environ.get("FROM_WHATSAPP")
TO_WHATSAPP = os.environ.get("TO_WHATSAPP")

def get_steam_wishlist(steam_id):
    """Fetches public wishlist data using Steam's official public API service."""
    url = "https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
    params = {"steamid": steam_id}
    try:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        response = requests.get(url, params=params, verify=False)
        response.raise_for_status()
        data = response.json()
        return data.get("response", {}).get("items", [])
    except Exception as e:
        print(f"Error fetching Steam wishlist: {e}")
        return None

def send_whatsapp_notification(message_body):
    """Sends a WhatsApp message via Twilio."""
    client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
    try:
        message = client.messages.create(
            from_=FROM_WHATSAPP,
            body=message_body,
            to=TO_WHATSAPP
        )
        print(f"Message sent successfully! SID: {message.sid}")
    except Exception as e:
        print(f"Error sending WhatsApp message: {e}")

def main():
    if not all([STEAM_ID, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, FROM_WHATSAPP, TO_WHATSAPP]):
        print("Missing required environment variables. Please check your config.")
        return

    items = get_steam_wishlist(STEAM_ID)
    if not items:
        print("Could not retrieve wishlist or wishlist is empty/private.")
        return

    sale_items = []

    for index, item in enumerate(items):
        appid = item.get("appid")
        discount_pct = item.get("discount_pct", 0) 
        
        # TEMPORARY TEST: Force the first game (index 0) to be a "sale"
        if discount_pct > 0 or index == 0: 
            # If it's our forced test game, pretend it has a 50% discount
            display_discount = discount_pct if discount_pct > 0 else 50
            game_url = f"https://store.steampowered.com/app/{appid}"
            sale_items.append(f"🔥 *TEST ALERT* 🔥\n🎉 *Game ID {appid}* is {display_discount}% OFF!\n🔗 Link: {game_url}")

    if len(sale_items) > 5:
        sale_items = sale_items[:5]
    if sale_items:
        alert_message = "🕹️ *Steam Wishlist Dynamic Alert!* 🕹️\n\n" + "\n\n".join(sale_items)
        print("Wishlist retrieved! Dispatching to Twilio...")
        send_whatsapp_notification(alert_message)
    else:
        print("No matches compiled.")

if __name__ == "__main__":
    main()