import unittest
import sys
import types


def _install_dependency_stubs():
    crawl4ai = types.ModuleType("crawl4ai")
    crawl4ai.AsyncWebCrawler = object
    sys.modules.setdefault("crawl4ai", crawl4ai)

    crawl4ai_async_configs = types.ModuleType("crawl4ai.async_configs")
    crawl4ai_async_configs.BrowserConfig = object
    sys.modules.setdefault("crawl4ai.async_configs", crawl4ai_async_configs)

    langchain_google_genai = types.ModuleType("langchain_google_genai")
    sys.modules.setdefault("langchain_google_genai", langchain_google_genai)
    langchain_google_genai_embeddings = types.ModuleType("langchain_google_genai.embeddings")
    langchain_google_genai_embeddings.GoogleGenerativeAIEmbeddings = object
    sys.modules.setdefault("langchain_google_genai.embeddings", langchain_google_genai_embeddings)

    langchain_openai = types.ModuleType("langchain_openai")
    langchain_openai.ChatOpenAI = object
    langchain_openai.OpenAIEmbeddings = object
    sys.modules.setdefault("langchain_openai", langchain_openai)

    openai = types.ModuleType("openai")
    openai.OpenAI = object
    sys.modules.setdefault("openai", openai)


_install_dependency_stubs()

from cicore.v1 import filterDeviceURLs


class FilterDeviceURLsTests(unittest.TestCase):
    def test_dedupes_plain_string_urls_while_preserving_first_seen_order(self):
        urls = [
            "https://example.com/device-1",
            " https://example.com/device-1/ ",
            "https://example.com/device-2#details",
            "https://example.com/device-2",
        ]

        self.assertEqual(
            filterDeviceURLs(urls),
            [
                "https://example.com/device-1",
                "https://example.com/device-2#details",
            ],
        )

    def test_dedupes_dict_urls_before_keyword_filtering(self):
        urls = [
            {"name": "first", "url": "https://www.verizon.com/smartphones/iphone-16"},
            {"name": "dupe", "url": "https://www.verizon.com/smartphones/iphone-16/"},
            {"name": "keep", "url": "https://www.verizon.com/smartphones/pixel-9"},
            {"name": "skip", "url": "https://www.verizon.com/accessories/case"},
        ]

        self.assertEqual(
            filterDeviceURLs(urls, [["smartphones"]]),
            [
                {"name": "first", "url": "https://www.verizon.com/smartphones/iphone-16"},
                {"name": "keep", "url": "https://www.verizon.com/smartphones/pixel-9"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
