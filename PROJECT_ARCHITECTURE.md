# Project Architecture Guide

This document explains the folder layout, Object-Oriented class structures, and workflow interactions for the **Steam Wishlist Notifier** project.

---

## 📁 Folder Structure

```
steam-wishlist-notifier - AI-integrated/
├── Dockerfile                  # Docker container build script
├── requirements.txt            # Python dependency list
├── start.py                    # Main orchestrator (launches FastAPI, Streamlit, and Discord Bot)
├── .env                        # Environment variables (Twilio, Steam, Groq, Discord keys)
├── .gitignore                  # Git file exclusions
├── steam_data.db               # SQLite database: WhatsApp, Dashboard caches, and Chat history
├── discord_bot.db              # SQLite database: Discord Bot guild configurations & wishlists
│
├── apps/                       # Application entry points
│   ├── __init__.py
│   ├── wishlist_app.py         # WishlistApp: FastAPI routes, Twilio WhatsApp Webhooks
│   ├── dashboard_app.py        # Streamlit dashboard: wishlist view & inline agent chat
│   ├── discord_bot.py          # DiscordBot: prefix & slash commands, interactive search dropdowns
│   └── telegram_bot.py         # TelegramBot: long-polling Bot API bot wired to the same agent
│
└── services/                   # Core business logic
    ├── __init__.py
    ├── app_logger.py           # Logging module: console StreamHandler + rotating file handler (5MB)
    ├── db.py                   # Central SQLite data layer for main dashboard and WhatsApp
    ├── discord_db.py           # Isolated SQLite data layer for Discord guilds and wishlists
    ├── discord_monitor.py      # Standalone price-monitoring loop for Discord notifications
    ├── cheapshark_client.py    # CheapSharkClient: query deals and historical low conversions
    ├── price_history.py        # PriceHistoryManager: tracks all-time lows in SAR via SQLite
    ├── steam_client.py         # SteamClient: scrapes bundle data, fetches wishlists, queries reviews
    ├── notifier.py             # BaseNotifier + WhatsAppNotifier (Twilio) + TelegramNotifier + CompositeNotifier
    ├── tools.py                # BaseTool interface + WishlistTool + GameDetailsTool
    └── llama_agent.py          # LlamaAgent: conversational tool router over any OpenAI-compatible API
```

---

## 📐 Object-Oriented Class Structures

```mermaid
classDiagram
    direction TB

    class CheapSharkClient {
        +search_game(title) list
        +get_game_deals(steam_appid) list
        +get_game_details_by_id(cheapshark_game_id) dict
    }

    class PriceHistoryManager {
        +lock: Lock
        +cheapshark_client: CheapSharkClient
        +get_historical_low(appid, current_price_str, normal_price_str) str
    }

    class SteamClient {
        +api_key: str
        +cookie_secure: str
        +cheapshark_client: CheapSharkClient
        +price_manager: PriceHistoryManager
        +get_wishlist(steam_id) list
        +get_game_details(query) dict
        +fetch_games_by_ids(appids) list
        +fetch_single_game(aid) dict
        +format_price_sar(price_str) str
    }

    class BaseNotifier {
        <<interface>>
        +send_message(text, recipient) bool
        +check_and_send_daily_alert(alert_message) bool
    }

    class WhatsAppNotifier {
        +account_sid: str
        +auth_token: str
        +from_number: str
        +to_number: str
        +last_sent_file: str
    }

    class TelegramNotifier {
        +bot_token: str
        +chat_id: str
        +last_sent_file: str
    }

    class CompositeNotifier {
        +notifiers: list~BaseNotifier~
    }

    class TelegramBot {
        +bot_token: str
        +agent: LlamaAgent
        +notifier: TelegramNotifier
        +get_updates() list
        +handle_message(message) void
        +run() void
    }

    class BaseTool {
        <<interface>>
        +get_name() str
        +get_description() str
        +get_definition() dict
        +run(**kwargs) dict
    }

    class WishlistTool {
        +steam_client: SteamClient
        +default_steam_id: str
    }

    class GameDetailsTool {
        +steam_client: SteamClient
    }

    class LlamaAgent {
        +api_key: str
        +api_url: str
        +model: str
        +tools: list~BaseTool~
        +ask(user_message, user_id, max_retries) str
        +generate_proactive_digest(sale_items) str
    }

    class DiscordMonitor {
        +bot: Client
        +steam_client: SteamClient
        +start() void
        +run_daily_loop() void
        +check_discounts() void
    }

    PriceHistoryManager --> CheapSharkClient
    SteamClient --> CheapSharkClient
    SteamClient --> PriceHistoryManager
    WhatsAppNotifier --|> BaseNotifier
    TelegramNotifier --|> BaseNotifier
    CompositeNotifier --|> BaseNotifier
    CompositeNotifier --> BaseNotifier
    TelegramBot --> LlamaAgent
    TelegramBot --> TelegramNotifier
    TelegramBot --> SteamClient
    WishlistTool --|> BaseTool
    GameDetailsTool --|> BaseTool
    WishlistTool --> SteamClient
    GameDetailsTool --> SteamClient
    LlamaAgent --> BaseTool
    DiscordMonitor --> SteamClient
```

