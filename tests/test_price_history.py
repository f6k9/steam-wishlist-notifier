"""Historical-low derivation, including the regional currency conversion."""

import pytest

from services.price_history import PriceHistoryManager


class FakeCheapShark:
    """Stands in for the API, including its failure modes."""

    def __init__(self, deals=None, details=None):
        self._deals = deals if deals is not None else []
        self._details = details if details is not None else {}

    def get_game_deals(self, appid):
        return self._deals

    def get_game_details_by_id(self, game_id):
        return self._details


@pytest.fixture(autouse=True)
def isolated_db(monkeypatch, tmp_path):
    """Keeps the tests off the real database."""
    store = {}
    monkeypatch.setattr("services.price_history.db.get_price_low", lambda appid: store.get(appid))
    monkeypatch.setattr(
        "services.price_history.db.set_price_low",
        lambda appid, price: store.__setitem__(appid, price),
    )
    return store


class TestParsePrice:
    def test_extracts_number(self):
        assert PriceHistoryManager._parse_price("249.00 SR") == 249.0

    def test_ignores_thousands_separator(self):
        assert PriceHistoryManager._parse_price("1,299.00 SR") == 1299.0

    def test_returns_none_for_text(self):
        assert PriceHistoryManager._parse_price("Coming Soon") is None

    def test_returns_none_for_empty(self):
        assert PriceHistoryManager._parse_price(None) is None
        assert PriceHistoryManager._parse_price("") is None

    def test_zero_is_rejected(self):
        # A zero full price would make the conversion ratio explode.
        assert PriceHistoryManager._parse_price("0.00 SR") is None


class TestHistoricalLow:
    def test_scales_us_low_by_local_price_ratio(self, isolated_db):
        # ELDEN RING: $29.95 low against a $59.99 US list, 249 SR locally.
        manager = PriceHistoryManager(
            cheapshark_client=FakeCheapShark(
                deals=[{"gameID": "236717", "storeID": "1", "normalPrice": "59.99"}],
                details={"cheapestPriceEver": {"price": "29.95"}},
            )
        )
        low = manager.get_historical_low(1245620, "249.00 SR", "249.00 SR")
        assert low.endswith("SR")
        assert 120 < float(low.split()[0]) < 130

    def test_falls_back_to_current_price_when_api_empty(self, isolated_db):
        # The old failure mode: CheapShark rejected the request and every game
        # reported its current price as the all-time low.
        manager = PriceHistoryManager(cheapshark_client=FakeCheapShark(deals=[]))
        assert manager.get_historical_low(999, "100.00 SR", "100.00 SR") == "100.00 SR"

    def test_stored_low_is_reused(self, isolated_db):
        isolated_db[1245620] = "124.31 SR"
        manager = PriceHistoryManager(cheapshark_client=FakeCheapShark(deals=[]))
        assert manager.get_historical_low(1245620, "249.00 SR", "249.00 SR") == "124.31 SR"

    def test_new_lower_price_replaces_stored_low(self, isolated_db):
        isolated_db[555] = "100.00 SR"
        manager = PriceHistoryManager(cheapshark_client=FakeCheapShark(deals=[]))
        assert manager.get_historical_low(555, "80.00 SR", "160.00 SR") == "80.00 SR"
        assert isolated_db[555] == "80.00 SR"

    def test_higher_current_price_does_not_raise_the_low(self, isolated_db):
        isolated_db[555] = "80.00 SR"
        manager = PriceHistoryManager(cheapshark_client=FakeCheapShark(deals=[]))
        assert manager.get_historical_low(555, "160.00 SR", "160.00 SR") == "80.00 SR"

    def test_unpriced_game_is_passed_through(self, isolated_db):
        manager = PriceHistoryManager(cheapshark_client=FakeCheapShark(deals=[]))
        assert manager.get_historical_low(1, "Coming Soon", "Coming Soon") == "Coming Soon"

    def test_api_exception_does_not_propagate(self, isolated_db):
        class Boom:
            def get_game_deals(self, appid):
                raise RuntimeError("network down")

        manager = PriceHistoryManager(cheapshark_client=Boom())
        assert manager.get_historical_low(7, "50.00 SR", "50.00 SR") == "50.00 SR"
