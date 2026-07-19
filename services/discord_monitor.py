"""
discord_monitor.py — standalone price-monitoring loop for Discord.
Loads watched App IDs from discord_bot.db, fetches prices via SteamClient,
and sends sale notifications directly to guild-configured Discord channels.
"""

import asyncio
import time
from services import discord_db
from services.steam_client import SteamClient
from services.app_logger import get_logger

logger = get_logger(__name__)


class DiscordMonitor:
    def __init__(self, bot):
        self.bot = bot
        self.steam_client = SteamClient()

    def start(self):
        """Starts the daily monitor loop as an asyncio background task."""
        self.bot.loop.create_task(self.run_daily_loop())
        logger.info("DiscordMonitor background task registered.")

    async def run_daily_loop(self):
        """Runs the monitor loop, sleeping for 24 hours between checks."""
        # Wait for the bot to be fully connected
        await self.bot.wait_until_ready()
        logger.info("DiscordMonitor loop is active.")

        while not self.bot.is_closed():
            try:
                await self.check_discounts()
            except Exception as e:
                logger.exception(f"DiscordMonitor error in scan: {e}")

            # Sleep for 24 hours (86400 seconds)
            logger.info("DiscordMonitor: Scan complete. Sleeping for 24 hours.")
            await asyncio.sleep(86400)

    async def check_discounts(self):
        """Fetches details for all unique App IDs, runs delta checks against cache,
        and sends appropriate price/alert notifications to guilds.
        """
        appids = discord_db.get_unique_appids()
        if not appids:
            logger.info("DiscordMonitor: No app IDs registered in DB. Skipping scan.")
            return

        logger.info(f"DiscordMonitor: Scanning {len(appids)} unique watched games...")
        
        # Run blocking HTTP requests in executor to not block the Discord event loop
        loop = asyncio.get_running_loop()
        games = await loop.run_in_executor(None, self.steam_client.fetch_games_by_ids, appids)
        
        if not games:
            logger.warning("DiscordMonitor: Fetched game list is empty.")
            return

        # Map details by appid
        games_by_id = {g["appid"]: g for g in games}
        
        # Global delta checks: compare live results against previous scan caches
        game_deltas = {}
        for appid, game in games_by_id.items():
            name = game.get("name", f"Game ID {appid}")
            live_has_demo = game.get("has_demo", False)
            live_release_date = game.get("release_date", "")
            live_is_prerelease = game.get("is_prerelease", False)
            live_is_free = game.get("is_free", False)

            cached = discord_db.get_game_cache(appid)
            if cached:
                # 1. Demo release detection (False -> True)
                demo_released = live_has_demo and not bool(cached.get("has_demo"))
                
                # 2. Release date announcement detection
                old_date = cached.get("release_date", "")
                date_announced = (
                    live_is_prerelease 
                    and live_release_date != old_date 
                    and live_release_date not in ("", "Coming Soon")
                    and old_date in ("", "Coming Soon", "N/A")
                )

                # 3. Permanently free transition detection
                f2p_transitioned = live_is_free and not bool(cached.get("is_free"))

                game_deltas[appid] = {
                    "demo_released": demo_released,
                    "date_announced": date_announced,
                    "f2p_transitioned": f2p_transitioned
                }
            else:
                # First run baseline cache
                game_deltas[appid] = {
                    "demo_released": False,
                    "date_announced": False,
                    "f2p_transitioned": False
                }

            # Update cache database
            try:
                discord_db.set_game_cache(
                    appid, name, live_release_date, live_has_demo, live_is_free
                )
            except Exception as cache_err:
                logger.error(f"Failed to set game cache for {appid}: {cache_err}")

        # Load all guild wishlist records
        items = discord_db.get_all_guild_wishlists()
        
        # Group items by guild with their target prices
        guild_wishlists = {}
        for item in items:
            g_id = item["guild_id"]
            if g_id not in guild_wishlists:
                guild_wishlists[g_id] = []
            guild_wishlists[g_id].append({
                "appid": item["appid"],
                "target_price": item["target_price"]
            })

        import re
        def parse_price(p_str):
            if not p_str:
                return None
            m = re.findall(r"[-+]?\d*\.\d+|\d+", str(p_str).replace(",", ""))
            return float(m[0]) if m else None

        # Process each guild's alerts
        for guild_id, watched_items in guild_wishlists.items():
            channel_id_str = discord_db.get_guild_channel(guild_id)
            if not channel_id_str:
                continue

            try:
                channel_id = int(channel_id_str)
                channel = self.bot.get_channel(channel_id)
                if not channel:
                    channel = await self.bot.fetch_channel(channel_id)
            except Exception as ch_err:
                logger.warning(f"Could not retrieve channel {channel_id_str} for guild {guild_id}: {ch_err}")
                continue

            # Build alerts
            alerts = []
            for w_item in watched_items:
                appid = w_item["appid"]
                target_price = w_item["target_price"]
                
                game = games_by_id.get(appid)
                if not game:
                    continue

                name = game.get("name", f"Game ID {appid}")
                current_price_str = game.get("current_price")
                current_val = parse_price(current_price_str)
                discount_pct = game.get("discount_pct", 0)
                is_free = game.get("is_free", False)
                url = f"https://store.steampowered.com/app/{appid}"

                # Retrieve calculated delta events
                deltas = game_deltas.get(appid, {})

                # Event alerts (highest priority)
                if deltas.get("demo_released"):
                    alerts.append(f"🎁 A playable **DEMO** is now available for **{name}**!\n🔗 Link: <{url}>")
                    continue

                if deltas.get("date_announced"):
                    alerts.append(f"📅 Release date announced for **{name}**: **{game.get('release_date')}**!\n🔗 Link: <{url}>")
                    continue

                if deltas.get("f2p_transitioned"):
                    alerts.append(f"🕹️ **{name}** has transitioned to **FREE TO PLAY**!\n🔗 Link: <{url}>")
                    continue

                # Pricing alerts
                if discount_pct == 100:
                    # Temporary free-to-keep / Free weekend
                    alerts.append(
                        f"🔥 **{name}** is temporarily **FREE TO KEEP / FREE WEEKEND**!\n"
                        f"💰 Price: ~~{game.get('normal_price')}~~ **FREE**\n"
                        f"🔗 Link: <{url}>"
                    )
                elif is_free:
                    # Ignore standard pricing triggers for permanently free base games
                    continue
                else:
                    # Standard discounts
                    should_alert = False
                    trigger_reason = ""

                    if target_price is not None and target_price > 0:
                        if current_val is not None and current_val <= target_price:
                            should_alert = True
                            trigger_reason = f" (Target: below {target_price:.2f} SAR)"
                    elif discount_pct > 0:
                        should_alert = True

                    if should_alert:
                        current = self.steam_client.format_price_sar(current_price_str)
                        normal = self.steam_client.format_price_sar(game.get("normal_price"))
                        low = self.steam_client.format_price_sar(game.get("lowest_price_ever"))

                        alerts.append(
                            f"🎉 **{name}**{trigger_reason} is **{discount_pct}% OFF**!\n"
                            f"💰 Current Price: {current}\n"
                            f"🏷️ Normal Price: {normal}\n"
                            f"📉 All-Time Low: {low}\n"
                            f"🔗 Link: <{url}>"
                        )

            if alerts:
                logger.info(f"Sending {len(alerts)} updates to guild {guild_id} channel {channel_id}")
                message_content = "🕹️ **Steam Server Watchlist Updates!** 🕹️\n\n" + "\n\n".join(alerts)
                try:
                    await channel.send(message_content)
                except Exception as send_err:
                    logger.error(f"Failed to send message to channel {channel_id}: {send_err}")
