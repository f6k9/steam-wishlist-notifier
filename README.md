# Steam Wishlist Notifier & Alert System 🎮

A feature-rich, containerized, multi-channel Steam Wishlist Notifier and Price Alert application. It monitors game prices, discount percentages, review scores, all-time lows, Steam Deck compatibility, and demo availability. It delivers daily briefings through Twilio WhatsApp, provides an interactive drag-and-drop web dashboard, and supports a fully-featured Discord Bot with multi-guild configurations.

---

## ✨ Features

- **Multi-Channel Delivery:**
  - **Twilio WhatsApp Integration:** Sends automated daily notifications of discounts, all-time lows, and demo drops, with summaries composed by a Llama-3 LLM agent.
  - **Discord Bot Command Suite:** Supports server-specific channels, slash commands, autocomplete lookups, and customized price alerts (e.g. `/add Witcher 3 --below 50 SAR`).
- **Interactive Web Dashboard (Streamlit):**
  - Displays full wishlist catalog with multiple sorting options (Price, Discount, Name, Review Score).
  - Integrates **SortableJS** inside a custom React component for interactive drag-and-drop rank ordering.
  - Embedded AI chat assistant widget to ask questions directly about your wishlist.
- **Steam Catalog Tracking:**
  - Tracks Steam Deck compatibility (Verified, Playable, Unsupported).
  - Tracks Steam Next Fest / Demo releases (notifying when a demo drops or gets updated).
  - Fetches ratings, review scores, and all-time low price histories in SAR using CheapShark APIs.
- **Robust Database Layer:**
  - Completely migrated from fragile JSON file caches to robust SQLite databases (`steam_data.db` and `discord_bot.db`) with parameterized queries to prevent SQL injections and thread-safe session concurrency.
- **Containerized local deployment:**
  - Fully containerized using multi-stage Docker builds.
  - Set up behind ngrok secure tunnels for instant webhooks routing.

---

## 📁 Project Architecture

```
steam-wishlist-notifier/
├── Dockerfile                  # Docker build script
├── requirements.txt            # Python dependencies
├── start.py                    # Orchestrator (FastAPI, Streamlit, Discord Bot launcher)
├── .env                        # Configuration environment variables
├── .gitignore                  # Git tracking exclusions
├── steam_data.db               # Database: WhatsApp, Dashboard caches, and Chat history
├── discord_bot.db              # Database: Discord Bot guilds & wishlists
│
├── apps/                       # Frontends
│   ├── wishlist_app.py         # FastAPI backend & Twilio WhatsApp webhook listeners
│   ├── dashboard_app.py        # Streamlit dashboard & floating Llama chat assistant
│   └── discord_bot.py          # Discord Bot slash/prefix command handler
│
├── services/                   # Business Logic
│   ├── db.py                   # Central SQLite data layer for main dashboard and WhatsApp
│   ├── discord_db.py           # SQL database interface for Discord guild configurations
│   ├── discord_monitor.py      # Background scanner loop for Discord notifications
│   ├── cheapshark_client.py    # Client querying game discounts & historic lows
│   ├── price_history.py        # Price tracker for SAR currencies
│   ├── steam_client.py         # Scrapes bundles, ratings, and fetches wishlists
│   ├── notifier.py             # WhatsApp Twilio sender client
│   └── llama_agent.py          # LLM tool router powered by Groq (Llama-3-70b)
│
└── documentation/              # Course Training Daily Logs & Syllabuses
```

---

## ⚙️ Configuration & Environment

Create a `.env` file in the root directory:

```ini
# Steam Configurations
STEAM_ID=your_steam_id_64
STEAM_API_KEY=your_steam_api_key
STEAM_COOKIE_SECURE=your_steam_store_secure_login_cookie  # (Optional for private wishlists)

# Twilio WhatsApp Configurations
TWILIO_ACCOUNT_SID=your_twilio_sid
TWILIO_AUTH_TOKEN=your_twilio_token
FROM_WHATSAPP=whatsapp:+14155238886                      # Twilio sandbox number
TO_WHATSAPP=whatsapp:+966541416633                        # Your WhatsApp phone number

# LLM Configurations
GROQ_API_KEY=gsk_your_groq_key
LLAMA_MODEL=llama-3.3-70b-versatile

# Web Configuration
PORT=8000

# Discord Configuration
DISCORD_BOT_TOKEN=your_discord_bot_token
```

---

## 🚀 Running Locally with Docker

To run the notifier alongside the ngrok secure tunnel:

1. **Build and Run the Application:**
   ```bash
   docker build -t steam-wishlist-notifier .
   docker run -d --name steam-notifier --network notifier-network -p 8000:8000 -p 8501:8501 -v "${PWD}/steam_data.db:/app/steam_data.db" -v "${PWD}/discord_bot.db:/app/discord_bot.db" -v "${PWD}/logs:/app/logs" --env-file .env --restart unless-stopped steam-wishlist-notifier
   ```

2. **Launch the ngrok Tunnel:**
   ```bash
   docker run -d --name ngrok-tunnel --network notifier-network -e NGROK_AUTHTOKEN=<your_token> ngrok/ngrok:latest http steam-notifier:8000
   ```

3. **Retrieve the Webhook endpoint URL:**
   ```bash
   docker exec steam-notifier python -c "import urllib.request, json; print(json.loads(urllib.request.urlopen('http://ngrok-tunnel:4040/api/tunnels').read().decode())['tunnels'][0]['public_url'])"
   ```
   Copy the output URL and configure it in your Twilio Sandbox Console under "When a message comes in" as: `https://<ngrok_url>/whatsapp-webhook`.

---

## 🎮 Discord Bot Commands

Use prefix `!` or slash commands:
- `/add <game_title> [--below <price> SAR]` - Adds a game to your server's wishlist with optional price alert threshold.
- `/remove <game_title>` - Removes a game from the wishlist.
- `/list` - Shows all tracked games on the server, sorted by your rank.
- `/notify_channel` - Sets the server channel where discount and demo alerts are posted.
- `/rank <game_title> <position>` - Sets the rank order of the game in your local server list.
- `/details <game_title>` - Displays rating, platform availability, Steam Deck support, and best deals.

---

## 🛠️ Tech Stack

- **Backend Framework:** Python, FastAPI, Uvicorn.
- **Frontend Dashboard:** Streamlit, React, HTML5, Custom SortableJS integrations.
- **Database:** SQLite.
- **Message Broker & Webhooks:** Twilio WhatsApp Webhooks.
- **LLM Engine:** Groq API (Llama-3.3).
- **Hosting & Infrastructure:** Docker Containers, Linux, ngrok.
