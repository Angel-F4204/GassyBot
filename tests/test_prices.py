import unittest
from datetime import datetime, timedelta, timezone

import places


def price(amount, hours_old):
    updated = datetime.now(timezone.utc) - timedelta(hours=hours_old)
    return {"price": amount, "days_ago": int(hours_old // 24), "updated": updated.strftime("%Y-%m-%dT%H:%M:%SZ")}


class OutdatedPrices(unittest.TestCase):
    def test_over_three_days_is_outdated(self):
        self.assertFalse(places.is_outdated(price(3, 71)))
        self.assertTrue(places.is_outdated(price(3, 73)))

    def test_unknown_age_is_outdated(self):
        self.assertTrue(places.is_outdated({"price": 3, "days_ago": None, "updated": None}))

    def test_old_price_does_not_win_cheapest(self):
        stations = [{"id": "old", "prices": {"Regular": price(2.79, 24 * 12)}},
                    {"id": "fresh", "prices": {"Regular": price(3.05, 2)}},
                    {"id": "none", "prices": {}}]
        self.assertEqual([s["id"] for s in places.cheapest(stations)], ["fresh", "old"])


if __name__ == "__main__":
    unittest.main()
