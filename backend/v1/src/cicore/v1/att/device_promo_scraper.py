import asyncio
from datetime import datetime
import json
from logging import getLogger
import re 
from typing import List, Any, Tuple

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, LLMConfig
from crawl4ai.async_configs import BrowserConfig, CrawlerRunConfig
from crawl4ai.extraction_strategy import LLMExtractionStrategy
from httpx import Client

from cicore.v1 import saveAsJsonToFile, saveHTML, filterDeviceURLs, dedupe_url_entries

from . import URLS as ATT_URLS
from .. import (
    CARRIER_ATT,
    DeviceVariant,
    DealsPageData,
    CATEGORY_PLANS,
    CATEGORY_DEVICES,
    CATEGORY_DEALS,
    get_crawler4ai_llmconfig,
    get_device_variants_limit,
    get_devices_limit,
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


def _check_and_return_url(client, base_url, url):
    """
    Given two urls, one is base and the other a variant on color and storage
    check the URL that results in a HTTP 200
    """
    resp = client.head(url, follow_redirects=True, headers=HEADERS)
    if resp.status_code == 200:
        return url
    return base_url


def collect_device_deals(base_url, city, city_name, extracted_at, zip_code, state, html):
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
                    "zip_code": zip_code,
                    "city": city_name,
                    "state": state,
                }
                sanitized_name = re.sub(r'[^a-zA-Z0-9]', '', deal["name"]).lower()[:50]
                deal["deal_key"] = f"att_{zip_code}_{sanitized_name}"
                deals.append(deal)
            return deals
    return []            


def construct_variant_url(client, base_url: str, color: str, storage_str: str) -> str:
    """
    Constructs the specific AT&T variant URL from a base URL, color, and storage.
    """
    if not base_url.endswith('.html'):
        return base_url 

    base_filename = base_url.rsplit('/', 1)[-1]
    model_slug = base_filename.replace('.html', '')
    
    # Simple sanitization
    storage_slug = re.sub(r'[^a-zA-Z0-9]', '', storage_str).lower()
    color_slug = color.lower().replace(' ', '-')
    
    if storage_slug and color_slug:
        new_slug = f"{model_slug}-{storage_slug}-{color_slug}"
    else:
        new_slug = model_slug
    
    return _check_and_return_url(client, base_url, base_url.replace(model_slug, new_slug, 1))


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
    return dedupe_url_entries(phone_links)


async def _get_phone_variant_urls(crawler, llm_config, city, zip_code, city_name, state, extracted_at, phone_links):
    variants_schema = [
            {"color": {"type": "string"}, "storage": {"type": "string"}}
        ]

    def _create_variants_link_strategy():
        return LLMExtractionStrategy(
            llm_config=llm_config,
            schema=variants_schema,
            instruction="""
You are on a single AT&T phone detail page. Your critical task is to extract ALL available color options and ALL available storage 
options, and then generate a list of every possible combination of these two features.
1.  **Extract ALL Color Options (Field: 'color'):**
    * Iterate through all available color options, which are located in the `<input type="radio" name="color-selector">` elements.
    * For each color option, extract the color name from its **`aria-label`** attribute.
    * Example: 'Cosmic Orange', 'Deep Blue', 'Silver'.
2.  **Extract ALL Storage Options (Field: 'storage'):**
    * Iterate through all available storage options, which are contained within the `<div>` elements with `role="radio"` and the 
    class 'DeviceConfig_capacityCardshellV2__D0mBa'.
    * For each storage option, extract the text content from the inner `<span>` tag that holds the capacity value (e.g., '256 GB', '1 TB').
3.  **Generate Combinations:**
    * Create a Cartesian product (a list of all possible pairs) of the extracted colors and storage sizes.
    * If there are 3 colors and 4 storage options, the final list must contain 12 objects.
The output MUST be a FLAT LIST of JSON objects strictly conforming to the schema [ {"color": "string", "storage": "string"} ], containing 
the full list of variant combinations.
"""
        )

    phone_variants = []
    base_deals = {}
    limitDeviceVariants = get_device_variants_limit()
    if phone_links:
        logger.info("Scraping base pages for color and storage combinations...")
            
        for link in phone_links:
            result = None
            wait_rate_limit()  # wait for next iteration if wait limit is set
            variants_link_strategy = _create_variants_link_strategy()
            try:
                result = await crawler.arun(
                    url=link['url'],
                    config=CrawlerRunConfig(
                        extraction_strategy=variants_link_strategy,
                        wait_until="domcontentloaded",
                        wait_for="css:div#offerTileWrapper div.slick-track div.slick-slide",
                        scan_full_page=True,
                        simulate_user=True,
                    ),
                    timeout=LONG_TIMEOUT_PER_URL,
                )
            except Exception as e:
                logger.error(f"Unhandled exception scraping variants for {link['name']}: {repr(e)}")
                continue

            base_url = link['url']
            
            if variants_link_strategy and variants_link_strategy.total_usage:
                logTokenUsage(base_url, CATEGORY_DEVICES, variants_link_strategy.total_usage)
            
            if result and not result.success:
                logger.error(f"Error scraping variants for {link['name']}: {result.error_message}")
                continue

            if result.html:
                base_deals[base_url] = collect_device_deals(base_url, city, city_name, extracted_at, zip_code, state, result.html) 
                logger.info(f"For {base_url} found {len(base_deals[base_url])} deals")

            try:
                extracted_variants = json.loads(result.extracted_content)
                _variants = []
                if isinstance(extracted_variants, list):
                    if limitDeviceVariants > 0:
                        logger.info(f"{len(extracted_variants)} variants identified for {base_url}, limiting to {limitDeviceVariants}")
                        extracted_variants = extracted_variants[:limitDeviceVariants]
                    with Client() as client:
                        for item in extracted_variants:
                            specific_url = construct_variant_url(client,
                                base_url,
                                item.get('color', ''),
                                item.get('storage', '')
                            )
                            _variants.append({
                                'base_url': base_url,
                                'url': specific_url,
                                'model': link['name'],
                                'color': item.get('color'),
                                'storage_fallback': item.get('storage'), # Store the scraped storage as fallback
                            })
                logger.info(f"For {base_url}, there are {len(_variants)} variants")
                phone_variants.extend(_variants)
            except Exception as e:
                logger.warning(f"Error extracting variants for {base_url}, {repr(e)}, skipping", e)
    return phone_variants, base_deals


