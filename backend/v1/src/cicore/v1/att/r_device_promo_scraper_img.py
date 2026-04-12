import asyncio
from base64 import b64decode
from datetime import date, datetime
import json
from logging import getLogger
import re 
from typing import List, Any, Tuple

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, JsonCssExtractionStrategy, LLMConfig
from crawl4ai.async_configs import BrowserConfig, CrawlerRunConfig
from crawl4ai.extraction_strategy import LLMExtractionStrategy
from httpx import Client

from cicore.v1 import saveAsJsonToFile, saveHTML, filterDeviceURLs

from . import URLS as ATT_URLS
from .. import (
    CARRIER_ATT,
    DeviceVariant,
    DealsPageData,
    CATEGORY_PLANS,
    CATEGORY_DEVICES,
    CATEGORY_DEALS,
    extractFromImage,
    get_crawler4ai_llmconfig,
    getOutPath,
    getProxy,
    logTokenUsage,
    wait_rate_limit
) 

LONG_TIMEOUT_PER_URL = 5 * 60 * 1000  # 5 minutes

logger = getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:144.0) Gecko/20100101 Firefox/144.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
}

def _extract_device_deals(base_url, city, location, extracted_at, html, brand, model):
    """
    Given the HTML crawled by crawl4ai, collect the offers per device - the deals in 
    this page seem to apply to every variant of storage/color combo
    """
    fname = base_url.rsplit("/", 1)[-1]
    if html:
        with open(f"{getOutPath(CARRIER_ATT, CATEGORY_DEVICES, city)}/{fname}.html", "w", encoding="utf-8") as f:
            f.write(html)
        for e in BeautifulSoup(html, "html.parser").find_all("div", id="offerTileWrapper"):
            deals = []
            for o in e.select("div.slick-track div.slick-slide"):
                deal = {
                    "name": o.select("h2")[0].get_text(),
                    "details": [s.get_text(strip=True) for s in o.select('span')],
                    "carrier": "AT&T",
                    "extracted_at": extracted_at,
                    "zip_code": location['zip_code'],
                    "city": location['city'],
                    "state": location['state'],
                    "brand": brand,
                    "model": model or ""
                }
                sanitized_name = re.sub(r'[^a-zA-Z0-9]', '', deal["name"]).lower()[:50]
                deal["deal_key"] = f"att_{location['zip_code']}_{sanitized_name}"
                deals.append(deal)
            return deals
    return []            

async def _extract_deals(crawler, llm_config, zip_code, city_name, state, extracted_at, base_deals):
        
    logger.info(f"Starting sequential scrape for {CATEGORY_DEALS}...")
    url = ATT_URLS[CATEGORY_DEALS]
    data_list = []
    deals_strategy = LLMExtractionStrategy(
                    llm_config=llm_config,
                    schema=DealsPageData.model_json_schema(),
                    instruction="Extract the list of current deals. For each deal, extract the deal_key (leave blank for now), " \
                    "carrier (set to 'att'), name, and brand. The output MUST be a single JSON object containing a list named 'deals'."
                )

    result = await crawler.arun(
            url=url,
            config=CrawlerRunConfig(
                extraction_strategy=deals_strategy,
                wait_until="domcontentloaded",
            ),
            timeout=LONG_TIMEOUT_PER_URL
        )

    if deals_strategy and deals_strategy.total_usage:
        logTokenUsage(url, CATEGORY_DEALS, deals_strategy.total_usage)

    if not result.success:
        logger.error(f"Error scraping {CATEGORY_DEALS} from {url}: {result.error_message}")
    else:
        if result.html:
            saveHTML(CARRIER_ATT, CATEGORY_DEALS, city_name, f"{CATEGORY_DEALS}.html", result.html)

        try:
            extracted_data = json.loads(result.extracted_content)
            extracted_data_dict = extracted_data[0] \
                if extracted_data and isinstance(extracted_data, list) \
                else extracted_data
            data_list = extracted_data_dict.get(CATEGORY_DEALS, [])

            if data_list and isinstance(data_list, list):
                for item in data_list:
                    item['carrier'] = 'AT&T'
                    item['extracted_at'] = extracted_at
                    item['zip_code'] = zip_code 
                    item['city'] = city_name
                    item['state'] = state
                    item['model'] = item.get('model', "") or ""  # if it is None, make it a ""
                    deal_name = item.get('name', 'Unknown_Deal')
                    sanitized_name = re.sub(r'[^a-zA-Z0-9]', '', deal_name).lower()[:50]
                    item['deal_key'] = f"att_{zip_code}_{sanitized_name}"
                    item['brand'] = item.get('brand') or 'AT&T'
                logger.info(f"Successfully scraped {len(data_list)} items for {CATEGORY_DEALS}.")
            else:
                logger.warning(f"Could not find the expected '{CATEGORY_DEALS}' list in the extracted data from {url}.")               
        except Exception as e:
            logger.error(f"Error processing for {CATEGORY_DEALS} from {url}. {repr(e)}")
    
    for k, v in base_deals.items():
        logger.info(f"Deal list of len {len(data_list)} being extended by {len(v)} from {k}")
        data_list.extend(v)

    logger.info(f"Successfully scraped {len(data_list)} items for {CATEGORY_DEALS}.")
    return data_list


