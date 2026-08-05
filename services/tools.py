from abc import ABC, abstractmethod

from services.app_logger import get_logger

logger = get_logger(__name__)

class BaseTool(ABC):
    @abstractmethod
    def get_name(self) -> str:
        """Returns the unique name of the tool."""
        pass

    @abstractmethod
    def get_description(self) -> str:
        """Returns the description of the tool."""
        pass

    @abstractmethod
    def get_definition(self) -> dict:
        """Returns the OpenAI function schema definition for Llama."""
        pass

    @abstractmethod
    def run(self, **kwargs) -> dict:
        """Executes the tool logic and returns raw dictionary results."""
        pass


class WishlistTool(BaseTool):
    def __init__(self, steam_client, default_steam_id):
        self.steam_client = steam_client
        self.default_steam_id = default_steam_id

    def get_name(self) -> str:
        return "get_steam_wishlist"

    def get_description(self) -> str:
        return "Fetches the list of items in the user's Steam wishlist."

    def get_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.get_name(),
                "description": f"Fetches the list of items in the user's Steam wishlist. Returns item appids, names, discount percentages, prices, ratings, and lowest ever. The default user's Steam ID is {self.default_steam_id}.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "steam_id": {
                            "type": "string",
                            "description": f"The 17-digit Steam Community ID. Optional; defaults to {self.default_steam_id}."
                        }
                    },
                    "required": []
                }
            }
        }

    def run(self, **kwargs) -> dict:
        target_id = kwargs.get("steam_id") or self.default_steam_id
        if not target_id:
            return {"error": "No Steam ID provided."}
        
        logger.info(f"WishlistTool: fetching wishlist for {target_id}")
        raw_wishlist = self.steam_client.get_wishlist(target_id)
        if raw_wishlist is None:
            return {"error": "Failed to retrieve wishlist."}
        
        return [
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


class GameDetailsTool(BaseTool):
    def __init__(self, steam_client):
        self.steam_client = steam_client

    def get_name(self) -> str:
        return "get_game_details"

    def get_description(self) -> str:
        return "Searches for a specific Steam game by title or App ID and retrieves its pricing, reviews, and historical low details."

    def get_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.get_name(),
                "description": self.get_description(),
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

    def run(self, **kwargs) -> dict:
        query = kwargs.get("query")
        if not query:
            return {"error": "No query provided for game details."}
        
        logger.info(f"GameDetailsTool: looking up '{query}'")
        return self.steam_client.get_game_details(query)


class CompareToHistoricalLowTool(BaseTool):
    def __init__(self, steam_client):
        self.steam_client = steam_client

    def get_name(self) -> str:
        return "compare_to_historical_low"

    def get_description(self) -> str:
        return "Compares the current price of a Steam game to its historical low price to evaluate if it is at its best price."

    def get_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.get_name(),
                "description": self.get_description(),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "appid": {
                            "type": "integer",
                            "description": "The Steam App ID of the game."
                        },
                        "current_price": {
                            "type": "string",
                            "description": "The current price string (e.g. '34.95 SR')."
                        }
                    },
                    "required": ["appid", "current_price"]
                }
            }
        }

    def run(self, **kwargs) -> dict:
        appid = kwargs.get("appid")
        current_price = kwargs.get("current_price")
        if not appid or not current_price:
            return {"error": "Missing appid or current_price parameters."}
        
        hist_low = self.steam_client.price_manager.get_historical_low(appid, current_price, current_price)
        return {
            "appid": appid,
            "current_price": current_price,
            "historical_low": hist_low,
            "is_all_time_low": str(current_price).strip() == str(hist_low).strip()
        }


class FindSimilarGamesTool(BaseTool):
    def __init__(self, steam_client, default_steam_id=None):
        self.steam_client = steam_client
        self.default_steam_id = default_steam_id

    def get_name(self) -> str:
        return "find_similar_games"

    def get_description(self) -> str:
        return "Finds and recommends games from the user's wishlist or Steam store that are similar to a specific game."

    def get_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.get_name(),
                "description": self.get_description(),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "game_name": {
                            "type": "string",
                            "description": "The title of the game to find matches for."
                        }
                    },
                    "required": ["game_name"]
                }
            }
        }

    def run(self, **kwargs) -> dict:
        game_name = kwargs.get("game_name", "")
        if not game_name:
            return {"error": "No game_name provided."}

        wishlist = []
        if self.default_steam_id:
            wishlist = self.steam_client.get_wishlist(self.default_steam_id) or []

        matches = []
        for item in wishlist:
            name = item.get("name", "")
            if game_name.lower() in name.lower() or name.lower() in game_name.lower():
                matches.append(item)
        
        if not matches:
            details = self.steam_client.get_game_details(game_name)
            if details and "error" not in details:
                matches.append(details)

        return {
            "queried_game": game_name,
            "similar_games": [
                {
                    "appid": m.get("appid"),
                    "name": m.get("name"),
                    "current_price": m.get("current_price"),
                    "discount_pct": m.get("discount_pct", 0)
                }
                for m in matches[:5]
            ]
        }


class CheckBundleAvailabilityTool(BaseTool):
    def __init__(self, steam_client):
        self.steam_client = steam_client

    def get_name(self) -> str:
        return "check_bundle_availability"

    def get_description(self) -> str:
        return "Checks if a specific Steam game appears in any active Steam purchase bundles (complete-your-collection or franchise packs) to find bulk savings."

    def get_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.get_name(),
                "description": self.get_description(),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "appid": {
                            "type": "integer",
                            "description": "The Steam App ID of the game."
                        }
                    },
                    "required": ["appid"]
                }
            }
        }

    def run(self, **kwargs) -> dict:
        appid = kwargs.get("appid")
        if not appid:
            return {"error": "No appid provided."}
        
        bundles = self.steam_client.get_steam_bundles(appid)
        return {
            "appid": appid,
            "in_active_bundle": len(bundles) > 0,
            "steam_bundles": bundles
        }


class GetReviewSummaryTool(BaseTool):
    def __init__(self, steam_client):
        self.steam_client = steam_client

    def get_name(self) -> str:
        return "get_review_summary"

    def get_description(self) -> str:
        return "Gets a summary of Steam and Metacritic review ratings, percentage positive, and total review counts for a game."

    def get_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.get_name(),
                "description": self.get_description(),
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

    def run(self, **kwargs) -> dict:
        query = kwargs.get("query")
        if not query:
            return {"error": "No query provided."}
        
        details = self.steam_client.get_game_details(query)
        if not details or "error" in details:
            return {"error": f"Failed to retrieve details for '{query}'."}
        
        return {
            "name": details.get("name"),
            "steam_rating_text": details.get("steam_rating_text"),
            "steam_rating_percent": details.get("steam_rating_percent"),
            "steam_rating_count": details.get("steam_rating_count"),
            "metacritic_score": details.get("metacritic_score")
        }
