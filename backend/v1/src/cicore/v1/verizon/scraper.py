import asyncio
import json
from logging import getLogger
import os

from cicore.v1 import getProxy, getOutPath, Deal, PhoneVariant, \
    CATEGORY_FILE_MAP, _scrape
from cicore.v1.verizon import CARRIER, URLS as VERIZON_URLS
from crawl4ai.async_configs import CrawlerRunConfig
from crawl4ai.extraction_strategy import LLMExtractionStrategy

logger = getLogger(__name__)


async def _scrapeDeals(url, crawler, category="deals"):
    assert category == "deals"
    deals_details_strategy = LLMExtractionStrategy(
        schema=Deal.model_json_schema(),
        instruction=("Extract the complete list of current Verizon deals and promotions, including the deal name,"
                     "brand (e.g. Apple, Google, Mototola, Samsung), carrier offering the deal(e.g. Verizon). "
                     "The output is list of Deals as JSON array where each Deal matches schema.")
    )

    result = await crawler.arun(
        url=url,
        config=CrawlerRunConfig(extraction_strategy=deals_details_strategy, wait_until="domcontentloaded", scan_full_page=True),
        timeout=600000
    )
           
    deals_data = []
        
    if result.success:
        try:
            extracted_data = json.loads(result.extracted_content)
            logger.info(f"{CARRIER}:{category} collected from {url}")
            # FIX: Handle cases where the LLM returns a list directly or the full container dict
            if isinstance(extracted_data, dict):
                deals_data.extend(extracted_data.get(category, []))
            elif isinstance(extracted_data, list):
                deals_data.extend(extracted_data)
            logger.info(f"Extracted {len(deals_data)} phone variants for {category}")
        except json.JSONDecodeError as e:
            logger.error(f"Error decoding JSON for {CARRIER}:{category} from {url}", e)
        except Exception as e:
            logger.error(f"Error parsing data for {CARRIER}:{category} from {url}", e)
    else:
        logger.info(f"Error scraping deals for {CARRIER}:{category} from {url}: {result.error_message}")
    return deals_data


async def _scrapeDevices(url, crawler, category="devices"):
    assert category == "devices"
    phone_detail_strategy = LLMExtractionStrategy(
            schema=PhoneVariant.model_json_schema(),
            instruction=(
                "From the list of phones on this page, extract all the devices. For each device, identify all "
                "available color and storage size configurations, their full price, carrier, category, brand, model, family., availability "
                "Each unique combination of Brand, Model, Color, and Storage should be listed as a separate PhoneVariant. "
                "Return the list of phone variants as JSON array where each variant matches schema"
                "Ensure prices include currency/unit (e.g., '$999.99' or '$27.78/mo'). "
            ),
            extraction_type="schema",
            chunk_token_threshold=1000,
            overlap_rate=0.0,
            apply_chunking=True,
            input_format="markdown",  # or "html", "fit_markdown"
            extra_args={"temperature": 0.0, "max_tokens": 800}
        )
    result = await crawler.arun(
            url=url,
            config=CrawlerRunConfig(
                extraction_strategy=phone_detail_strategy,
                wait_until="domcontentloaded",
                scan_full_page=True
            ),
            timeout=600000  # 5 minutes
        )
        
    phone_data = []
    if result.success:
        try:
            extracted_data = json.loads(result.extracted_content)
            logger.info(f"{CARRIER}:{category} collected from {url}")
            # Flattens the nested data: checks if it's the container dict or a direct list
            if isinstance(extracted_data, dict) and 'variants' in extracted_data:
                phone_data.extend(extracted_data.get('variants', []))
            elif isinstance(extracted_data, list):
                phone_data.extend(extracted_data)
            logger.info(f"Extracted {len(phone_data)} phone variants for {category}")
        except json.JSONDecodeError as e:
            logger.error(f"Error decoding JSON for {CARRIER}:{category} from {url}", e)
        except Exception as e:
            logger.error(f"Error parsing data for {CARRIER}:{category} from {url}", e)
    else:
        logger.info(f"Error scraping deals for {CARRIER}:{category} from {url}: {result.error_message}")
    return phone_data


def scrapeForCategory(cities:list, category:str):
    asyncio.run(_scrape(CARRIER, VERIZON_URLS, cities, category, _scrapeDeals, _scrapeDevices))
