import unittest

from pocket_feed import PocketOptionFeed


class PocketOptionLiveTickTests(unittest.TestCase):
    def setUp(self):
        self.feed = PocketOptionFeed(
            url="", auth_json="", on_tick=lambda *args: None,
            asset="EURUSD_otc", period=10,
        )

    def test_update_stream_positional_tick_row(self):
        payload = [["EURUSD_otc", 1_797_799_244.797, 1.05035]]
        self.assertEqual(
            self.feed._extract_event("updateStream", payload),
            ("EURUSD_otc", 1.05035, 1_797_799_244.797),
        )

    def test_update_stream_json_bytes_tick_row(self):
        payload = b'[["EURUSD_otc",1797799244.797,1.05035]]'
        self.assertEqual(
            self.feed._extract_event("updateStream", payload),
            ("EURUSD_otc", 1.05035, 1_797_799_244.797),
        )

    def test_update_stream_nested_positional_tick_row(self):
        payload = {"data": [["EURUSD_otc", 1_797_799_245.299, 1.05036]]}
        self.assertEqual(
            self.feed._extract_event("updateStream", payload),
            ("EURUSD_otc", 1.05036, 1_797_799_245.299),
        )

    def test_ignores_other_market_tick(self):
        payload = [["GBPUSD_otc", 1_797_799_244.797, 1.27035]]
        self.assertIsNone(self.feed._extract_event("updateStream", payload))


if __name__ == "__main__":
    unittest.main()
