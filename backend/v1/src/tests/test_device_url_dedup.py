import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = Path(__file__).resolve().parents[1] / "cicore" / "v1" / "url_utils.py"
SPEC = importlib.util.spec_from_file_location("url_utils", MODULE_PATH)
URL_UTILS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(URL_UTILS)

dedupe_device_urls = URL_UTILS.dedupe_device_urls


class DeviceURLDedupTests(unittest.TestCase):
    def test_dedupes_string_urls_after_normalization(self):
        urls = [
            "https://example.com/phones/iphone-17/",
            " https://example.com/phones/iphone-17#details ",
            "https://EXAMPLE.com/phones/iphone-17",
        ]

        self.assertEqual(
            dedupe_device_urls(urls),
            ["https://example.com/phones/iphone-17"],
        )

    def test_dedupes_dict_urls_and_preserves_first_item(self):
        urls = [
            {"url": "https://example.com/device/pixel-10/", "name": "Pixel 10"},
            {"url": "https://example.com/device/pixel-10#specs", "name": "Duplicate"},
        ]

        self.assertEqual(
            dedupe_device_urls(urls),
            [{"url": "https://example.com/device/pixel-10", "name": "Pixel 10"}],
        )

    def test_keeps_distinct_query_urls(self):
        urls = [
            "https://example.com/device/iphone?storage=128gb",
            "https://example.com/device/iphone?storage=256gb",
        ]

        self.assertEqual(dedupe_device_urls(urls), urls)


if __name__ == "__main__":
    unittest.main()
