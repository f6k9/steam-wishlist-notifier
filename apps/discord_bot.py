"""
discord_bot.py — standalone Discord Bot service.
Provides command handlers for setting up notification channels,
wishlisting Steam games, and running on-demand price checks.
"""

import os
import re
import sys
import discord
from discord.ext import commands

# Fix import path for running standalone
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.env import load_env

load_env()

from services import discord_db
from services.discord_monitor import DiscordMonitor
from services.steam_client import SteamClient
from services.app_logger import get_logger

logger = get_logger("discord_bot")

TOKEN = os.environ.get("DISCORD_BOT_TOKEN")
if not TOKEN:
    logger.error("DISCORD_BOT_TOKEN environment variable not set. Exiting.")
    sys.exit(1)

# Ensure database is initialised
discord_db.init_db()

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
steam_client = SteamClient()


def extract_appid(input_str: str) -> int | None:
    """Extracts Steam App ID from a full Steam URL, or parses it as integer."""
    input_str = input_str.strip()
    match = re.search(r"/app/(\d+)", input_str)
    if match:
        return int(match.group(1))
    if input_str.isdigit():
        return int(input_str)
    return None


@bot.event
async def on_ready():
    logger.info(f"Bot connected as {bot.user.name} ({bot.user.id})")
    # Start monitor background loop
    monitor = DiscordMonitor(bot)
    monitor.start()
    
    # Sync slash commands
    try:
        synced = await bot.tree.sync()
        logger.info(f"Synced {len(synced)} slash commands.")
    except Exception as e:
        logger.error(f"Failed to sync slash commands: {e}")


# ---------------------------------------------------------------------------
# Setup command
# ---------------------------------------------------------------------------

@bot.hybrid_command(name="setup", description="Sets the channel where wishlist sale alerts are posted.")
@commands.has_permissions(manage_channels=True)
async def setup_channel(ctx: commands.Context, channel: discord.TextChannel = None):
    target_channel = channel or ctx.channel
    discord_db.set_guild_channel(str(ctx.guild.id), str(target_channel.id))
    await ctx.send(f"✅ Notification channel set to {target_channel.mention}. Wishlist alerts will be posted here!")


@setup_channel.error
async def setup_channel_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ You need the `Manage Channels` permission to run this command.")
    else:
        logger.error(f"Setup command error: {error}")


# ---------------------------------------------------------------------------
# Add command
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# UI Components for Selection
# ---------------------------------------------------------------------------

class GameSelect(discord.ui.Select):
    def __init__(self, options_list, guild_id, author_name, target_price=None):
        super().__init__(
            placeholder="Select a game to add...",
            min_values=1,
            max_values=1,
            options=options_list
        )
        self.guild_id = guild_id
        self.author_name = author_name
        self.target_price = target_price

    async def callback(self, interaction: discord.Interaction):
        if str(interaction.user) != self.author_name and interaction.user.name != self.author_name.split("#")[0]:
            await interaction.response.send_message("❌ Only the author of this command can make a selection.", ephemeral=True)
            return

        appid = int(self.values[0])
        selected_option = next(opt for opt in self.options if opt.value == self.values[0])
        game_name = selected_option.label

        # Add/update in wishlist with target price
        success = discord_db.add_to_wishlist(self.guild_id, appid, self.author_name, self.target_price)
        
        self.disabled = True
        view = discord.ui.View()
        view.add_item(self)

        target_suffix = f" with target price **{self.target_price:.2f} SAR**" if self.target_price else ""
        if success:
            await interaction.response.edit_message(
                content=f"✅ Added **{game_name}** (App ID: `{appid}`){target_suffix} to the server wishlist!",
                view=view
            )
        else:
            await interaction.response.edit_message(
                content=f"ℹ️ **{game_name}** is already on this server's wishlist.",
                view=view
            )


class GameSelectView(discord.ui.View):
    def __init__(self, options_list, guild_id, author_name, target_price=None):
        super().__init__(timeout=60)
        self.add_item(GameSelect(options_list, guild_id, author_name, target_price))


# ---------------------------------------------------------------------------
# Add command
# ---------------------------------------------------------------------------

