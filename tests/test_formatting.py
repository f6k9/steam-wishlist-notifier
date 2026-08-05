"""Message formatting: price strings and Telegram's fragile Markdown dialect."""

from services.notifier import TelegramNotifier
from services.steam_client import SteamClient

clean = TelegramNotifier.to_telegram_markdown


class TestTelegramMarkdown:
    def test_double_asterisk_becomes_single(self):
        assert clean("**DOOM Eternal**") == "*DOOM Eternal*"

    def test_heading_becomes_bold(self):
        assert clean("## Deals") == "*Deals*"

    def test_bullet_markers_are_removed(self):
        # A leading '* ' is not bold, but it makes the asterisk count odd and
        # takes the whole message down with it.
        out = clean("* **DOOM** is 67% off\n* **Split Fiction** is 35% off")
        assert not any(line.startswith("* ") for line in out.splitlines())
        assert out.count("*") % 2 == 0

    def test_dash_bullets_are_removed(self):
        assert clean("- first\n- second") == "first\nsecond"

    def test_unpaired_asterisk_is_stripped(self):
        # Telegram rejects the entire message on an unclosed entity, so losing
        # the styling is the correct trade.
        assert "*" not in clean("*DOOM Eternal is 67% off")

    def test_unpaired_underscore_is_stripped(self):
        assert "_" not in clean("_almost italic")

    def test_valid_bold_survives(self):
        out = clean("*DOOM Eternal* - 67% off\n39.27 SR (was 119.00 SR)")
        assert out.startswith("*DOOM Eternal*")

    def test_blank_line_runs_collapse(self):
        assert clean("a\n\n\n\n\nb") == "a\n\nb"

    def test_real_broken_digest_is_repaired(self):
        broken = (
            "Hello\n"
            "* **DOOM Eternal** is 67% off at 39.27 SR\n"
            "* **Split Fiction** is 35% off at 122.85 SR"
        )
        out = clean(broken)
        assert "**" not in out
        assert out.count("*") % 2 == 0
        assert "DOOM Eternal" in out and "Split Fiction" in out


class TestFormatPriceSar:
    # Pure string handling: no network, no configuration, no instance needed.
    fmt = staticmethod(SteamClient.format_price_sar)

    def test_strips_currency_suffix(self):
        assert self.fmt("34.95 SR") == "34.95 SR"

    def test_whole_numbers_lose_decimals(self):
        assert self.fmt("119.00 SR") == "119 SR"

    def test_handles_thousands_separator(self):
        assert self.fmt("1,299.50 SAR") == "1299.50 SR"

    def test_free_is_preserved(self):
        assert self.fmt("Free") == "Free"

    def test_coming_soon_is_passed_through(self):
        assert self.fmt("Coming Soon (Expected: Q4 2026)").startswith("Coming Soon")

    def test_empty_becomes_coming_soon(self):
        assert self.fmt("") == "Coming Soon"
        assert self.fmt(None) == "Coming Soon"
