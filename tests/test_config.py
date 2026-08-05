"""Settings: capability detection and the problems it reports at startup."""

from services.config import Settings


class TestChannelDetection:
    def test_whatsapp_needs_all_four_values(self):
        partial = Settings(twilio_account_sid="AC", twilio_auth_token="tok")
        assert not partial.whatsapp_configured

        complete = Settings(
            twilio_account_sid="AC",
            twilio_auth_token="tok",
            from_whatsapp="whatsapp:+1",
            to_whatsapp="whatsapp:+2",
        )
        assert complete.whatsapp_configured

    def test_telegram_needs_token_and_chat_id(self):
        # The chat ID was the piece missing in the first scheduled run.
        assert not Settings(telegram_bot_token="123:ABC").telegram_configured
        assert Settings(telegram_bot_token="123:ABC", telegram_chat_id="42").telegram_configured

    def test_llm_configured_follows_the_key(self):
        assert not Settings().llm_configured
        assert Settings(llm_api_key="gsk_x").llm_configured


class TestProblems:
    def test_missing_steam_id_is_reported(self):
        problems = Settings(telegram_bot_token="t", telegram_chat_id="c").problems()
        assert any("STEAM_ID" in p for p in problems)

    def test_missing_every_channel_is_reported(self):
        problems = Settings(steam_id="123").problems()
        assert any("No notification channel" in p for p in problems)

    def test_partial_telegram_is_called_out(self):
        problems = Settings(
            steam_id="123",
            twilio_account_sid="AC",
            twilio_auth_token="tok",
            from_whatsapp="whatsapp:+1",
            to_whatsapp="whatsapp:+2",
            telegram_bot_token="123:ABC",
        ).problems()
        assert any("TELEGRAM_CHAT_ID" in p for p in problems)

    def test_partial_twilio_is_called_out(self):
        problems = Settings(
            steam_id="123",
            telegram_bot_token="t",
            telegram_chat_id="c",
            twilio_account_sid="AC",
        ).problems()
        assert any("Twilio is partly configured" in p for p in problems)

    def test_fully_configured_has_no_problems(self):
        assert Settings(steam_id="123", telegram_bot_token="t", telegram_chat_id="c").problems() == []


class TestDescribe:
    def test_never_leaks_a_secret(self):
        summary = Settings(
            steam_id="76561199126366655",
            llm_api_key="gsk_supersecret",
            telegram_bot_token="123:SECRET",
            telegram_chat_id="42",
        ).describe()
        assert "gsk_supersecret" not in summary
        assert "SECRET" not in summary
        assert "telegram" in summary

    def test_flags_missing_steam_id(self):
        assert "MISSING" in Settings().describe()