@bot.hybrid_command(name="add", description="Add a Steam game by store link, ID, or title search with optional target price.")
async def add_game(ctx: commands.Context, *, game: str):
    # Parse optional target price threshold (e.g. Spelunky 2 below 50, or Portal --below 30)
    target_price = None
    price_match = re.search(r'(?:--below|below)\s+([\d.]+)', game, re.IGNORECASE)
    if price_match:
        try:
            target_price = float(price_match.group(1))
            # Strip the price selector from the query string
            game = re.sub(r'(?:--below|below)\s+[\d.]+(\s*sar)?', '', game, flags=re.IGNORECASE).strip()
        except Exception:
            pass

    appid = extract_appid(game)
    target_suffix = f" with target price **{target_price:.2f} SAR**" if target_price else ""
    
    # 1. Direct addition if URL or App ID matches
    if appid:
        await ctx.defer()
        try:
            game_details = await bot.loop.run_in_executor(None, steam_client.fetch_single_game, appid)
        except Exception as e:
            logger.error(f"Failed fetching game details during add: {e}")
            game_details = None

        if not game_details:
            await ctx.send(f"❌ Could not retrieve details for game App ID `{appid}`. Please make sure the ID or link is correct.")
            return

        name = game_details.get("name", "Unknown Game")
        price = steam_client.format_price_sar(game_details.get("current_price"))
        
        success = discord_db.add_to_wishlist(str(ctx.guild.id), appid, str(ctx.author), target_price)
        if success:
            await ctx.send(f"✅ Added **{name}** (App ID: `{appid}`, Current Price: `{price}`){target_suffix} to the server wishlist!")
        else:
            await ctx.send(f"ℹ️ **{name}** is already on this server's wishlist.")
        return

    # 2. Treat as title search if it's a name query
    await ctx.defer()
    try:
        matches = await bot.loop.run_in_executor(None, steam_client.cheapshark_client.search_game, game)
    except Exception as e:
        logger.error(f"Search failed for '{game}': {e}")
        matches = []

    # Filter matches to only include valid Steam app IDs
    steam_matches = []
    seen_appids = set()
    for m in matches:
        aid = m.get("steamAppID")
        if aid and aid.isdigit():
            aid_int = int(aid)
            if aid_int not in seen_appids:
                seen_appids.add(aid_int)
                steam_matches.append(m)

    if not steam_matches:
        await ctx.send(f"❌ No Steam games found matching '{game}'. Try copying the direct store page URL instead.")
        return

    # Single match -> add directly
    if len(steam_matches) == 1:
        m = steam_matches[0]
        aid = int(m["steamAppID"])
        title = m.get("external", "Unknown Game")
        success = discord_db.add_to_wishlist(str(ctx.guild.id), aid, str(ctx.author), target_price)
        if success:
            await ctx.send(f"✅ Added **{title}** (App ID: `{aid}`){target_suffix} to the server wishlist!")
        else:
            await ctx.send(f"ℹ️ **{title}** is already on this server's wishlist.")
        return

    # Multiple matches -> show dropdown select menu
    options = []
    for m in steam_matches[:25]:  # Select menus can have max 25 options
        title = m.get("external", "Unknown Game")[:100]
        aid = m["steamAppID"]
        options.append(discord.SelectOption(
            label=title,
            value=aid,
            description=f"Steam App ID: {aid}"
        ))

    view = GameSelectView(options, str(ctx.guild.id), str(ctx.author), target_price=target_price)
    await ctx.send(f"🔍 Found multiple games matching '{game}'. Please choose one from the list below:", view=view)


# ---------------------------------------------------------------------------
# Remove command
# ---------------------------------------------------------------------------

@bot.hybrid_command(name="remove", description="Remove a Steam game from the server wishlist.")
async def remove_game(ctx: commands.Context, game: str):
    appid = extract_appid(game)
    if not appid:
        await ctx.send("❌ Invalid Steam URL or App ID.")
        return

    # Try removing
    success = discord_db.remove_from_wishlist(str(ctx.guild.id), appid)
    if success:
        await ctx.send(f"✅ Removed game App ID `{appid}` from the server wishlist.")
    else:
        await ctx.send(f"❌ Game App ID `{appid}` was not found on this server's wishlist.")


# ---------------------------------------------------------------------------
# List command
# ---------------------------------------------------------------------------

