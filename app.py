import streamlit as st
import streamlit.components.v1 as components
import json
import os
import pandas as pd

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

# Import backend variables and functions
from main import get_steam_wishlist, ask_llama_agent, STEAM_ID, GROQ_API_KEY, TWILIO_ACCOUNT_SID

# Load wishlist data
def load_wishlist(force_refresh=False):
    if "wishlist" not in st.session_state or force_refresh:
        with st.spinner("Retrieving wishlist data from Steam..."):
            st.session_state.wishlist = get_steam_wishlist(STEAM_ID)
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
        # Calculate metrics
        discount_count = sum(1 for item in wishlist_items if item.get("discount_pct", 0) > 0)
        
        # Display Metrics
        m1, m2, m3 = st.columns(3)
        m1.metric("Total Games", len(wishlist_items))
        m2.metric("Games On Sale", discount_count)
        m3.metric("Local Currency", "SAR (Saudi Riyal)")
        
        st.markdown("<br>", unsafe_allow_html=True)
        
        # Render Steam wishlist layout
        for item in wishlist_items:
            name = item.get("name", "Unknown Game")
            appid = item.get("appid")
            image_url = item.get("image") or ""
            pct = item.get("discount_pct", 0)
            current_price = item.get("current_price") or "Coming Soon"
            normal_price = item.get("normal_price") or "Coming Soon"
            lowest_price_ever = item.get("lowest_price_ever") or "Coming Soon"
            store_url = f"https://store.steampowered.com/app/{appid}"
            
            # Format discount representation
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
                
            # Render Row HTML (passed through clean_html to prevent plaintext display bug)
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
                        <a href="https://steamdb.info/app/{appid}/" target="_blank" style="color: #66c0f4; text-decoration: none; font-size: 12px; font-weight: bold;">🌐 View All-Time Low on SteamDB</a>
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
                response = ask_llama_agent(user_prompt)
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