async def _get_phones_list(city, crawler, devicesUrl=ATT_URLS[CATEGORY_DEVICES]):
    logger.info(f"Scraping initial phone list from: {ATT_URLS[CATEGORY_DEVICES]}")
    phone_list_result = await crawler.arun(
            url=devicesUrl,
            config=CrawlerRunConfig(
                scan_full_page=True,
                wait_until="domcontentloaded",
            ),
        )
      
    phone_links = []
    if phone_list_result.success:
        try:
            html = phone_list_result.html
            if html:
                saveHTML(CARRIER_ATT, CATEGORY_DEVICES, city, f"{CATEGORY_DEVICES}.html", html)
            bs = BeautifulSoup(html, "html.parser")
            baseUrl = f"{devicesUrl}{'' if devicesUrl.endswith('/') else '/'}" 
            for l in bs.select("body div.card[aria-label='product_card'] a.productCardOverlay"):
                d = {
                        "name": l.select("h3[role='link']")[0].get_text(),
                        "url": f"{baseUrl}{l['href'].rsplit('/')[-1]}"
                    }
                    # logger.info(d)
                phone_links.append(d)
        except Exception as e:
            logger.error(f"Error reading initial phone list {repr(e)}")
    else:
        logger.error(f"Error scraping initial phone list page: {phone_list_result.error_message}")
    return phone_links

SYSTEM_INSTRUCTION = f"""
You are an expert in AT&T's device offerings.  As such you can look at a image of their web page 
that details the characteristics of a device - color, storage, monthly & one time full retail price,
and other such characteristics such as tradeIn eligibility, tradeIn details and terms and conditions.

Given an image, your job is to extrat a JSON list of objects adhering to the schema here:
{DeviceVariant.model_json_schema()}

Based on the image characteristics, infer if a given combination is available or offered or not and then 
accordingly extract the data.  For example if there are 2 color and 3 storage combinations, that means
there are utmost 6 combinations of color and storage. But practically, it can be 4 or 5 as visually some
of those combinations may be marked ineligible or unavailable

The colors may not have label attached but only the name of the colors.

Carrier's name should be AT&T
"""

USER_INSTRUCTION = """
The image of a screen is given here.  Do your utmost to give high quality output that is in high fidelity
to the contents of the image for the colors {}
"""

_colors_schema = {
    "name": "ColorSelectorData",
    "baseSelector": "div[aria-label='Select a color'] input[name='color-selector']", # Look for the element in the entire HTML
    "fields": [
        {
            "name": "color", 
            "type": "attribute",
            "attribute": "aria-label"
        }
    ]
}