@bot.hybrid_command(name="list", description="List all games currently on this server's wishlist.")
async def list_wishlist(ctx: commands.Context):
    await ctx.defer()
    
    wishlist_items = discord_db.get_wishlist(str(ctx.guild.id))
    if not wishlist_items:
        await ctx.send("📝 The server wishlist is currently empty. Use `/add` to add some games!")
        return

    appids = [item["appid"] for item in wishlist_items]
    targets_by_id = {item["appid"]: item["target_price"] for item in wishlist_items}
    
    # Fetch price details for list
    try:
        games = await bot.loop.run_in_executor(None, steam_client.fetch_games_by_ids, appids)
    except Exception as e:
        logger.error(f"Failed fetching wishlist details during list: {e}")
        games = []

    if not games:
        # Fallback to simple listing if query fails
        lines = []
        for item in wishlist_items:
            t = item["target_price"]
            t_str = f" (Target: below {t:.2f} SAR)" if t else ""
            lines.append(f"• App ID: `{item['appid']}`{t_str} (Added by {item['added_by']})")
        await ctx.send("📝 **Server Wishlist:**\n" + "\n".join(lines))
        return

    lines = []
    for g in games:
        appid = g.get("appid")
        name = g.get("name", "Unknown Game")
        price = steam_client.format_price_sar(g.get("current_price"))
        discount = g.get("discount_pct", 0)
        discount_str = f" (**{discount}% OFF**)" if discount > 0 else ""
        
        target = targets_by_id.get(appid)
        target_str = f" `[Target: < {target:.2f} SAR]`" if target else ""
        lines.append(f"• **{name}** (App ID: `{appid}`) — `{price}`{discount_str}{target_str}")

    await ctx.send("📝 **Server Wishlist:**\n" + "\n".join(lines))


# ---------------------------------------------------------------------------
# Scan command (On-demand check)
# ---------------------------------------------------------------------------

@bot.hybrid_command(name="scan", description="Force scan watched wishlist games and post active sales.")
@commands.has_permissions(manage_channels=True)
async def force_scan(ctx: commands.Context):
    await ctx.defer()
    
    channel_id_str = discord_db.get_guild_channel(str(ctx.guild.id))
    if not channel_id_str:
        await ctx.send("❌ Setup channel first using `/setup` before running a scan.")
        return

    wishlist_items = discord_db.get_wishlist(str(ctx.guild.id))
    if not wishlist_items:
        await ctx.send("❌ Server wishlist is empty. Nothing to scan.")
        return

    appids = [item["appid"] for item in wishlist_items]
    try:
        games = await bot.loop.run_in_executor(None, steam_client.fetch_games_by_ids, appids)
    except Exception as e:
        logger.error(f"Force scan fetch failed: {e}")
        await ctx.send("❌ Error fetching store details from Steam API.")
        return

    sale_alerts = []
    for g in games:
        discount_pct = g.get("discount_pct", 0)
        if discount_pct > 0:
            name = g.get("name", "Unknown Game")
            current = steam_client.format_price_sar(g.get("current_price"))
            normal = steam_client.format_price_sar(g.get("normal_price"))
            low = steam_client.format_price_sar(g.get("lowest_price_ever"))
            url = f"https://store.steampowered.com/app/{g['appid']}"

            alert_str = (
                f"🎉 **{name}** is **{discount_pct}% OFF**!\n"
                f"💰 Current Price: {current}\n"
                f"🏷️ Normal Price: {normal}\n"
                f"📉 All-Time Low: {low}\n"
                f"🔗 Link: <{url}>"
            )
            sale_alerts.append(alert_str)

    if sale_alerts:
        msg = "🕹️ **Steam Shared Wishlist Sale Alert!** 🕹️\n\n" + "\n\n".join(sale_alerts)
        await ctx.send(msg)
    else:
        await ctx.send("ℹ️ No games from your server wishlist are currently on sale.")


# ---------------------------------------------------------------------------
# Bot Help
# ---------------------------------------------------------------------------

@bot.hybrid_command(name="help", description="Shows list of bot commands.")
async def show_help(ctx: commands.Context):
    msg = (
        "🤖 **Steam Wishlist Notifier Bot Commands:**\n\n"
        "`!setup` or `/setup` — Sets current channel for sale alerts (requires Manage Channels permission).\n"
        "`!add <URL/ID>` or `/add <URL/ID>` — Adds a Steam game to the shared server list.\n"
        "`!remove <URL/ID>` or `/remove <URL/ID>` — Removes a game from the shared list.\n"
        "`!list` or `/list` — Lists all watched games with their current pricing.\n"
        "`!scan` or `/scan` — Manually runs a check and shows active discounts."
    )
    await ctx.send(msg)


if __name__ == "__main__":
    bot.run(TOKEN)
