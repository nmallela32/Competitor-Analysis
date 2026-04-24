import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "src" / "cicore" / "v1" / "url_utils.py"
SPEC = spec_from_file_location("url_utils", MODULE_PATH)
url_utils = module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(url_utils)

canonicalize_competitor_url = url_utils.canonicalize_competitor_url
dedupe_url_entries = url_utils.dedupe_url_entries


class UrlUtilsTests(unittest.TestCase):
    def test_canonicalize_competitor_url_normalizes_case_query_fragment_and_trailing_slash(self):
        self.assertEqual(
            canonicalize_competitor_url("HTTPS://Example.COM/phones/iphone-16/?ref=abc#top"),
            "https://example.com/phones/iphone-16",
        )

    def test_dedupe_url_entries_preserves_first_item_and_normalizes_dict_urls(self):
        links = [
            {"url": "https://example.com/phones/iphone-16?x=1", "name": "First"},
            {"url": "https://EXAMPLE.com/phones/iphone-16/", "name": "Duplicate"},
            {"url": "https://example.com/phones/pixel-9", "name": "Pixel"},
        ]

        self.assertEqual(
            dedupe_url_entries(links),
            [
                {"url": "https://example.com/phones/iphone-16", "name": "First"},
                {"url": "https://example.com/phones/pixel-9", "name": "Pixel"},
            ],
        )

    def test_dedupe_url_entries_removes_blank_and_duplicate_string_urls(self):
        self.assertEqual(
            dedupe_url_entries(
                [
                    "",
                    "https://example.com/a/",
                    "https://example.com/a?b=1",
                    "https://example.com/b",
                ]
            ),
            [
                "https://example.com/a",
                "https://example.com/b",
            ],
        )


if __name__ == "__main__":
    unittest.main()
