"""Loads the project's .env file into os.environ for local runs.

In Docker the variables are injected by the runtime (--env-file / compose), so
this is a no-op there. Existing environment variables always win, which keeps
container deployments authoritative over a stale local .env.
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_env(path=None) -> bool:
    """Populates os.environ from .env. Returns True if a file was found."""
    env_path = Path(path) if path else PROJECT_ROOT / ".env"
    if not env_path.exists():
        return False

    try:
        from dotenv import load_dotenv
        load_dotenv(env_path, override=False)
        return True
    except ImportError:
        pass

    # Fallback parser so the project still runs without python-dotenv installed.
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)
    return True
