"""Single source of truth for configuration.

Every setting was previously read with os.environ at the point of use, spread
across fifteen modules, each with its own default. That is how the container
path leaked into host runs and how a missing Telegram chat ID went unnoticed
until delivery failed. Values are read once here, normalised, and validated.
"""

import os
from dataclasses import dataclass, field

from services.env import load_env
from services.paths import resolve_data_path


def _get(name, default=None):
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _get_float(name, default):
    raw = _get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _get_int(name, default):
    raw = _get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Immutable snapshot of the application's configuration."""

    # Steam
    steam_id: str | None = None
    steam_api_key: str | None = None
    steam_cookie_secure: str | None = None

    # LLM (any OpenAI-compatible endpoint)
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "llama-3.3-70b-versatile"

    # WhatsApp via Twilio
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    from_whatsapp: str | None = None
    to_whatsapp: str | None = None

    # Telegram
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    # Discord
    discord_bot_token: str | None = None

    # Storage and logging
    db_path: str = "steam_data.db"
    discord_db_path: str = "discord_bot.db"
    log_dir: str = "logs"

    # Behaviour
    digest_max_deals: int = 12
    wishlist_truncation_tolerance: float = 0.8
    cheapshark_user_agent: str = (
        "SteamWishlistNotifier/1.0 (https://github.com/f6k9/steam-wishlist-notifier)"
    )
    cheapshark_request_interval: float = 0.4

    @classmethod
    def from_env(cls):
        """Builds settings from the environment, loading .env first if present."""
        load_env()

        # The LLM block keeps its own resolver: provider inference is more
        # involved than a plain lookup, and it is unit-tested separately.
        from services.llama_agent import resolve_llm_config

        llm_key, llm_url, llm_model = resolve_llm_config()

        return cls(
            steam_id=_get("STEAM_ID"),
            steam_api_key=_get("STEAM_API_KEY"),
            steam_cookie_secure=_get("STEAM_COOKIE_SECURE"),
            llm_api_key=llm_key,
            llm_base_url=llm_url,
            llm_model=llm_model,
            twilio_account_sid=_get("TWILIO_ACCOUNT_SID"),
            twilio_auth_token=_get("TWILIO_AUTH_TOKEN"),
            from_whatsapp=_get("FROM_WHATSAPP"),
            to_whatsapp=_get("TO_WHATSAPP"),
            telegram_bot_token=_get("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=_get("TELEGRAM_CHAT_ID"),
            discord_bot_token=_get("DISCORD_BOT_TOKEN"),
            db_path=resolve_data_path(_get("DB_PATH"), "steam_data.db"),
            discord_db_path=resolve_data_path(_get("DISCORD_DB_PATH"), "discord_bot.db"),
            log_dir=resolve_data_path(_get("LOG_DIR"), "logs"),
            digest_max_deals=_get_int("DIGEST_MAX_DEALS", 12),
            wishlist_truncation_tolerance=_get_float("WISHLIST_TRUNCATION_TOLERANCE", 0.8),
            cheapshark_user_agent=_get(
                "CHEAPSHARK_USER_AGENT",
                cls.cheapshark_user_agent,
            ),
            cheapshark_request_interval=_get_float("CHEAPSHARK_REQUEST_INTERVAL", 0.4),
        )

    # -- capability checks -------------------------------------------------
    # Channels are enabled by what is configured, so a partially filled set of
    # credentials should read as "not configured" rather than fail at send time.

    @property
    def whatsapp_configured(self) -> bool:
        return all(
            (
                self.twilio_account_sid,
                self.twilio_auth_token,
                self.from_whatsapp,
                self.to_whatsapp,
            )
        )

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    @property
    def discord_configured(self) -> bool:
        return bool(self.discord_bot_token)

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key)

    def describe(self) -> str:
        """One-line summary safe to log: names what is on, never a secret."""
        enabled = [
            name
            for name, on in (
                ("whatsapp", self.whatsapp_configured),
                ("telegram", self.telegram_configured),
                ("discord", self.discord_configured),
                ("llm", self.llm_configured),
            )
            if on
        ]
        return (
            f"steam_id={'set' if self.steam_id else 'MISSING'} "
            f"model={self.llm_model} "
            f"db={self.db_path} "
            f"enabled={','.join(enabled) or 'none'}"
        )

    def problems(self, require_channel=True) -> list:
        """Returns human-readable configuration problems, empty when usable."""
        issues = []

        if not self.steam_id:
            issues.append("STEAM_ID is not set; the wishlist cannot be fetched.")

        if require_channel and not (self.whatsapp_configured or self.telegram_configured):
            issues.append(
                "No notification channel is fully configured. WhatsApp needs "
                "TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, FROM_WHATSAPP and "
                "TO_WHATSAPP; Telegram needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID."
            )

        # A partially configured channel is nearly always a mistake, so name it
        # even though the run can continue on the other channel.
        if self.twilio_account_sid and not self.whatsapp_configured:
            issues.append("Twilio is partly configured; WhatsApp will be skipped.")
        if self.telegram_bot_token and not self.telegram_chat_id:
            issues.append("TELEGRAM_BOT_TOKEN is set but TELEGRAM_CHAT_ID is missing.")

        return issues


_settings: Settings | None = None


def get_settings(refresh: bool = False) -> Settings:
    """Returns the process-wide settings, building them on first use."""
    global _settings
    if _settings is None or refresh:
        _settings = Settings.from_env()
    return _settings