---

## 🔄 Interaction Workflows

### 1. Interactive Chat Query Flow (WhatsApp & Local Web UI)

```mermaid
sequenceDiagram
    autonumber
    actor User as WhatsApp / Web User
    participant App as WishlistApp / Dashboard
    participant Llama as LlamaAgent
    participant DB as db.py (SQLite)
    participant Registry as Tool Registry
    participant Tool as GameDetailsTool
    participant Steam as SteamClient

    User->>App: Input message ("what's on sale?")
    App->>Llama: ask("what's on sale?", user_id="dashboard")
    Note over Llama: Load chat history from SQLite (db.py)
    Llama->>DB: get_chat_history(user_id)
    DB-->>Llama: Return recent 7 turns
    Note over Llama: Evaluate query using Groq API
    Llama->>Registry: Dispatch to GameDetailsTool.run()
    Registry->>Tool: Execute
    Tool->>Steam: fetch_games_by_ids() / fetch_single_game()
    Steam-->>Tool: Return current pricing, bundles, and Steam review scores
    Tool-->>Llama: Return structured game metadata
    Note over Llama: Compile response and save to SQLite (db.py)
    Llama->>DB: append_chat_message(user_id, role, content)
    Llama-->>App: Return formatted conversational response
    App-->>User: Render reply / send WhatsApp message
```

### 2. Standalone Discord Bot Command & Selection Flow

```mermaid
sequenceDiagram
    autonumber
    actor DiscordUser as User on Server
    participant Bot as discord_bot.py
    participant DB as discord_db.py (SQLite)
    participant Steam as SteamClient
    participant Shark as CheapSharkClient

    DiscordUser->>Bot: command "!add portal"
    Bot->>Shark: search_game("portal")
    Shark-->>Bot: Return multiple Steam matching app IDs
    Note over Bot: Build interactive Select Option dropdown view
    Bot-->>DiscordUser: Render message with Dropdown Component
    DiscordUser->>Bot: Choose Option ("Portal 2")
    Bot->>DB: add_to_wishlist(guild_id, appid, author, target_price)
    DB-->>Bot: Confirm database upsert
    Bot-->>DiscordUser: Edit message to "Added Portal 2!" (disables select box)
```

### 3. Decoupled Discord Background Monitor Flow

```mermaid
sequenceDiagram
    autonumber
    participant Monitor as DiscordMonitor
    participant DB as discord_db.py (SQLite)
    participant Steam as SteamClient

    Note over Monitor: Async background loop wakes every 24h
    Monitor->>DB: get_all_guild_wishlists()
    DB-->>Monitor: Return watched listings with individual target prices
    Monitor->>DB: get_unique_appids()
    DB-->>Monitor: Return distinct watched appids across all guilds
    Monitor->>Steam: fetch_games_by_ids(appids)
    Steam-->>Monitor: Return active prices and discounts
    Note over Monitor: Compares prices: alerts only when current_price <= target_price
    Monitor->>Bot: channel.send(alert_message) for matches
    Note over Monitor: Sleep 24h → repeat
```