async def _scrape_phone_variants(crawler, llm_config, zip_code, city_name, state, extracted_at, phone_variants, base_deals):
    devices_data = []

    if not phone_variants:
        return devices_data
    
    logger.info("Scraping specific variant pages for pricing, trade-in, and deals (IMPROVED ACCURACY)...")
    
    schema = [DeviceVariant.model_json_schema()]
    
    def _create_phone_detail_strategy():
        return LLMExtractionStrategy(
            llm_config=llm_config,
            schema=schema,
            instruction="""
You are on a specific AT&T phone variant detail page. Your task is to extract all crucial device details and construct a list of final product variants using the extracted data.

1.  **Extract Model & Brand (Field: 'model'):**
    * Extract the full device name from the main header element: `<h1 ...>`. This name implicitly contains the brand (e.g., 'Apple').

2.  **Extract Full Retail Price (Field: 'price'):**
    * Locate the text "Retail price: $X.XX" within the pricing section.
    * **CRITICAL:** Extract the clean numerical value (without '$' or commas) immediately following the colon (e.g., '1399.99'). This MSRP is the primary price and applies to ALL variants found on this page.

3.  **Extract Monthly Installment Price (Field: 'monthly_price'):**
    * Locate the price shown for a standard installment plan (e.g., "Monthly payment $X.XX").
    * Extract the clean numerical value as a float (e.g., '38.89').

4.  **Extract Trade-In Details (Fields: 'tradein', 'tradein_details'):**
    * Check for the presence of any trade-in promotional text, links, or options.
    * **'tradein'**: Set to `true` if a trade-in offer is prominently visible/available, `false` otherwise.
    * **'tradein_details'**: Extract the full text of the trade-in offer, terms, or eligibility requirements (e.g., "Up to $1000 off with eligible trade-in").

5.  **Extract ALL Available Color Options:**
    * Iterate through ALL `<input type="radio" name="color-selector">` elements.
    * Extract the color name from the **`aria-label`** attribute for every available color.

6.  **Extract SELECTED Storage Option:**
    * Locate the specific storage card element (`<div role="radio" ...>`) that has the attribute **`aria-checked="true"`**. This is 
    the single active storage variant for this URL.
    * Extract the storage capacity text (e.g., '512 GB') from the inner `<span>` tag.

7.  **Extract Availability (Field: 'availability'):**
    * Check the text of the main purchase button (`<button class="jsx-1196099039 btn-primary ">`).
    * If button text is **"Continue"**, return **"In Stock"**.
    * If button text is **"Out of stock"**, return **"Out of Stock"**.
    * If the button element is not found or has no text, return **"Unavailable"**.

8.  **FINAL OUTPUT CONSTRUCTION (CRITICAL):**
    * Generate the final list of variants by combining the single extracted **Retail Price**, **Monthly Price**, **Trade-In details**, 
    **Availability**, and **Model Name** with the **Selected Storage** and **ALL Available Colors** found in Step 5.
    * The output MUST be a FLAT LIST of JSON objects strictly conforming to the DeviceVariant schema, where each object represents 
    one unique combination of (Selected Storage, Available Color).
"""
        )

    for variant in phone_variants:
        result = None
        try:
            wait_rate_limit() # wait if scrape rate limit is set
            phone_detail_strategy = _create_phone_detail_strategy()
            result = await crawler.arun(
                    url=variant['url'],
                    config=CrawlerRunConfig(
                        extraction_strategy=phone_detail_strategy,
                        wait_until="domcontentloaded",
                        wait_for="css:div#offerTileWrapper div.slick-track div.slick-slide",
                        scan_full_page=True,
                        simulate_user=True,
                    ),
                    timeout=LONG_TIMEOUT_PER_URL,
                )
        except Exception as e:
            logger.error(f"Unhandled exception scraping variant page ({variant['model']} at {variant['url']}): {repr(e)}", exc_info=True)
            continue
        

        current_name = variant['model']
        current_url = variant['url']

        if phone_detail_strategy and phone_detail_strategy.total_usage:
            logTokenUsage(current_url, CATEGORY_DEVICES, phone_detail_strategy.total_usage)
        
        storage_fallback = variant.get('storage_fallback')
        if result and not result.success:
            logger.error(f"Error scraping variant page ({current_name} at {current_url}): {result.error_message}")
            continue

        if result.html:
            saveHTML(CARRIER_ATT, CATEGORY_DEVICES, city_name, current_url.rsplit("/")[-1], result.html)
        try:
            extracted_data_list = json.loads(result.extracted_content)
            if isinstance(extracted_data_list, list):
                logger.info(f"{len(extracted_data_list)} responses received")
                for item in extracted_data_list:
                    item['price'] = item.get('price') or 'N/A' 
                    item['monthly_price'] = item.get('monthly_price') or 0.0
                    item['tradein'] = item.get('tradein') in [True, 'true', 'True'] # Convert extracted value to boolean
                    item['tradein_details'] = item.get('tradein_details') or 'None listed'

                    # CRITICAL FIX: Skip variant if the price is 'Unavailable'
                    if item['price'] == "Unavailable":
                        logger.warning(f"Skipping variant for {current_name} at {current_url} due to price 'Unavailable'.")
                        continue # Skip this item and move to the next in extracted_data_list

                    # Field name is 'availability'
                    item['availability'] = item.get('availability') or 'Availability Missing' 

                    # Set mandatory fields from context/defaults
                    item['carrier'] = 'AT&T' 
                    item['zip_code'] = zip_code 
                    item['city'] = city_name
                    item['state'] = state
                    item['extracted_at'] = extracted_at
                    item['url'] = current_url
                    item['category'] = CATEGORY_DEVICES 
                        
                    item['model'] = item.get('model') or current_name
                        
                    # Brand: Use the LLM output, or infer from the Model name
                    if not item.get('brand') and item.get('model'):
                        item['brand'] = item['model'].split(' ', 1)[0]
                    else:
                        item['brand'] = item.get('brand') or 'AT&T'
                        
                    # Color: Use fallback from Phase 2
                    item['color'] = item.get('color') or variant.get('color') or 'Unknown'

                    # Storage: Use fallback from Phase 2
                    item['storage'] = item.get('storage') or storage_fallback or 'Unknown'
                    # Set variant_key after all fields are finalized
                    item['variant_key'] = f"att_{item['model']}_{item['storage']}_{item['color']}_{zip_code}".replace(" ", "_").replace("/", "-")
                    try:
                        variant_obj = DeviceVariant(**item) 
                        devices_data.append(variant_obj.model_dump())
                    except Exception as e:
                        logger.error(f"Error creating DeviceVariant object for {current_url}: {repr(e)}. Item: {json.dumps(item)}", exc_info=True)
                        continue

                    if variant['base_url'] == current_url and current_url in base_deals: 
                        logger.info(f"Tagging brand and model to base deals of {current_url}")
                        for deal in base_deals[current_url]:
                            deal['model'] = item['model']
                            deal['brand'] = item['brand']
        except Exception as e:
            logger.error(f"Error processing extraction result for {variant}. Error: {repr(e)}", exc_info=True)

    return devices_data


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

    limitDevices = get_devices_limit()
    proxy, proxydict = getProxy(city)
    # async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy=getProxy(city))) as crawler:
    async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy_config=proxydict)) as crawler:
        provider, config = get_crawler4ai_llmconfig()
        llm_config = LLMConfig(**config)
        logger.info(f"Starting to scrape AT&T data..., using {provider}")

        phone_links = await _get_phones_list(city, crawler)
        phone_links = filterDeviceURLs(phone_links)
        phone_variants, base_deals = await _get_phone_variant_urls(crawler, llm_config, city, zip_code, city_name, state,
                extracted_at, phone_links)
        
        # Pass location details to the scrape function (used inside for logging/fallbacks)
        scraped_data[CATEGORY_DEVICES] = await _scrape_phone_variants(crawler, llm_config, zip_code, city_name, state, extracted_at,
                phone_variants, base_deals)
        logger.info(f"Successfully scraped {len(scraped_data[CATEGORY_DEVICES])} final phone variants")

        scraped_data[CATEGORY_DEALS] = await _extract_deals(crawler, llm_config, zip_code, city_name, state, extracted_at, base_deals)
        logger.info(f"Successfully scraped {len(scraped_data[CATEGORY_DEALS])} final deals")
        saveAsJsonToFile(CARRIER_ATT, CATEGORY_DEVICES, city, scraped_data[CATEGORY_DEVICES])
        saveAsJsonToFile(CARRIER_ATT, CATEGORY_DEALS, city, scraped_data[CATEGORY_DEALS])

        return [], scraped_data[CATEGORY_DEVICES], scraped_data[CATEGORY_DEALS]


def scrape(att_url, city, location) -> Tuple[List[Any], List[Any], List[Any]]:
    return asyncio.run(_scrape(att_url, city, location))
