import asyncio
from base64 import b64decode
from datetime import datetime
from hashlib import md5
import json
from logging import getLogger
import re 
from typing import List, Any, Tuple

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, JsonCssExtractionStrategy, LLMConfig
from crawl4ai.async_configs import BrowserConfig, CrawlerRunConfig
from crawl4ai.extraction_strategy import LLMExtractionStrategy

from cicore.v1 import saveAsJsonToFile, saveHTML, filterDeviceURLs

from . import URLS as VERIZON_URLS
from .. import (
    CARRIER_VERIZON,
    DeviceVariant,
    DealsPageData,
    CATEGORY_PLANS,
    CATEGORY_DEVICES,
    CATEGORY_DEALS,
    extract_content,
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

async def _extract_device_deals(base_url, crawler, location, extracted_at, session_id, brand, model):
    """
    Extract the deals on offer on the device page using the same session_id to maintain
    continuity
    """
    offersClickable = "div#available-offers-section a[role='button'][aria-label='All offers']"
    js_code = f'document.querySelector("{offersClickable}").click();'
    result_device_offers = await crawler.arun(
        url=base_url,
        config=CrawlerRunConfig(
            js_code=js_code,
            js_only=True,
            session_id=session_id,
            wait_for="div#availableOffers"
        )
    )
    device_deals = []
    if (html := result_device_offers.html):
        for e in BeautifulSoup(html, "html.parser").find_all("div", id="selectable-offers"):
            deals = []
            
            for o in e.select("input[name='offers']"):
                deals.append(o["aria-label"])
            
            deals, usage = extract_content("""
                Given the list of deals, split it into name and details.  Typically the first sentence is the name and 
                the rest of the content would go to details as a list of strings split intelligently as meaningful phrases
                and sentences.  Verbiage like 'Details', 'Select Details', etc. that aren't deal terms can be skipped""",
                f"""Here is the list of deals {deals}""")
            logTokenUsage(base_url, CATEGORY_DEALS, usage)
            deals = json.loads(deals)
            device_deals.extend(deals)
            
            for deal in deals:
                deal.update({
                    "carrier": "Verizon",
                    "extracted_at": extracted_at,
                    "zip_code": location['zip_code'],
                    "city": location['city'],
                    "state": location['state'],
                    "brand": brand,
                    "model": model or ""
                })
                sanitized_name = re.sub(r'[^a-zA-Z0-9]', '', deal["name"]).lower()[:50]
                deal["deal_key"] = f"att_{location['zip_code']}_{sanitized_name}"
    return device_deals         

async def _extract_deals(crawler, llm_config, zip_code, city_name, state, extracted_at, base_deals):
        
    logger.info(f"Starting sequential scrape for {CATEGORY_DEALS}...")
    url = VERIZON_URLS[CATEGORY_DEALS]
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
            saveHTML(CARRIER_VERIZON, CATEGORY_DEALS, city_name, f"{CATEGORY_DEALS}.html", result.html)

        try:
            extracted_data = json.loads(result.extracted_content)
            extracted_data_dict = extracted_data[0] \
                if extracted_data and isinstance(extracted_data, list) \
                else extracted_data
            data_list = extracted_data_dict.get(CATEGORY_DEALS, [])

            if data_list and isinstance(data_list, list):
                for item in data_list:
                    item['carrier'] = 'Verizon'
                    item['extracted_at'] = extracted_at
                    item['zip_code'] = zip_code 
                    item['city'] = city_name
                    item['state'] = state
                    item['model'] = item.get('model', "") or ""  # if it is None, make it a ""
                    deal_name = item.get('name', 'Unknown_Deal')
                    sanitized_name = re.sub(r'[^a-zA-Z0-9]', '', deal_name).lower()[:50]
                    item['deal_key'] = f"att_{zip_code}_{sanitized_name}"
                    item['brand'] = item.get('brand') or 'Verizon'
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

_devices_schema = {
    "name": "DevicesData",
    "baseSelector": "div#productListContainer div#productDetails h2#gridwallProductName", # Look for the element in the entire HTML
    "fields": [
        {
            "name": "url", 
            "selector": "a",
            "type": "attribute",
            "attribute": "href"
        },
        {
            "name": "name",
            "selector": "a",
            "type": "attribute",
            "attribute": "aria-label"
        }
    ]
}

async def _get_phones_list(city, crawler, devicesUrl=VERIZON_URLS[CATEGORY_DEVICES]):
    logger.info(f"Scraping initial phone list from: {VERIZON_URLS[CATEGORY_DEVICES]}")

    baseUrl = devicesUrl if devicesUrl.endswith("/") else f"{devicesUrl}/"
    phone_links = []
    for i in range(1, 7):
        url = f"{baseUrl}page-{i}"
        try:
            result = await crawler.arun(
                    url=url,
                    config=CrawlerRunConfig(
                        scan_full_page=True,
                        wait_until="domcontentloaded",
                        extraction_strategy=JsonCssExtractionStrategy(_devices_schema)
                    ),
                )
            if result and result.success:
                saveHTML(CARRIER_VERIZON, CATEGORY_DEVICES, city, f"devices-page-{i}.html", result.html)
                phone_links.extend(json.loads(result.extracted_content))
            else:
                logger.error(f"Extraction of links from {url} failed, {result.error_message}")
        except Exception as e:
            logger.error(f"Extraction of links from {url} failed, {e}")
    return phone_links

SYSTEM_INSTRUCTION = f"""
You are an expert in Verizon's device offerings.  As such you can look at a image of their web page 
that details the characteristics of a device - color, storage, monthly & one time full retail price,
and other such characteristics such as tradeIn eligibility, tradeIn details and terms and conditions.

Given an image, your job is to extrat a JSON list of objects adhering to the schema here:
{DeviceVariant.model_json_schema()}

Based on the image characteristics, infer if a given combination is available or offered or not and then 
accordingly extract the data.  For example if there are 2 color and 3 storage combinations, that means
there are utmost 6 combinations of color and storage. But practically, it can be 4 or 5 as visually some
of those combinations may be marked ineligible or unavailable

The colors may not have label attached but only the name of the colors.

Name of the carrier should be Verizon
"""

USER_INSTRUCTION = """
The image of a screen is given here.  Do your utmost to give high quality output that is in high fidelity
to the contents of the image for the colors {}
"""

def _extract_device_variants(city, url, crawl_result, prices):
    fname = url.rsplit("/")[-2].replace(".html", ".png")
    if not fname.endswith(".png"):
        fname = f"{fname}.png"
    decoded = b64decode(crawl_result.screenshot)
    with open(f"{getOutPath(CARRIER_VERIZON, CATEGORY_DEVICES, city)}/{fname}", "wb") as f:
        f.write(decoded)

    colors = json.loads(crawl_result.extracted_content)
    colors = [o['value'].split("-", 1)[1] for o in colors]
    variants, usage = extractFromImage(SYSTEM_INSTRUCTION, 
        USER_INSTRUCTION.format(colors), 
        decoded)
    logTokenUsage(url, CATEGORY_DEVICES, usage)
    variants = json.loads(variants)
    # saveAsJsonToFile(CARRIER_VERIZON, CATEGORY_DEVICES, city, variants, fname.replace(".png", "-b.json"))
    variants, usage = extract_content(f"""
    You are an expert in interpreting JSON structures and then merging them.  Given here (prefix input:) is a list of JSON of {len(variants)}
    objects.  The input is in {DeviceVariant.model_json_schema()} format.  The output should also be of the same format, consisting
    of a list of {len(variants)} objects.  Your job is to only update price and monthly price fields of the input objects
    based on the JSON given in the user prompt (prefix price_data:).  You should match the storage capacity in the input object to the 
    corresponding object key in the price_data JSON list and to update price (full retail price) and monthly_price (X/mo or X per month etc.).  
    For example if for an object in input: storage:'256 GB', price is 100 and monthly_price is 10, and in price_data: list the price given for '256 GB' 
    key is price 80 and monthly_price 7 the input: object should be updated to 80 and 7 respectively for price and monthly_price.
    You need to parse the data in the price_data and extract the relevant capacity and monthly and full prices
    accurately (full retail price, listed price, full price etc. are typically prices, x/mo, x per month, monthly x, etc. are monthly prices)
    Do not spin up data that is not precent in price_data: objects but analyze the price_data to get the accurate values to apply to input objects
    input: {variants}.
    """,
    f"""
    price_data: {prices}
    """)
    logTokenUsage(url, CATEGORY_DEVICES, usage)
    variants = json.loads(variants)
    # saveAsJsonToFile(CARRIER_VERIZON, CATEGORY_DEVICES, city, variants, fname.replace(".png", "-a.json"))
    return variants

async def _extract_storages(crawler, url, session_id):
    storage_schema = {
        "name": "StorageSelectorData",
        "baseSelector": "div[data-testid='storage-group'] input[type='radio'][data-track^='Storage']", # Look for the element in the entire HTML
        "fields": [
            {
                "name": "value",
                "type": "attribute",
                "attribute": "value"
            }
        ]
    }

    result = await crawler.arun(
                        url=url,
                        config=CrawlerRunConfig(
                            wait_until="domcontentloaded",
                            wait_for="css:div#available-offers-section",
                            scan_full_page=True,
                            screenshot=True,
                            extraction_strategy=JsonCssExtractionStrategy(schema=storage_schema),
                            session_id=session_id,
                        ),
                        timeout=LONG_TIMEOUT_PER_URL,
                    )
    return result, json.loads(result.extracted_content)

async def _extract_colors(crawler, url, session_id):
    color_schema = {
        "name": "ColorSelectorData",
        "baseSelector": "div[data-testid='color-group'] input[type='radio']",    #[data-track^='color']", # Look for the element in the entire HTML
        "fields": [
            {
                "name": "value",
                "type": "attribute",
                "attribute": "data-track"
            }
        ]
    }

    result = await crawler.arun(
                        url=url,
                        config=CrawlerRunConfig(
                            # wait_until="domcontentloaded",
                            # wait_for="css:div#available-offers-section",
                            # scan_full_page=True,
                            js_only=True,
                            js_code=";",
                            screenshot=True,
                            extraction_strategy=JsonCssExtractionStrategy(schema=color_schema),
                            session_id=session_id,
                        ),
                        timeout=LONG_TIMEOUT_PER_URL,
                    )
    return result, json.loads(result.extracted_content)

async def _extract_prices(crawler, url, session_id, storages):
    prices_schema = {
        "name": "PricesData",
        "baseSelector": "div#pdp-payment div[data-testid='payments-group'] input[type='radio'][name='Payments']" ,    #[data-track^='color']", # Look for the element in the entire HTML
        "fields": [
            {
                "name": "value",
                "type": "attribute",
                "attribute": "aria-label"
            },
            {
                "name": "key",
                "type": "attribute",
                "attribute": "data-track"
            }
        ]
    }
    result = None
    prices = {}
    for o in storages:
        # sclickable = f"div[data-testid='storage-group'] input[type='radio'][data-track='{o['value']}']"
        sclickable = f"div[data-testid='storage-group'] input[type='radio'][value='{o['value']}']"
        js_code = f'document.querySelector("{sclickable}").click();'
        result = await crawler.arun(
                            url=url,
                            config=CrawlerRunConfig(
                                js_only=True,
                                js_code=js_code,
                                session_id=session_id,
                                wait_for="css:input[type='radio'][name='Payments']",
                                extraction_strategy=JsonCssExtractionStrategy(schema=prices_schema)
                            ),
                            timeout=LONG_TIMEOUT_PER_URL,
                        )
        prices[o['value']] = json.loads(result.extracted_content)
    prices, usage = extract_content("You are an expert in taking a verbose content and then extracting an output of the format like "
    "[{'2 TB': {'monthly_price': 99.9, 'price': 899.99}, ...] where the storage capacity alone is the key and the values is an " \
    "object of monthly and full prices.  Given the user data in the next prompt, provide a JSON as in the given example here.  Your job is to parse " \
    "the keys and values in the given object and transform it to a valid JSON list in this format. Do not create non existent data - the output" \
    "should adhere to the input data values in full fidelity.  If input has 256 GB and 1 TB output should also have only 256 GB and 1 TB for example", 
    f"""{prices}""")
    logTokenUsage(url, CATEGORY_DEVICES, usage)
    return result, prices


async def _scrape_devices(crawler, llm_config, extracted_at, phone_links, city, location):
    devices, deals = [], {}
    
    for phone_link in phone_links:
        url = phone_link['url']
        try:
            wait_rate_limit()  # wait if scrape rate limit is set
            session_id = md5(url.encode()).hexdigest()
            storages_result, storages = await _extract_storages(crawler, url, session_id)
            logger.info(f"{storages_result.success} {storages}")
            prices_result, prices = await _extract_prices(crawler, url, session_id, storages)
            logger.info(f"{prices_result.success} {prices}")
            colors_result, colors = await _extract_colors(crawler, url, session_id)
            logger.info(f"{colors_result.success} {colors}")
            # return devices, deals
            if colors_result and colors_result.success:
                variants = _extract_device_variants(city, url, colors_result, prices)
                variants = json.loads(variants) if isinstance(variants, str) else variants
                # logger.info(json.dumps(variants, indent=2))
                #manual override to ensure the name of the carrier
                # is Verizon
                for variant in variants:
                    variant['carrier'] = 'Verizon'
                devices.extend(variants)
                try:
                    deals[url] = await _extract_device_deals(url, crawler, location, extracted_at, session_id, variants[0]["brand"], variants[0]["model"])
                except Exception as e:
                    logger.error(f"Error scraping device deals from page {url}, error {e}", exc_info=True)
            else:
                logger.error(f"Error scraping page {url}, error {colors_result.error_message}")
        except Exception as e:
            logger.error(f"Error scraping page {url}, error {e}", exc_info=True)
    return devices, deals

async def _scrape(vzw_url, city, location) -> Tuple[List[Any], List[Any], List[Any]]:
    """
    Scrapes phone variants, plans, and deals from Verizon and returns the results.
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
        logger.info(f"Starting to scrape Verizon data..., using {provider}")

        phone_links = await _get_phones_list(city, crawler)
        # phone_links = [
        #     {
        #         "name": "Apple iPhone 17 Pro Max",
        #         "url": "https://www.verizon.com/smartphones/apple-iphone-17-pro-max/"
        #     },
        #     {
        #         "name": "Samsung Galaxy S25 Ultra",
        #         "url": "https://www.verizon.com/smartphones/samsung-galaxy-s25-ultra/"
        #     }
        # ]
        phone_links = filterDeviceURLs(phone_links)
        scraped_data[CATEGORY_DEVICES], base_deals = await _scrape_devices(crawler, llm_config, extracted_at, phone_links, city, location)
        logger.info(f"Successfully scraped {len(scraped_data[CATEGORY_DEVICES])} final phone variants")
        scraped_data[CATEGORY_DEALS] = await _extract_deals(crawler, llm_config, zip_code, city_name, state, extracted_at, base_deals)
        logger.info(f"Successfully scraped {len(scraped_data[CATEGORY_DEALS])} final deals")
        saveAsJsonToFile(CARRIER_VERIZON, CATEGORY_DEVICES, city, scraped_data[CATEGORY_DEVICES])
        saveAsJsonToFile(CARRIER_VERIZON, CATEGORY_DEALS, city, scraped_data[CATEGORY_DEALS])

        return [], scraped_data[CATEGORY_DEVICES], scraped_data[CATEGORY_DEALS]


def scrape(vzw_url, city, location) -> Tuple[List[Any], List[Any], List[Any]]:
    return asyncio.run(_scrape(vzw_url, city, location))

