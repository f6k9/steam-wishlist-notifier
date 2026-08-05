import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

CONFIG_VARS = (
    "STEAM_ID", "STEAM_API_KEY", "STEAM_COOKIE_SECURE",
    "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_PROVIDER",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL",
    "GROQ_API_KEY", "LLAMA_API_URL", "LLAMA_MODEL",
    "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "FROM_WHATSAPP", "TO_WHATSAPP",
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "DISCORD_BOT_TOKEN",
    "DB_PATH", "DISCORD_DB_PATH", "LOG_DIR", "DIGEST_MAX_DEALS",
    "WISHLIST_TRUNCATION_TOLERANCE",
)


@pytest.fixture
def clean_env(monkeypatch):
    """Removes every configuration variable so a test starts from nothing.

    Without this, whatever is in the developer's real .env leaks into the
    assertions and the suite passes locally but fails in CI (or vice versa).
    """
    for name in CONFIG_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch
