import sys
import os
import streamlit as st
import streamlit.components.v1 as components
import json
import pandas as pd


# Ensure the project root is on sys.path so 'services' and 'apps' are importable
# regardless of which directory Streamlit is invoked from.
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from services.env import load_env

load_env()

# Declare custom sortable list component
_sortable_list_component = components.declare_component(
    "sortable_list",
    path=os.path.join(_project_root, "apps", "sortable_component")
)


# Set page config
st.set_page_config(
    page_title="Steam Wishlist Monitor",
    page_icon="🕹️",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# Initialize session state early to prevent any AttributeError references
if "messages" not in st.session_state:
    st.session_state.messages = []

# Helper function to remove leading/trailing whitespaces from raw HTML string lines.
# This prevents Streamlit's Markdown engine from formatting indented HTML as a code block.
def clean_html(html_str):
    return "\n".join(line.strip() for line in html_str.split("\n"))

# Custom Steam client theme styling (applied globally)
st.markdown(clean_html("""
<style>
    /* Global style overrides */
    .stApp {
        background-color: #171a21;
        color: #c7d5e0;
        font-family: "Motiva Sans", Sans-Serif;
    }
    
    h1, h2, h3, h4, h5, h6 {
        color: #ffffff !important;
        font-family: "Motiva Sans", Sans-Serif;
    }
    
    /* Custom button styling mimicking Steam's buttons */
    .stButton>button {
        background: linear-gradient(to bottom, #407899 5%, #234052 95%) !important;
        background-color: #234052 !important;
        color: #ffffff !important;
        border: 1px solid #2d526d !important;
        border-radius: 3px !important;
        padding: 5px 12px !important;
        font-weight: 500 !important;
        font-size: 13px !important;
        text-shadow: 1px 1px 0px rgba(0,0,0,0.3) !important;
        transition: filter 0.1s ease-in-out !important;
    }
    .stButton>button:hover {
        background: linear-gradient(to bottom, #5097c2 5%, #2c5169 95%) !important;
        border-color: #3d6f94 !important;
        color: #ffffff !important;
        filter: brightness(1.1) !important;
    }

    /* Input box style adjustments */
    input {
        background-color: #101822 !important;
        color: #c7d5e0 !important;
        border: 1px solid #2a475e !important;
        border-radius: 3px !important;
    }

    /* CSS targeted styling for the native chat messages */
    div[data-testid="stChatMessage"] {
        background-color: #232c3d !important;
        border: 1px solid #33415c !important;
        color: #c7d5e0 !important;
        border-radius: 4px !important;
        margin-bottom: 8px !important;
    }
    
    /* Remove padding and borders from Streamlit inner container block */
    div[data-testid="stVerticalBlockBorderWrapper"]:has(.chat-anchor) {
        border: none !important;
        padding: 0 !important;
    }

    .chat-header-handle {
        background-color: #2a475e !important;
        color: #ffffff !important;
        padding: 10px 15px !important;
        font-weight: bold !important;
        font-size: 14px !important;
        border-bottom: 1px solid #3d6c8f !important;
        display: flex !important;
        justify-content: space-between !important;
        align-items: center !important;
        user-select: none !important;
        border-radius: 4px 4px 0 0 !important;
        margin-bottom: 10px !important;
    }
</style>
"""), unsafe_allow_html=True)

# Read environment configs directly — avoids importing wishlist_app
# which would spin up FastAPI + background threads inside Streamlit's process.
STEAM_ID = os.environ.get("STEAM_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")

from services.steam_client import SteamClient
from services.llama_agent import LlamaAgent
from services.tools import WishlistTool, GameDetailsTool

# Instantiate OOP services
steam_client = SteamClient()
tools = [
    WishlistTool(steam_client=steam_client, default_steam_id=STEAM_ID),
    GameDetailsTool(steam_client=steam_client),
]
llama_agent = LlamaAgent(tools=tools)

# Load wishlist data
def load_wishlist(force_refresh=False):
    if "wishlist" not in st.session_state or force_refresh:
        with st.spinner("Retrieving wishlist data from Steam..."):
            st.session_state.wishlist = steam_client.get_wishlist(STEAM_ID)
    return st.session_state.wishlist

# Header with Steam Logo & Name
hcol1, hcol2 = st.columns([1, 15])
with hcol1:
    st.image("https://store.cloudflare.steamstatic.com/public/shared/images/header/logo_steam.svg", width=55)
with hcol2:
    st.markdown(clean_html("<h1 style='color: #ffffff; margin-top: -10px; font-family: \"Motiva Sans\", Sans-Serif; font-weight: 300;'>STEAM <span style='color: #66c0f4; font-weight: 700;'>WISHLIST MONITOR</span></h1>"), unsafe_allow_html=True)

st.markdown("---")

# Main screen Wishlist & Metrics
col_main, _ = st.columns([20, 1])

with col_main:
    # Subtitle, Chat Mode Toggle, and Force Scan Button
    wcol1, wcol2, wcol3 = st.columns([7, 3, 2])
    with wcol1:
        st.markdown(clean_html("<h3 style='color: #ffffff; margin-top: 0;'>Your Wishlist Games & Sale Alerts</h3>"), unsafe_allow_html=True)
    with wcol2:
        chat_mode = st.toggle("💬 Floating Chat Window", value=False)
    with wcol3:
        refresh_btn = st.button("🔄 Force Scan", use_container_width=True)

    wishlist_items = load_wishlist(force_refresh=refresh_btn)
    
    if not wishlist_items:
        st.warning("No wishlist items found. Ensure your Steam ID is correct and profile settings are public.")
    else:
        # Commented out bundles subpage check:
        # qparams = st.query_params
        # if "view_bundle" in qparams:
        #     bundle_ids_str = qparams["view_bundle"]
        #     ...
        #     st.stop()

        import re as _re

        # --- Sort & Filter helpers (defined early for filter/metrics range checks) ---
        def _is_coming_soon(item):
            """True if the game has no real price yet (unreleased / Coming Soon)."""
            raw = str(item.get("current_price") or "").lower().strip()
            return not raw or "coming soon" in raw or "free to play" not in raw and not any(
                c.isdigit() for c in raw.replace(",", "").replace(".", "")
            )

        def _price_val(item):
            """Returns numeric price. Coming Soon → float('inf') so it always sorts to end."""
            if _is_coming_soon(item):
                return float("inf")
            raw = str(item.get("current_price") or "").replace(",", "")
            nums = _re.findall(r"[\d.]+", raw)
            return float(nums[0]) if nums else float("inf")

        def _review_val(item):
            score = item.get("steam_rating_percent") or "0"
            nums = _re.findall(r"[\d.]+", str(score))
            return float(nums[0]) if nums else 0.0

        def _split_coming_soon(items):
            """Splits a list into (has_price, coming_soon) tuples."""
            priced     = [(i, it) for i, it in items if not _is_coming_soon(it)]
            unreleased = [(i, it) for i, it in items if _is_coming_soon(it)]
            return priced, unreleased

        # Pre-calculate global discount count for total metrics reference
        discount_count = sum(1 for item in wishlist_items if item.get("discount_pct", 0) > 0)

        # Create metrics layout placeholders at the top
        metric_cols = st.columns(3)
        
        st.markdown("<br>", unsafe_allow_html=True)

        # --- Sort and Filter Controls ---
        SORT_OPTIONS = ["Your Rank", "Name", "Price", "Discount", "Review Score"]

        sort_col1, sort_col2, sort_col3 = st.columns([2, 1, 9])
        with sort_col1:
            sort_by = st.selectbox(
                "🔀 Sort by",
                SORT_OPTIONS,
                index=0,
                key="sort_by",
            )
        with sort_col2:
            if sort_by == "Your Rank":
                st.markdown("<div style='height:60px'></div>", unsafe_allow_html=True)
                sort_asc = True
            else:
                if "sort_asc" not in st.session_state:
                    st.session_state.sort_asc = True
                sort_asc = st.session_state.sort_asc

                # Inject CSS once to style this button as a compact icon-only button
                st.markdown("""
                <style>
                div[data-testid="stButton"]:has(button[kind="secondary"]) button[kind="secondary"] {
                    font-size: 20px !important;
                    padding: 2px 10px !important;
                    line-height: 1 !important;
                    background: #1a222b !important;
                    border: 1px solid #3d4f62 !important;
                    color: #66c0f4 !important;
                    border-radius: 4px !important;
                    transition: border-color 0.15s !important;
                }
                div[data-testid="stButton"]:has(button[kind="secondary"]) button[kind="secondary"]:hover {
                    border-color: #66c0f4 !important;
                    background: #1e2d3d !important;
                }
                </style>
                """, unsafe_allow_html=True)

                dir_label = "↑" if sort_asc else "↓"
                if st.button(dir_label, key="sort_dir_btn", use_container_width=True,
                             help="Ascending — click for Descending" if sort_asc else "Descending — click for Ascending"):
                    st.session_state.sort_asc = not sort_asc
                    st.rerun()
                sort_asc = st.session_state.sort_asc

        # --- Filter Panel in sort_col3 ---
        with sort_col3:
            st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
            with st.popover("⏳ Filter Wishlist", use_container_width=False):
                col_f1, col_f2, col_f3, col_f4 = st.columns(4)
                with col_f1:
                    st.markdown("<div style='color: #66c0f4; font-weight: bold; font-size: 11px; letter-spacing: 1.2px; margin-bottom: 8px;'>PLATFORM</div>", unsafe_allow_html=True)
                    platform_sel = st.radio("Platform", ["Any OS", "macOS", "SteamOS + Linux"], index=0, key="filter_platform", label_visibility="collapsed")
                    st.markdown("<br>", unsafe_allow_html=True)
                    st.markdown("<div style='color: #66c0f4; font-weight: bold; font-size: 11px; letter-spacing: 1.2px; margin-bottom: 8px;'>DISCOUNT</div>", unsafe_allow_html=True)
                    discount_sel = st.radio("Discount", ["All items on list", "All with discount", "50% or more", "75% or more"], index=0, key="filter_discount", label_visibility="collapsed")

                with col_f2:
                    st.markdown("<div style='color: #66c0f4; font-weight: bold; font-size: 11px; letter-spacing: 1.2px; margin-bottom: 8px;'>EXCLUDE</div>", unsafe_allow_html=True)
                    exclude_ea = st.checkbox("Early Access", value=False, key="exclude_ea")
                    exclude_pre = st.checkbox("Pre-release", value=False, key="exclude_pre")
                    exclude_vr = st.checkbox("VR-only", value=False, key="exclude_vr")

                with col_f3:
                    st.markdown("<div style='color: #66c0f4; font-weight: bold; font-size: 11px; letter-spacing: 1.2px; margin-bottom: 8px;'>TYPE</div>", unsafe_allow_html=True)
                    type_games = st.checkbox("Games", value=True, key="type_games")
                    type_software = st.checkbox("Software", value=True, key="type_software")
                    type_dlc = st.checkbox("DLC", value=True, key="type_dlc")
                    st.markdown("<br>", unsafe_allow_html=True)
                    st.markdown("<div style='color: #66c0f4; font-weight: bold; font-size: 11px; letter-spacing: 1.2px; margin-bottom: 8px;'>DECK COMPATIBILITY</div>", unsafe_allow_html=True)
                    deck_v = st.checkbox("Verified", value=False, key="deck_v")
                    deck_p = st.checkbox("Playable", value=False, key="deck_p")

                with col_f4:
                    st.markdown("<div style='color: #66c0f4; font-weight: bold; font-size: 11px; letter-spacing: 1.2px; margin-bottom: 8px;'>PRICE</div>", unsafe_allow_html=True)
                    valid_prices = [_price_val(it) for it in wishlist_items if _price_val(it) < float('inf')]
                    max_p = max(valid_prices) if valid_prices else 300.0
                    import math
                    max_limit = int(math.ceil(max_p / 50.0) * 50)
                    if max_limit == 0:
                        max_limit = 50

                    price_limit = st.slider(
                        "Price Limit",
                        min_value=0,
                        max_value=max_limit,
                        value=max_limit,
                        step=1,
                        key="price_limit",
                        label_visibility="collapsed"
                    )
                    
                    if price_limit == max_limit:
                        st.markdown("<div style='text-align: center; font-size: 12px; color: #7a8b9d; margin-top: 5px;'>Under max</div>", unsafe_allow_html=True)
                    else:
                        st.markdown(f"<div style='text-align: center; font-size: 12px; color: #7a8b9d; margin-top: 5px;'>Under {price_limit} SR</div>", unsafe_allow_html=True)

        # --- Filter execution ---
        filtered_items = []
        for item in wishlist_items:
            # 1. Platform Filter
            if platform_sel == "macOS":
                if not item.get("platforms", {}).get("mac", False):
                    continue
            elif platform_sel == "SteamOS + Linux":
                if not item.get("platforms", {}).get("linux", False):
                    continue

            # 2. Type Filter
            itype = item.get("type", "game")
            if itype == "game" and not type_games:
                continue
            if itype == "software" and not type_software:
                continue
            if itype == "dlc" and not type_dlc:
                continue

            # 3. Price Filter
            pval = _price_val(item)
            if price_limit < max_limit:
                if pval == float('inf') or pval > price_limit:
                    continue

            # 4. Discount Filter
            discount_pct = item.get("discount_pct", 0)
            if discount_sel == "All with discount" and discount_pct == 0:
                continue
            elif discount_sel == "50% or more" and discount_pct < 50:
                continue
            elif discount_sel == "75% or more" and discount_pct < 75:
                continue

            # 5. Exclude Filter
            if exclude_ea and item.get("is_early_access", False):
                continue
            if exclude_pre and item.get("is_prerelease", False):
                continue
            if exclude_vr and item.get("is_vr_only", False):
                continue

            # 6. Deck Compatibility Filter
            if deck_v or deck_p:
                deck_c = item.get("deck_compat", "unknown")
                if deck_v and not deck_p and deck_c != "verified":
                    continue
                if deck_p and not deck_v and deck_c != "playable":
                    continue
                if deck_v and deck_p and deck_c not in ["verified", "playable"]:
                    continue

            filtered_items.append(item)

        # --- Populate metrics at the top using the containers ---
        with metric_cols[0]:
            if len(filtered_items) != len(wishlist_items):
                st.metric("Total Games", f"{len(filtered_items)} of {len(wishlist_items)}")
            else:
                st.metric("Total Games", len(wishlist_items))
        with metric_cols[1]:
            filtered_on_sale = sum(1 for it in filtered_items if it.get("discount_pct", 0) > 0)
            if len(filtered_items) != len(wishlist_items):
                st.metric("Games On Sale", f"{filtered_on_sale} of {discount_count}")
            else:
                st.metric("Games On Sale", discount_count)
        with metric_cols[2]:
            st.metric("Local Currency", "SAR (Saudi Riyal)")

        # --- Initialize custom rank order in session state ---
        if "rank_order" not in st.session_state or len(st.session_state.rank_order) != len(wishlist_items):
            st.session_state.rank_order = list(range(len(wishlist_items)))

        # --- Build display lists of filtered elements ---
        indexed_filtered_items = [(wishlist_items.index(item), item) for item in filtered_items]

        if sort_by == "Your Rank":
            # For custom component:
            filtered_indexed = [idx for idx in st.session_state.rank_order if wishlist_items[idx] in filtered_items]
            component_val = _sortable_list_component(
                wishlist_items=wishlist_items,
                rank_order=filtered_indexed,
                key="steam_sortable_list_v4"
            )
            if isinstance(component_val, dict):
                action = component_val.get("action")
                if action == "view_bundle":
                    bundle_ids = component_val.get("bundle_ids")
                    if bundle_ids:
                        st.query_params["view_bundle"] = bundle_ids
                        st.rerun()
                elif action == "reorder":
                    new_order = component_val.get("rank_order")
                    if new_order is not None and new_order != filtered_indexed:
                        map_idx = {filtered_indexed[i]: new_order[i] for i in range(len(filtered_indexed))}
                        updated_rank = [map_idx.get(idx, idx) for idx in st.session_state.rank_order]
                        st.session_state.rank_order = updated_rank
                        st.rerun()
            elif isinstance(component_val, list):
                new_order = component_val
                if new_order != filtered_indexed:
                    map_idx = {filtered_indexed[i]: new_order[i] for i in range(len(filtered_indexed))}
                    updated_rank = [map_idx.get(idx, idx) for idx in st.session_state.rank_order]
                    st.session_state.rank_order = updated_rank
                    st.rerun()
            display_items = []
        else:
            if sort_by == "Name":
                priced, unreleased = _split_coming_soon(indexed_filtered_items)
                priced.sort(key=lambda x: x[1].get("name", "").lower(), reverse=not sort_asc)
                unreleased.sort(key=lambda x: x[1].get("name", "").lower())  # always A-Z for Coming Soon
                display_items = priced + unreleased
            elif sort_by == "Price":
                priced, unreleased = _split_coming_soon(indexed_filtered_items)
                priced.sort(key=lambda x: _price_val(x[1]), reverse=not sort_asc)
                display_items = priced + unreleased
            elif sort_by == "Discount":
                priced, unreleased = _split_coming_soon(indexed_filtered_items)
                priced.sort(key=lambda x: x[1].get("discount_pct", 0), reverse=sort_asc)
                display_items = priced + unreleased
            elif sort_by == "Review Score":
                priced, unreleased = _split_coming_soon(indexed_filtered_items)
                priced.sort(key=lambda x: _review_val(x[1]), reverse=sort_asc)
                display_items = priced + unreleased
            else:
                display_items = indexed_filtered_items
        
        if sort_by == "Your Rank":
            pass
        else:
            # Render read-only list for other sort modes
            for rank_pos, (orig_idx, item) in enumerate(display_items):
                name = item.get("name", "Unknown Game")
                appid = item.get("appid")
                image_url = item.get("image") or ""
                pct = item.get("discount_pct", 0)
                current_price = item.get("current_price") or "Coming Soon"
                normal_price = item.get("normal_price") or "Coming Soon"
                lowest_price_ever = item.get("lowest_price_ever") or "Coming Soon"
                store_url = f"https://store.steampowered.com/app/{appid}"

                # Format discount badge
                if pct > 0:
                    discount_badge = f"""
                    <div style="background-color: #4c6b22; color: #a3cf06; padding: 4px 8px; font-weight: bold; border-radius: 2px; margin-right: 12px; font-size: 15px;">
                        -{pct}%
                    </div>
                    """
                    price_html = f"""
                    <div style="text-align: right; margin-right: 15px;">
                        <div style="font-size: 11px; text-decoration: line-through; color: #7a8b9d;">{normal_price}</div>
                        <div style="font-size: 16px; color: #a3cf06; font-weight: bold;">{current_price}</div>
                    </div>
                    """
                else:
                    discount_badge = f"""
                    <div style="background-color: #202b38; color: #7a8b9d; padding: 4px 8px; font-weight: normal; border-radius: 2px; margin-right: 12px; font-size: 13px;">
                        No discount
                    </div>
                    """
                    price_html = f"""
                    <div style="text-align: right; margin-right: 15px;">
                        <div style="font-size: 16px; color: #c7d5e0; font-weight: bold;">{current_price}</div>
                    </div>
                    """

                # Platforms & Deck badge formatting
                deck_html = ""
                deck_c = item.get("deck_compat", "unknown")
                if deck_c == "verified":
                    deck_html = '<span style="color: #a3cf06; background-color: #233c16; padding: 2px 6px; border-radius: 3px; font-size: 11px; font-weight: bold; margin-left: 10px;">✓ Deck Verified</span>'
                elif deck_c == "playable":
                    deck_html = '<span style="color: #e5a93b; background-color: #3b2b16; padding: 2px 6px; border-radius: 3px; font-size: 11px; font-weight: bold; margin-left: 10px;">⚠ Deck Playable</span>'

                demo_html = ""
                if item.get("has_demo"):
                    demo_html = '<span style="color: #66c0f4; background-color: #1b2838; border: 1px solid #3d6c8f; padding: 2px 6px; border-radius: 3px; font-size: 11px; font-weight: bold; margin-left: 10px;">Demo Available</span>'

                bundle_html = ""
                # bundles = item.get("steam_bundles", [])
                # if bundles:
                #     bundle_ids = ",".join([str(b.get("bundleid")) for b in bundles])
                #     bundle_names = ", ".join([b.get("name") for b in bundles])
                #     bundle_html = f'<a href="?view_bundle={bundle_ids}" target="_self" style="text-decoration: none;"><span style="color: #66c0f4; background-color: #1b2838; border: 1px solid #2d4157; padding: 2px 6px; border-radius: 3px; font-size: 11px; font-weight: bold; margin-left: 10px;" title="Also sold in: {bundle_names}">Bundle Available</span></a>'

                plat_list = []
                plat_dict = item.get("platforms", {})
                if plat_dict.get("windows"):
                    plat_list.append("Win")
                if plat_dict.get("mac"):
                    plat_list.append("Mac")
                if plat_dict.get("linux"):
                    plat_list.append("Linux")
                plat_str = " | ".join(plat_list) if plat_list else "Win"

                # Simple clean column-based row (No sorting controls since it's read-only)
                row_html = clean_html(f"""
                <div style="display: flex; background-color: #1a222b; border: 1px solid #2d3742; padding: 12px; margin-bottom: 12px; align-items: center; border-radius: 3px;">
                    <!-- Game capsule image (clickable) -->
                    <div style="flex-shrink: 0; margin-right: 18px;">
                        <a href="{store_url}" target="_blank" title="View on Steam">
                            <img src="{image_url}" style="width: 200px; height: auto; border-radius: 2px; display: block; border: 1px solid #3d4f62;" />
                        </a>
                    </div>
                    <!-- Game Details -->
                    <div style="flex-grow: 1;">
                        <div style="font-size: 18px; font-weight: bold; color: #ffffff; font-family: 'Motiva Sans', Sans-Serif;">{name}</div>
                        <div style="font-size: 12px; color: #7a8b9d; margin-top: 5px;">
                            <span style="color: #556a80; font-size: 11px; margin-right: 15px;">{plat_str}</span>
                            <a href="https://steamdb.info/app/{appid}/" target="_blank" style="color: #66c0f4; text-decoration: none; font-size: 12px; font-weight: bold;">🌐 View on SteamDB</a>
                            {deck_html}
                            {demo_html}
                            {bundle_html}
                        </div>
                    </div>
                    <!-- Pricing & Discount -->
                    <div style="display: flex; align-items: center; justify-content: flex-end; flex-shrink: 0; margin-left: 20px;">
                        {discount_badge}
                        {price_html}
                    </div>
                </div>
                """)
                st.markdown(row_html, unsafe_allow_html=True)



# FLOATING DRAGGABLE CHAT WINDOW WIDGET (Using Native Streamlit Chat Elements)
chat_container = st.container()

with chat_container:
    # Anchor class to find parent st.container div using JS
    st.markdown('<div class="chat-anchor"></div>', unsafe_allow_html=True)
    
    # Custom drag handle header
    st.markdown(clean_html("""
    <div class="chat-header-handle">
        <span>💬 Steam Chat Assistant</span>
        <span style="font-size: 10px; opacity: 0.6; font-weight: normal;">(Drag/Scale when Floating is enabled)</span>
    </div>
    """), unsafe_allow_html=True)

    # API Statuses panel
    llama_emoji = "✔️" if GROQ_API_KEY else "❌"
    twilio_emoji = "✔️" if TWILIO_ACCOUNT_SID else "❌"
    st.markdown(clean_html(f"""
    <div style="background-color: #171a21; padding: 6px 15px; border-bottom: 1px solid #2a475e; font-size: 12px; display: flex; gap: 15px; color: #7a8b9d; margin-bottom: 10px;">
        <span>Llama: {llama_emoji}</span>
        <span>Twilio: {twilio_emoji}</span>
    </div>
    """), unsafe_allow_html=True)

    # Native scrollable chat box
    with st.container(height=365):
        for msg in st.session_state.messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                
    # Capture prompt using native Streamlit chat input
    if prompt := st.chat_input("Ask Llama..."):
        st.session_state.messages.append({"role": "user", "content": prompt})
        # Rerun to show user message immediately
        st.rerun()

    # If the user has just sent a message but Llama hasn't replied yet, process it
    if st.session_state.messages and st.session_state.messages[-1]["role"] == "user":
        user_prompt = st.session_state.messages[-1]["content"]
        with st.spinner("Thinking..."):
            try:
                response = llama_agent.ask(user_prompt, user_id="dashboard")
            except Exception as e:
                response = f"Error: {e}"
        st.session_state.messages.append({"role": "assistant", "content": response})
        st.rerun()

    # Clear Chat History action button
    col_c1, col_c2 = st.columns([2, 8])
    with col_c1:
        if st.button("Clear Chat History", key="clear_chat_native", use_container_width=True):
            st.session_state.messages = []
            st.rerun()

# Register JS Observer & Drag Listener (Drag is active only when chat_mode is ON)
js_mode_flag = "true" if chat_mode else "false"

components.html("""
<script>
setTimeout(() => {
    const parentDoc = window.parent.document;
    
    // Locate innermost container of the chat anchor
    const anchor = parentDoc.querySelector('.chat-anchor');
    if (anchor) {
        const container = anchor.closest('div[data-testid="stVerticalBlock"]');
        if (container) {
            const isFloating = {js_mode_flag};
            if (isFloating) {
                // Apply floating styles
                container.style.position = "fixed";
                container.style.bottom = "20px";
                container.style.right = "20px";
                container.style.zIndex = "999999";
                container.style.width = "420px";
                container.style.height = "600px";
                container.style.backgroundColor = "#1b2838";
                container.style.border = "2px solid #2a475e";
                container.style.borderRadius = "5px";
                container.style.boxShadow = "0 10px 25px rgba(0,0,0,0.6)";
                container.style.resize = "both";
                container.style.overflow = "hidden";
                container.style.display = "flex";
                container.style.flexDirection = "column";
                container.style.padding = "0px";
                container.style.marginTop = "0px";
                container.style.marginBottom = "0px";
                
                // Set header drag interaction
                const handle = parentDoc.querySelector('[class*="chat-header-handle"]');
                let pos1 = 0, pos2 = 0, pos3 = 0, pos4 = 0;
                
                const dragMouseDown = (e) => {
                    e = e || window.parent.event;
                    e.preventDefault();
                    pos3 = e.clientX;
                    pos4 = e.clientY;
                    parentDoc.onmouseup = closeDragElement;
                    parentDoc.onmousemove = elementDrag;
                };
                
                const elementDrag = (e) => {
                    e = e || window.parent.event;
                    e.preventDefault();
                    pos1 = pos3 - e.clientX;
                    pos2 = pos4 - e.clientY;
                    pos3 = e.clientX;
                    pos4 = e.clientY;
                    
                    container.style.top = (container.offsetTop - pos2) + "px";
                    container.style.left = (container.offsetLeft - pos1) + "px";
                    container.style.bottom = "auto";
                    container.style.right = "auto";
                };
                
                const closeDragElement = () => {
                    parentDoc.onmouseup = null;
                    parentDoc.onmousemove = null;
                };
                
                if (handle) {
                    handle.onmousedown = dragMouseDown;
                }
            } else {
                // Apply clean inline card styles directly via JS to prevent stylesheet leaks
                container.style.position = "relative";
                container.style.bottom = "";
                container.style.right = "";
                container.style.zIndex = "";
                container.style.width = "100%";
                container.style.height = "auto";
                container.style.backgroundColor = "#1b2838";
                container.style.border = "1px solid #2a475e";
                container.style.borderRadius = "5px";
                container.style.boxShadow = "0 4px 10px rgba(0,0,0,0.4)";
                container.style.resize = "";
                container.style.overflow = "visible";
                container.style.display = "flex";
                container.style.flexDirection = "column";
                container.style.top = "";
                container.style.left = "";
                container.style.marginTop = "40px";
                container.style.marginBottom = "40px";
                container.style.padding = "20px";
            }
            
            // Auto-scroll chat box to bottom
            const chatBox = parentDoc.getElementById('chat-messages-box');
            if (chatBox) {
                chatBox.scrollTop = chatBox.scrollHeight;
            }
        }
    }
}, 1500);
</script>
""".replace("{js_mode_flag}", js_mode_flag), height=0)
