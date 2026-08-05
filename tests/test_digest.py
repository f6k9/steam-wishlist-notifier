"""Digest assembly: which deals are reported, and how the overflow is counted."""

import pytest

from services.monitor import WishlistMonitor


class FakeSteamClient:
    """Only format_price_sar is exercised by build_sale_items."""

    @staticmethod
    def format_price_sar(value):
        return value or "Coming Soon"


def game(appid, name, discount, current="10.00 SR", normal="20.00 SR"):
    return {
        "appid": appid,
        "name": name,
        "discount_pct": discount,
        "current_price": current,
        "normal_price": normal,
        "lowest_price_ever": "5.00 SR",
    }


@pytest.fixture
def monitor():
    return WishlistMonitor(
        steam_client=FakeSteamClient(),
        notifier=None,
        steam_id="123",
        max_listed_deals=3,
    )


class TestBuildSaleItems:
    def test_only_discounted_games_are_included(self, monitor):
        blocks, remaining = monitor.build_sale_items(
            [game(1, "On Sale", 50), game(2, "Full Price", 0)]
        )
        assert len(blocks) == 1
        assert "On Sale" in blocks[0]
        assert remaining == 0

    def test_empty_wishlist_yields_nothing(self, monitor):
        assert monitor.build_sale_items([]) == ([], 0)

    def test_no_discounts_yields_nothing(self, monitor):
        assert monitor.build_sale_items([game(1, "Full", 0)]) == ([], 0)

    def test_block_contains_price_discount_and_link(self, monitor):
        blocks, _ = monitor.build_sale_items([game(782330, "DOOM Eternal", 67, "39.27 SR", "119 SR")])
        block = blocks[0]
        assert "DOOM Eternal" in block
        assert "67%" in block
        assert "39.27 SR" in block
        assert "https://store.steampowered.com/app/782330" in block

    def test_overflow_is_counted_not_dropped_silently(self, monitor):
        # The digest listed five games and lost the rest without a trace; the
        # remainder must be reported back to the caller.
        games = [game(i, f"Game {i}", 50) for i in range(5)]
        blocks, remaining = monitor.build_sale_items(games)
        assert len(blocks) == 3
        assert remaining == 2

    def test_overflow_note_is_not_inside_the_blocks(self, monitor):
        # It is appended after the model writes the digest, because a model
        # told to avoid closing sentences deletes it.
        games = [game(i, f"Game {i}", 50) for i in range(5)]
        blocks, _ = monitor.build_sale_items(games)
        assert not any("more" in b and "wishlist" in b for b in blocks)

    def test_limit_is_configurable(self):
        monitor = WishlistMonitor(
            steam_client=FakeSteamClient(), notifier=None, steam_id="1", max_listed_deals=10
        )
        blocks, remaining = monitor.build_sale_items([game(i, f"G{i}", 50) for i in range(9)])
        assert len(blocks) == 9
        assert remaining == 0

    def test_missing_name_falls_back_to_appid(self, monitor):
        entry = game(999, None, 50)
        del entry["name"]
        blocks, _ = monitor.build_sale_items([entry])
        assert "999" in blocks[0]