async def _scrape_devices(crawler, llm_config, extracted_at, phone_links, city, location):
    devices, deals = [], {}
    
    for phone_link in phone_links:
        url = phone_link['url']
        try:
            wait_rate_limit()  # wait if scrape rate limit is set
            extraction_strategy = JsonCssExtractionStrategy(schema=_colors_schema)
            result = await crawler.arun(
                        url=url,
                        config=CrawlerRunConfig(
                            wait_until="domcontentloaded",
                            wait_for="css:div#offerTileWrapper div.slick-track div.slick-slide",
                            scan_full_page=True,
                            simulate_user=True,
                            screenshot=True,
                            extraction_strategy=extraction_strategy
                        ),
                        timeout=LONG_TIMEOUT_PER_URL,
                    )
            if result and result.success:
                colors = json.loads(result.extracted_content)
                fname = url.rsplit("/")[-1].replace(".html", ".png")
                decoded = b64decode(result.screenshot)
                with open(f"{getOutPath(CARRIER_ATT, CATEGORY_DEVICES, city)}/{fname}", "wb") as f:
                    f.write(decoded)
                variants, usage = extractFromImage(SYSTEM_INSTRUCTION, 
                        USER_INSTRUCTION.format([o['color'] for o in colors]), 
                        decoded)
                logTokenUsage(url, CATEGORY_DEVICES, usage)
                variants = json.loads(variants) if isinstance(variants, str) else variants
                #manual override to ensure the name of the carrier
                # isn't some variation of AT&T
                for variant in variants:
                    variant["carrier"] = "AT&T"
                devices.extend(variants)
                deals[url] = _extract_device_deals(url, city, location, extracted_at, result.html, variants[0]["brand"], variants[0]["model"])
            else:
                logger.error(f"Error scraping page {url}, error {result.error_message}")
        except Exception as e:
            logger.error(f"Error scraping page {url}, error {e}", exc_info=True)
    return devices, deals

async def _scrape(att_url, city, location) -> Tuple[List[Any], List[Any], List[Any]]:
    """
    Scrapes phone variants, plans, and deals from AT&T and returns the results.
    """

    zip_code = location['zip_code']
    city_name = location['city']
    state = location['state']
    extracted_at = datetime.now().date().isoformat()
    
    scraped_data = {
            CATEGORY_DEVICES: [],
            CATEGORY_PLANS: [],
            CATEGORY_DEALS: [],
    }

    _, proxydict = getProxy(city)
    async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy_config=proxydict)) as crawler:
        provider, config = get_crawler4ai_llmconfig()
        llm_config = LLMConfig(**config)        
        logger.info(f"Starting to scrape AT&T data..., using {provider}")

        phone_links = await _get_phones_list(city, crawler)
        phone_links = filterDeviceURLs(phone_links)
        scraped_data[CATEGORY_DEVICES], base_deals = await _scrape_devices(crawler, llm_config, extracted_at, phone_links, city, location)
        logger.info(f"Successfully scraped {len(scraped_data[CATEGORY_DEVICES])} final phone variants")
        scraped_data[CATEGORY_DEALS] = await _extract_deals(crawler, llm_config, zip_code, city_name, state, extracted_at, base_deals)
        logger.info(f"Successfully scraped {len(scraped_data[CATEGORY_DEALS])} final deals")
        saveAsJsonToFile(CARRIER_ATT, CATEGORY_DEVICES, city, scraped_data[CATEGORY_DEVICES])
        saveAsJsonToFile(CARRIER_ATT, CATEGORY_DEALS, city, scraped_data[CATEGORY_DEALS])

        return [], scraped_data[CATEGORY_DEVICES], scraped_data[CATEGORY_DEALS]


def scrape(att_url, city, location) -> Tuple[List[Any], List[Any], List[Any]]:
    return asyncio.run(_scrape(att_url, city, location))

