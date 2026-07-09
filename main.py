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

    for item in items:
        appid = item.get("appid")
        
        # Pull the absolute true discount straight from Steam's API
        discount_pct = item.get("discount_pct", 0) 
        
        # PRODUCTION RULE: Only trigger if the game is actually discounted on Steam
        if discount_pct > 0: 
            game_url = f"https://store.steampowered.com/app/{appid}"
            sale_items.append(f"🎉 *Game ID {appid}* is {discount_pct}% OFF!\n🔗 Link: {game_url}")

    # Prevent message length overflow by capping at 5 alerts
    if len(sale_items) > 5:
        sale_items = sale_items[:5]
        sale_items.append("⚠️ ...and more deals are live! Check your Steam app.")

    if sale_items:
        alert_message = "🕹️ *Steam Wishlist Sale Alert!* 🕹️\n\n" + "\n\n".join(sale_items)
        print("Sales processed! Sending message...")
        send_whatsapp_notification(alert_message)
    else:
        print("No games are on sale today. Skipping notification.")

if __name__ == "__main__":
    main()