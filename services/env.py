"""Loads the project's .env file into os.environ for local runs.

In Docker the variables are injected by the runtime (--env-file / compose), so
this is a no-op there. Existing environment variables always win, which keeps
container deployments authoritative over a stale local .env.
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Credentials and identifiers that end up in URLs, HTTP headers or cookies. A
# stray newline — easily pasted into a GitHub Actions secret box — turns into
# %0A in a URL or an "invalid header value" error rather than a clear failure.
CONFIG_KEYS = (
    "STEAM_ID",
    "STEAM_API_KEY",
    "STEAM_COOKIE_SECURE",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "LLM_PROVIDER",
    "OPENAI_BASE_URL",
    "OPENAI_MODEL",
    "LLAMA_API_URL",
    "LLAMA_MODEL",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "FROM_WHATSAPP",
    "TO_WHATSAPP",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "DISCORD_BOT_TOKEN",
    "DB_PATH",
    "DISCORD_DB_PATH",
    "LOG_DIR",
    "PORT",
)


def sanitize_env(keys=CONFIG_KEYS) -> list:
    """Strips surrounding whitespace and quotes from configuration variables.

    Returns the names that needed cleaning, so callers can log the surprise.
    """
    cleaned = []
    for key in keys:
        raw = os.environ.get(key)
        if raw is None:
            continue
        value = raw.strip().strip('"').strip("'").strip()
        if value != raw:
            os.environ[key] = value
            cleaned.append(key)
    return cleaned


def load_env(path=None) -> bool:
    """Populates os.environ from .env, then normalises configuration values.

    Sanitising runs even when there is no .env file, since the values may come
    from the environment directly (Docker, GitHub Actions).
    """
    env_path = Path(path) if path else PROJECT_ROOT / ".env"
    found = env_path.exists()

    if found:
        loaded = False
        try:
            from dotenv import load_dotenv
            load_dotenv(env_path, override=False)
            loaded = True
        except ImportError:
            pass

        if not loaded:
            # Fallback parser so the project still runs without python-dotenv.
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

    cleaned = sanitize_env()
    if cleaned:
        # Worth surfacing: a pasted newline in a secret otherwise fails much
        # later as a %0A in a URL or an invalid HTTP header.
        from services.app_logger import get_logger

        get_logger(__name__).warning(
            "Stripped stray whitespace/quotes from: " + ", ".join(cleaned)
        )

    return found
