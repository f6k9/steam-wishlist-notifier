"""Configuration handling — where a stray character silently broke delivery."""

import os

from services.env import sanitize_env
from services.paths import resolve_data_path


class TestSanitizeEnv:
    def test_strips_trailing_newline(self, clean_env):
        # GitHub Actions secrets routinely carry a trailing newline, which
        # became %0A inside the Telegram and Twilio URLs.
        clean_env.setenv("TELEGRAM_BOT_TOKEN", "123:ABC\n")
        assert sanitize_env(["TELEGRAM_BOT_TOKEN"]) == ["TELEGRAM_BOT_TOKEN"]
        assert os.environ["TELEGRAM_BOT_TOKEN"] == "123:ABC"

    def test_strips_carriage_return_and_spaces(self, clean_env):
        clean_env.setenv("STEAM_ID", "  76561199126366655\r\n")
        sanitize_env(["STEAM_ID"])
        assert os.environ["STEAM_ID"] == "76561199126366655"

    def test_strips_surrounding_quotes(self, clean_env):
        clean_env.setenv("TWILIO_ACCOUNT_SID", '"ACsid"')
        sanitize_env(["TWILIO_ACCOUNT_SID"])
        assert os.environ["TWILIO_ACCOUNT_SID"] == "ACsid"

    def test_leaves_clean_values_untouched(self, clean_env):
        clean_env.setenv("STEAM_API_KEY", "ABC123")
        assert sanitize_env(["STEAM_API_KEY"]) == []
        assert os.environ["STEAM_API_KEY"] == "ABC123"

    def test_ignores_absent_variables(self, clean_env):
        assert sanitize_env(["DOES_NOT_EXIST"]) == []

    def test_token_is_url_safe_after_cleaning(self, clean_env):
        clean_env.setenv("TELEGRAM_BOT_TOKEN", "123:ABC\n")
        sanitize_env(["TELEGRAM_BOT_TOKEN"])
        url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
        assert "\n" not in url and "%0A" not in url


class TestResolveDataPath:
    def test_container_path_relocates_on_windows(self, monkeypatch):
        # '/app/steam_data.db' resolves to C:\app\... on Windows, which split
        # application state across two databases.
        monkeypatch.setattr(os, "name", "nt")
        resolved = resolve_data_path("/app/steam_data.db", "steam_data.db")
        assert not resolved.startswith("/app")
        assert resolved.endswith("steam_data.db")

    def test_existing_c_app_directory_does_not_fool_detection(self, monkeypatch):
        # An earlier run may have created C:\app; existence alone must not be
        # read as "we are in the container".
        monkeypatch.setattr(os, "name", "nt")
        monkeypatch.setattr(os.path, "isdir", lambda p: True)
        assert not resolve_data_path("/app/steam_data.db", "steam_data.db").startswith("/app")

    def test_container_path_kept_on_posix_with_app_dir(self, monkeypatch):
        monkeypatch.setattr(os, "name", "posix")
        monkeypatch.setattr(os.path, "isdir", lambda p: p == "/app")
        assert resolve_data_path("/app/steam_data.db", "steam_data.db") == "/app/steam_data.db"

    def test_explicit_relative_path_is_respected(self, monkeypatch):
        monkeypatch.setattr(os, "name", "nt")
        assert resolve_data_path("steam_data.db", "steam_data.db") == "steam_data.db"

    def test_default_used_when_unset(self, monkeypatch):
        monkeypatch.setattr(os, "name", "nt")
        assert resolve_data_path(None, "steam_data.db").endswith("steam_data.db")
