import logging
import os
from logging.handlers import RotatingFileHandler

from services.paths import resolve_data_path

LOG_DIR = resolve_data_path(os.environ.get("LOG_DIR"), "logs")
LOG_FILE = os.path.join(LOG_DIR, "app.log")

_configured_loggers: set = set()


def get_logger(name: str) -> logging.Logger:
    """Returns a named logger with a console handler and a rotating file handler.

    Console output keeps docker logs working as before.
    File output survives container restarts via the host volume mount.
    """
    logger = logging.getLogger(name)

    if name in _configured_loggers:
        return logger

    _configured_loggers.add(name)
    logger.setLevel(logging.DEBUG)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler — keeps docker logs output intact
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(formatter)
    logger.addHandler(ch)

    # Rotating file handler — 5 MB per file, 3 backups
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        fh = RotatingFileHandler(
            LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(formatter)
        logger.addHandler(fh)
    except Exception as e:
        logger.warning(f"Could not set up rotating file log handler: {e}")

    return logger
