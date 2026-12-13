import unittest

import cik_to_ticker_mapping as mapping


class NormalizationTests(unittest.TestCase):
    def test_normalizes_cik(self):
        self.assertEqual(mapping.normalize_cik("0000320193"), "320193")
        self.assertEqual(mapping.normalize_cik(320193), "320193")

    def test_rejects_invalid_cik(self):
        with self.assertRaises(mapping.MappingError):
            mapping.normalize_cik("not-a-cik")

    def test_normalizes_ticker(self):
        self.assertEqual(mapping.normalize_ticker(" brk-b "), "BRK-B")
        self.assertIsNone(mapping.normalize_ticker(""))


class MappingBuildTests(unittest.TestCase):
    def test_build_contains_primary_and_details(self):
        primary, detailed, conflicts = mapping.build_mapping()
        self.assertGreater(len(primary), 20_000)
        self.assertEqual(set(primary), set(detailed))
        self.assertIn("320193", primary)
        self.assertEqual(primary["320193"], "AAPL")

        apple = detailed["320193"]
        self.assertIn("AAPL", apple["tickers"])
        self.assertEqual(apple["primary_ticker"], "AAPL")
        self.assertIn("Apple", " ".join(apple["names"]))


if __name__ == "__main__":
    unittest.main()
