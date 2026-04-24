import asyncio
from datetime import datetime
import json
from logging import getLogger
import re
from typing import List, Any, Tuple, Dict, Union

from crawl4ai import AsyncWebCrawler, LLMConfig
from crawl4ai.async_configs import BrowserConfig, CrawlerRunConfig
from crawl4ai.extraction_strategy import LLMExtractionStrategy

from cicore.v1 import saveAsJsonToFile, saveHTML, filterDeviceURLs, dedupe_url_entries

from . import URLS as VZ_URLS
from .. import (
    CARRIER_VERIZON,
    CATEGORY_PLANS,
    DeviceVariant,
    DealsPageData,
    # CATEGORY_PLANS is removed as we are no longer scraping plans
    CATEGORY_DEVICES,
    CATEGORY_DEALS,
    get_crawler4ai_llmconfig,
    get_device_variants_limit,
    getProxy,
    logTokenUsage
)

# Assuming these are defined in your environment/project structure
# --- Core Scraping Imports ---
logger = getLogger(__name__)

MAX_CONCURRENCY = 1
LONG_TIMEOUT_PER_URL = 5 * 60 * 1000  # 5 MINS

# CRITICAL REFINEMENT: Wait for price content and availability message to load
wait_for_condition = """
async function waitForElements() {
    const RETRY_INTERVAL = 500; // 500ms between checks
    const MAX_RETRIES = 30; // 15 seconds total
    
    try {
        let retries = 0;
        
        while (retries < MAX_RETRIES) {
            // Check for main elements
            const storageWrapper = document.querySelector("div.storage-wrapper");
            const paymentsGroup = document.querySelector('div[data-testid="payments-group"]');
            const paymentsInput = paymentsGroup?.querySelector('input[name="Payments"]');
            const fullPriceLabel = paymentsGroup?.querySelector('[data-testid="Retail Price-amount"], [data-testid="dpp-frp"], [data-testid*="retail price-label"]');
            const storageInputs = storageWrapper
              ? Array.from(storageWrapper.querySelectorAll('input[name="Storage"]'))
                  .filter(i => i.value)
              : [];
            const colorInputs = document.querySelectorAll('input[type="radio"][name="Color"]');
            
            // Check if all critical elements are present
            const hasRequiredElements = Boolean(
                storageWrapper && 
                paymentsGroup && 
                paymentsInput && 
                fullPriceLabel && 
                storageInputs.length > 0 && 
                colorInputs.length > 0
            );
            
            if (hasRequiredElements) {
                // Wait for any dynamic content to load, specifically the price and availability
                const hasLoadedContent = await new Promise(resolve => {
                    setTimeout(() => {
                        const priceText = document.querySelector('[data-testid="Retail Price-amount"], [data-testid="dpp-frp"], [data-testid*="retail price-label"]')?.textContent;
                        const hasPriceValue = priceText && priceText.includes('$') && priceText.replace(/[^0-9.]/g, '').length > 0;
                        const hasAvailability = document.querySelector('[data-testid="availability-message"]')?.textContent?.trim();
                        resolve(hasPriceValue && hasAvailability);
                    }, 500);
                });
                
                if (hasLoadedContent) {
                    console.log('All required elements found and content loaded');
                    return true;
                }
            }
            
            retries++;
            await new Promise(r => setTimeout(r, RETRY_INTERVAL));
        }
        
        console.warn('Timeout waiting for elements');
        return false;
    } catch (error) {
        console.error('Error in wait condition:', error);
        return false;
    }
}
waitForElements();
"""

# CRITICAL REFINEMENT: Consolidated variant extraction with price/promo logic
wait_and_extract_prices = """async (page) => {
    function cleanPrice(priceText) {
        if (!priceText || priceText === 'N/A') return 'N/A';
        if (!priceText.includes('$') && !priceText.match(/\d/)) return 'N/A';
        return priceText.replace(/[^0-9.]/g, '').trim();
    }

    const deviceData = { prices: {}, promos: [] };
    const STORAGE_LIMIT = 5;
    const COLOR_LIMIT = 5;

    try {
        const colorWrapper = document.querySelector('div.color-wrapper');
        const storageWrapper = document.querySelector('div.storage-wrapper');
        const colorInputs = colorWrapper ? Array.from(colorWrapper.querySelectorAll('input[type="radio"][name="Color"]')).slice(0, COLOR_LIMIT) : [];
        const storageInputs = storageWrapper ? Array.from(storageWrapper.querySelectorAll('input[name="Storage"]')).slice(0, STORAGE_LIMIT) : [];

        const available_colors = colorInputs.map(i => i.value).filter(v => v);
        const available_storages = storageInputs.map(i => i.value).filter(v => v);

        for (const color of colorInputs) {
            const colorValue = color.value;
            for (const storage of storageInputs) {
                const storageValue = storage.value;

                try {
                    await color.click();
                    await page.waitForTimeout(500);
                    await storage.click();
                    await page.waitForTimeout(1000); // Increased wait time for price to update

                    const priceSelector = '[data-testid="Retail Price-amount"], [data-testid="dpp-frp"]';
                    try {
                        await page.waitForSelector(priceSelector, { visible: true, timeout: 5000 });
                    } catch (e) {
                        console.warn('Timeout waiting for price element to update. Scraping current value.');
                    }

                    let fullPriceRaw = 'N/A';
                    await page.waitForTimeout(1500); 
                    const priceText = await page.evaluate(() => {
                        const selectors = [
                            '[data-testid="Retail Price-amount"]',
                            '[data-testid="dpp-frp"]',
                            '[data-testid*="retail price-label"]'
                        ];
                        for (const selector of selectors) {
                            const element = document.querySelector(selector);
                            if (element && element.textContent && element.textContent.includes('$')) {
                                return element.textContent;
                            }
                        }
                        return 'N/A';
                    });

                    fullPriceRaw = priceText;

                    const availability = document.querySelector('[data-testid="availability-message"]')?.textContent || 'Unknown';
                     // --- Monthly price extraction (updated for current Verizon DOM) ---
                    const monthlyPriceElement =
                       document.querySelector('[data-testid="price-per-month"]') ||
                       document.querySelector('[data-testid*="monthly-price"]') ||
                       document.querySelector('[class*="dppPrice"]') ||
                       document.querySelector('p:has(span[data-testid="price-per-month"])');

                    const monthlyPriceRaw = monthlyPriceElement
                        ? monthlyPriceElement.textContent.trim()
                        : 'N/A';

                    const key = `${colorValue}_${storageValue}`;
                    // --- Trade-in Extraction (Updated for current Verizon DOM) ---
                    const tradeInSelectors = [
                        'section:has(h2:contains("Trade"))',
                        'section:has(h3:contains("Trade"))',
                        '[data-testid*="tradein"]', 
                        '.trade-in-offer', 
                        'div[id*="tradein"]', 
                        'div[class*="tradein"]'
                    ];

                    const generalTradeInDetails = new Set();
                    for (const selector of tradeInSelectors) {
                        document.querySelectorAll(selector).forEach(el => {
                            const text = el.innerText.trim();
                            if (text.length > 10 && text.toLowerCase().includes('trade')) {
                                generalTradeInDetails.add(text);
                            }
                        });
                    }

                    const tradeInDetailsList = Array.from(generalTradeInDetails);
                    const tradeInAvailable = tradeInDetailsList.length > 0;
                    const tradeInStatus = tradeInAvailable ? "Yes" : "No";

                    await page.waitForTimeout(500);


                    deviceData.prices[key] = {
                        color: colorValue,
                        storage: storageValue,
                        available_colors: available_colors,
                        available_storages: available_storages,
                        fullPrice: cleanPrice(fullPriceRaw),
                        monthlyPrice: cleanPrice(monthlyPriceRaw),
                        availability: availability.trim() || 'Unknown',
                        tradein: tradeInStatus,
                        tradein_details: tradeInDetailsList,
                        promos: []
                    };

                } catch (e) {
                    console.error(`Error selecting/extracting variant ${colorValue} ${storageValue}:`, e);
                }
            }
        }
    } catch (e) {
        console.error('Error during main extraction loop:', e);
    }
    return deviceData;
}
"""


async def _extract_device_links(device_url, llm_config, crawler, city) -> Tuple[List[Dict[str, str]], Any]:
    # Create a custom extraction strategy that combines DOM and LLM
    def _create_device_links_strategy():
        return LLMExtractionStrategy(
            llm_config=llm_config,
            schema={
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                        "name": {"type": "string"},
                        "brand": {"type": "string"}
                    },
                    "required": ["url", "name"]
                }
            },
            instruction="""
Analyze the Verizon smartphones catalog page and extract:

1. Device Links:
   - Look for <a> tags with href containing '/smartphones/'
   - Ensure URLs are absolute (starting with https://www.verizon.com)
   - Extract from both grid view and list view

2. Device Names:
   - Find product names in data-testid="product-name" elements
   - Include full marketing names (e.g., "iPhone 15 Pro Max")
   - Remove any promotional text or pricing

3. Brand Names:
   - Look for brand names in data-testid="product-brand"
   - Common brands: Apple, Samsung, Google

Return a list of objects with 'url' and 'name' for each device found.
Ensure all URLs are complete and valid.
""",
            custom_js="""
async () => {
    const devices = [];
    const productCards = document.querySelectorAll('[data-testid="product-card"], .product-card');
    
    for (const card of productCards) {
        try {
            const link = card.querySelector('a[href*="/smartphones/"]');
            const nameEl = card.querySelector('[data-testid="product-name"]') || 
                          card.querySelector('h3');
            const brandEl = card.querySelector('[data-testid="product-brand"]');
            
            if (link && nameEl) {
                devices.push({
                    url: link.href,
                    name: nameEl.textContent.trim(),
                    brand: brandEl ? brandEl.textContent.trim() : ''
                });
            }
        } catch (e) {
            console.error('Error processing card:', e);
        }
    }
    return devices;
}
"""
        )
 
    links = []
    _errors = []
    for pageNum in range(1, 7):
        device_page_url = f"{device_url}/page-{pageNum}" if not device_url.endswith('/') \
            else f"{device_url}page-{pageNum}"
        logger.info(f"Phase 1: Scraping initial phone list from: {device_page_url}")
        device_links_strategy = _create_device_links_strategy()
        result = await crawler.arun(
                url=device_page_url,
                config=CrawlerRunConfig(
                    extraction_strategy=device_links_strategy,
                    scan_full_page=True,
                    wait_until="domcontentloaded",
                ),
                timeout=LONG_TIMEOUT_PER_URL
            )
        if device_links_strategy and device_links_strategy.total_usage:
            logTokenUsage(device_page_url, CATEGORY_DEVICES, device_links_strategy.total_usage)
    
        if result.success:
            if result.html:
                saveHTML(CARRIER_VERIZON, CATEGORY_DEVICES, city, f"{CATEGORY_DEVICES}-{pageNum}.html", result.html)
            try:
                links_ = json.loads(result.extracted_content)
                links.extend([link for link in links_ if link.get('url') and 'verizon.com/smartphones/' in link['url']])
                logger.info(f"Phase 1: Found {len(links_)} valid base phone links in page {pageNum}")
            except json.JSONDecodeError as e:
                logger.error("Phase 1: Error decoding JSON for the initial phone list.")
                _errors.append(e)
        else:
            logger.error(f"Phase 1: Error scraping initial phone list in page {pageNum}: {result.error_message}")
            _errors.append(result.error_message)
    return dedupe_url_entries(links), _errors


async def run_with_concurrency_limit(task_coroutine, semaphore):
    async with semaphore:
        return await task_coroutine


def _get_variant_list_per_device(link_data: Dict[str, str], result: Any) -> Tuple[Dict[str, List[Dict[str, Any]]], Union[Exception, None]]:
    """Process device variants from a single device page. Uses the combined data from wait_and_extract_prices."""
    base_url = link_data['url']
    data = {}

    if isinstance(result, Exception):
        logger.error(f"Phase 2: Error processing variants for {link_data['name']}: {repr(result)}")
        return data, result

    if not result.success:
        logger.error(f"Phase 2: Failed to extract variants for {link_data['name']}: {result.error_message}")
        return data, Exception(result.error_message)

    try:
        if not result.extracted_content:
            logger.warning(f"No content extracted for {base_url}")
            return data, ValueError("No content extracted")
            
        extracted_data = json.loads(result.extracted_content)

        # Handle case where LLM returns a list of objects instead of a single one
        if isinstance(extracted_data, list):
            merged_data = {"prices": {}, "promos": []}
            for item in extracted_data:
                if isinstance(item, dict):
                    if "prices" in item and isinstance(item.get("prices"), dict):
                        merged_data["prices"].update(item["prices"])
                    if "promos" in item and isinstance(item.get("promos"), list):
                        for promo in item["promos"]:
                            # Simple uniqueness check based on title and description
                            is_unique = True
                            for existing_promo in merged_data["promos"]:
                                if existing_promo.get("title") == promo.get("title") and existing_promo.get("description") == promo.get("description"):
                                    is_unique = False
                                    break
                            if is_unique:
                                merged_data["promos"].append(promo)
            extracted_data = merged_data
            
        if not isinstance(extracted_data, dict) or 'prices' not in extracted_data:
            logger.error(f"Invalid or incomplete data structure for {base_url}. Extracted content: {result.extracted_content}")
            return data, ValueError("Incomplete data structure")
            
        prices_map = extracted_data['prices']
        
        limitDeviceVariants = get_device_variants_limit()
        data[base_url] = []
        
        for key, price_info in prices_map.items():
            # Get color and storage from the price_info object, where it's now stored
            color = price_info.get('color', 'N/A')
            storage = price_info.get('storage', 'N/A')
                
            # Create device variant with all available information
            device_data = {
                'url': base_url,
                'model': link_data['name'],  # Use link name as the default model name
                'brand': link_data.get('brand'),
                'color': color,
                'storage': storage,
                'available_colors': price_info.get('available_colors', []),
                'available_storages': price_info.get('available_storages', []),
                'price': price_info.get('fullPrice', 'N/A'),
                'monthly_price': price_info.get('monthlyPrice', 'N/A'),
                'availability': price_info.get('availability', 'Unknown'),
                'tradein': price_info.get('tradein', 'N/A'),
                'tradein_details': price_info.get('tradein_details', []),
                'promotions': price_info.get('promos', [])
            }
            
            data[base_url].append(device_data)
            
            # Apply variant limit if set
            if limitDeviceVariants > 0 and len(data[base_url]) >= limitDeviceVariants:
                break
                
        logger.info(f"Successfully extracted {len(data[base_url])} variants for {link_data['name']}")
        return data, None
        
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON for {base_url}: {e}")
        return data, e
    except Exception as e:
        logger.error(f"Unexpected error processing {base_url}: {e}")
        return data, e


async def _extract_device_variants(llm_config: LLMConfig, crawler: AsyncWebCrawler, device_links: List[Dict[str, str]]) -> Tuple[Dict[str, List[Dict[str, Any]]], Union[Exception, None]]:
    """Extract variants and promotions for device detail pages using browser interaction (custom_js) to click and capture."""
    if not device_links:
        return {}, None

    # CRITICAL FIX: The custom_js must include all helper functions (like wait_forElements) 
    # that the main extraction function (wait_and_extract_prices) calls.
    # The final string passed to custom_js must be the function to be executed.
    
    # We combine the wait_for_condition function (as it's a global dependency) and the main extraction logic.
    # The original implementation was not a valid JS script that would return data.
    # This version defines the necessary functions and then executes the main extraction logic.
    wait_for_def = wait_for_condition.replace("waitForElements();", "")
    full_extraction_js = f"""
(async () => {{
    // Define the helper function from wait_for_condition
    {wait_for_def}

    // The main extraction logic from wait_and_extract_prices
    const main_logic = {wait_and_extract_prices};
    
    // Execute and return the result. 'page' is provided by crawl4ai.
    return await main_logic(page);
}})()
"""
    
    # CRITICAL REFINEMENT: Use a unified custom_js strategy for Phase 2 to ensure we click through variants and capture data
    variants_extraction_strategy = LLMExtractionStrategy(
        llm_config=llm_config,  # LLM is not used for extraction here, but is required by the class structure
        schema={
            "type": "object",
            "properties": {
                "prices": {
                    "type": "object",
                    "additionalProperties": {
                        "type": "object",
                        "properties": {
                            "color": {"type": "string"},
                            "storage": {"type": "string"},
                            "available_colors": {"type": "array", "items": {"type": "string"}},
                            "available_storages": {"type": "array", "items": {"type": "string"}},
                            "fullPrice": {"type": "string"},
                            "monthlyPrice": {"type": "string"},
                            "availability": {"type": "string"},
                            "tradein_details": {"type": "array", "items": {"type": "string"}},
                            "promos": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "title": {"type": "string"},
                                        "description": {"type": "string"},
                                        "value": {"type": "string"},
                                        "expiry": {"type": "string"},
                                        "terms": {"type": "string"},
                                        "variant": {"type": "string"}
                                    }
                                }
                            }
                        }
                    }
                },
                "promos": {"type": "array"}
            }
        },
        instruction="The user wants to extract device variant information. The provided custom javascript will be executed on the page, and it " \
        "will return a JSON object with 'prices' and 'promos' keys. Your task is to return this JSON object without any modifications. The keys " \
        "of the 'prices' object are in 'color_storage' format and must be preserved.",
        # Pass the ENTIRE logic as the custom_js. 
        # The LLMExtractionStrategy will execute this function string in the browser context.
        custom_js=full_extraction_js
    )
 
    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)
    logger.info(f"Phase 2: Processing {len(device_links)} device detail pages...")
    
    # We must run with the complex custom_js that simulates clicks, which requires passing the JS function string to 'custom_js'
    variant_tasks = [
        run_with_concurrency_limit(
            crawler.arun(
                url=link['url'],
                config=CrawlerRunConfig(
                    extraction_strategy=variants_extraction_strategy,
                    wait_until="domcontentloaded",
                    scan_full_page=True,
                    # This tells the browser to wait for the JS condition *before* running the extraction_strategy
                    wait_for=f"js:{wait_for_condition}",
                    ),
                timeout=LONG_TIMEOUT_PER_URL
            ),
            semaphore
        )
        for link in device_links
    ]

    variants_data = {}
    for index, result in enumerate(await asyncio.gather(*variant_tasks, return_exceptions=True)):
        if variants_extraction_strategy and variants_extraction_strategy.usages:
            logTokenUsage(device_links[index]['url'], CATEGORY_DEVICES, variants_extraction_strategy.usages[-1])

        data, error = _get_variant_list_per_device(device_links[index], result)
        if not error:
            variants_data.update(data) 
            logger.info(f"Successfully processed variants for {device_links[index]['name']}")
        else:
            logger.error(f"Failed to process {device_links[index]['url']}: {error}")

    logger.info(f"Phase 2: Successfully extracted {sum(len(v) for v in variants_data.values())} device variants across {len(variants_data)} devices.")
    return variants_data, None

# All other functions remain the same. The fix is confined to this one function.


def _create_device(zip_code, city_name, state, extracted_at, variant_data, current_url, item) -> Tuple[Union[Dict[str, Any], None], Union[Exception, None]]:
    """Helper to structure the final DeviceVariant data."""
    try:
        # Base information
        item['carrier'] = 'Verizon'
        item['zip_code'] = zip_code
        item['city'] = city_name
        item['state'] = state
        item['extracted_at'] = extracted_at
        item['url'] = current_url
        item['category'] = CATEGORY_DEVICES
        
        # Model and brand from the initial link data, with fallbacks from LLM/scraped data
        item['model'] = item.get('model') or variant_data.get('model')
        item['brand'] = item.get('brand') or variant_data.get('brand')
        
        if not item.get('brand') and item.get('model'):
            # Simple heuristic for brand if LLM/link data missed it
            item['brand'] = item['model'].split(' ', 1)[0]
        else:
            item['brand'] = item.get('brand') or 'Unknown'

        # Set family based on model name
        if item.get('model'):
            family_name = item['model']
            suffixes = ['Pro', 'Max', 'Plus', 'Mini', 'Ultra']
            # Iteratively remove suffixes from the end of the model name
            modified = True
            while modified:
                modified = False
                for suffix in suffixes:
                    if family_name.endswith(f' {suffix}'):
                        family_name = family_name[:-len(f' {suffix}')]
                        modified = True
            item['family'] = family_name
        else:
            item['family'] = None
        
        # Color and storage normalization
        raw_color = item.get('color') or variant_data.get('color') or 'Unknown'
        item['color'] = raw_color.title()

        raw_storage = item.get('storage') or variant_data.get('storage') or 'Unknown'
        item['storage'] = raw_storage.replace(' ', '').upper()
        
        # Price and availability - ensure they are cleaned
        price_str = str(item.get('price', 'N/A')).strip()
        monthly_price_str = str(item.get('monthly_price') or item.get('monthlyPrice') or 'N/A').strip()

        
        def _clean_price(price_text):
            if price_text == 'N/A' or not price_text:
                return 'N/A'
            # Remove all commas, then keep only digits and the decimal point
            return re.sub(r'[^\d.]', '', price_text.replace(',', ''))

        item['price'] = _clean_price(price_str)
        item['monthlyPrice'] = _clean_price(monthly_price_str)
        item['availability'] = item.get('availability') or 'Unknown'
        try:
            monthly_value = re.sub(r'[^\d.]', '', str(item.get('monthly_price') or item.get('monthlyPrice') or ''))
            item['monthly_price'] = float(monthly_value) if monthly_value else 0.0
        except Exception:
            item['monthly_price'] = 0.0

        # Ensure tradein is boolean
        # Preserve Yes/No text but keep boolean usable downstream
        tradein_value = str(item.get('tradein', '')).strip().lower()
        item['tradein'] = "Yes" if tradein_value in ('true', 'yes', '1', 'available') else "No"

        # Ensure tradein_details is a readable string
        td = item.get('tradein_details')
        if isinstance(td, list): 
             item['tradein_details'] = "\n---\n".join([d.strip() for d in td if d.strip()])
        elif td in [None, 'N/A']:
            item['tradein_details'] = ""

        
        # Create unique variant key
        item['variant_key'] = (
            f"vzw_{item['model']}_{item['storage']}_{item['color']}_{zip_code}"
            .replace(" ", "_")
            .replace("/", "-")
            .lower()
        )
        
        # Ensure 'promotions' is an array of dicts
        item['promotions'] = [p for p in item.get('promotions', []) if isinstance(p, dict)]

        # CRITICAL: We use a model_dump to conform to the Pydantic model structure 
        # (Assuming DeviceVariant is a Pydantic BaseModel)
        return DeviceVariant(**item).model_dump(), None
    # except ValidationError as e:
    #     logger.warning(f"Pydantic validation error for variant data from {current_url}: {e}")
    #     return None, e
    except Exception as e:
        logger.error(f"Unexpected error during device creation for {current_url}: {e}")
        return None, e

# The merge logic (SYSTEM_PROMPT, USER_PROMPT) is kept for scenarios where multiple LLM extractions might occur, 
# but it's less critical now that Phase 2 is the primary extraction.


SYSTEM_PROMPT = f"""
You are an expert in smartphones, phones and their variations.  You are also an expert in 
merging multiple JSON objects in a list into a canonical single JSON object.  Your task
is to analyze the given JSON list and then return a single canonical JSON object that merges
the objects using the best available values from each object.  Just output the JSON and nothing
else.  If you can't merge successfully return the first JSON object from the input list.
Use {DeviceVariant.model_json_schema()} as the schema for the return object
"""

USER_PROMPT = """
Given the list of JSONs, give a single merged JSON
JSON: {}
"""


async def _get_device_data(zip_code, city_name, state, extracted_at, crawler, variants_map: Dict[str, List[Dict[str, Any]]], llm_config: LLMConfig) -> List[Dict[str, Any]]:
    """
    Phase 3: Final data enrichment using LLM on the base URL for non-variant-specific info.
    The core variant-specific data (prices/promos) is already collected in Phase 2.
    """
    logger.info("Phase 3: Final data enrichment for device metadata and general deals...")
    device_data = []

    for url, vlist in variants_map.items():
        if not vlist:
            continue

        # Step 1: LLM-based extraction for rich metadata and promotions
        # This LLM run is to get general device info (features) and non-variant-specific promotions.
        llm_extraction_strategy = LLMExtractionStrategy(
            llm_config=llm_config,
            schema={
                "type": "object",
                "properties": {
                    "general_promotions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "description": {"type": "string"},
                                "value": {"type": "string"},
                                "terms": {"type": "string"}
                            }
                        }
                    },
                    "device_info": {
                        "type": "object",
                        "properties": {
                            "brand": {"type": "string"},
                            "model": {"type": "string"},
                            "key_features": {"type": "array", "items": {"type": "string"}}
                        }
                    }
                }
            },
            instruction="""
Analyze the page for general device information and non-variant-specific promotional offers:

1. Device Information:
   - Exact brand name and model
   - Key features and specifications (list as key_features)
   
2. General Promotional Offers:
   - Trade-in deals, New line promotions, Special discounts not tied to a specific color/storage.
   - Capture Title, Description, Value, and Terms.

Format as JSON with 'general_promotions' array and 'device_info' object.
"""
        )

        llm_result = await crawler.arun(
            url=url,
            config=CrawlerRunConfig(
                extraction_strategy=llm_extraction_strategy,
                wait_until="domcontentloaded",
                scan_full_page=True,
                wait_for=f"js:{wait_for_condition}"  # Ensure page is loaded before asking LLM
            ),
            timeout=LONG_TIMEOUT_PER_URL
        )

        general_data = {}
        if llm_extraction_strategy and llm_extraction_strategy.total_usage:
            logTokenUsage(url, CATEGORY_DEVICES, llm_extraction_strategy.total_usage)

        if llm_result.success and llm_result.extracted_content:
            try:
                parsed_data = json.loads(llm_result.extracted_content)
                if isinstance(parsed_data, list):
                    merged_data = {"general_promotions": [], "device_info": {}}
                    for item in parsed_data:
                        if isinstance(item, dict):
                            if "general_promotions" in item and isinstance(item.get("general_promotions"), list):
                                merged_data["general_promotions"].extend(item.get("general_promotions", []))
                            if "device_info" in item and isinstance(item.get("device_info"), dict):
                                merged_data["device_info"].update(item.get("device_info", {}))
                    general_data = merged_data
                else:
                    general_data = parsed_data
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse LLM data for {url}: {e}")

        # Step 2: Combine data from Phase 2 (vlist) with general info (general_data)
        for variant_data in vlist:
            
            # Start with the core variant data from Phase 2
            item = variant_data.copy()

            # Merge device_info from LLM run (if available)
            device_info = general_data.get('device_info', {})
            item['model'] = device_info.get('model') or item.get('model')
            item['brand'] = device_info.get('brand') or item.get('brand')
            item['key_features'] = device_info.get('key_features', [])
            
            # Merge general_promotions with variant-specific promotions
            variant_promos = item.get('promotions', [])
            general_promos = general_data.get('general_promotions', [])
            
            # Ensure unique promotions only
            all_promos = {
                (p.get('title'), p.get('description')): p for p in variant_promos
            }
            for promo in general_promos:
                key = (promo.get('title'), promo.get('description'))
                if key not in all_promos:
                    all_promos[key] = promo
            
            item['promotions'] = list(all_promos.values())

            # Finalize the device object
            device, error = _create_device(
                zip_code=zip_code,
                city_name=city_name,
                state=state,
                extracted_at=extracted_at,
                variant_data=variant_data,
                current_url=url,
                item=item  # Pass the combined dictionary
            )
            
            if device and not error:
                device_data.append(device)
            elif error:
                logger.error(f"Failed to create final device object for variant in {url}: {error}")

    logger.info(f"Phase 3: Successfully finalized {len(device_data)} phone variants.")
    return device_data


async def _extract_deals(zip_code, city_name, state, extracted_at, url, llm_config, crawler) -> Tuple[List[Any], Union[Exception, None]]:
    _deals_strategy = LLMExtractionStrategy(
            llm_config=llm_config,
            schema=DealsPageData.model_json_schema(),
            instruction=(
                "Extract the list of current deals. For each deal, extract the deal_key (leave blank for now), "
                "carrier (set to 'Verizon'), name, and brand, terms of the deal and device details. The output MUST be a single "
                f"JSON object containing a list named '{CATEGORY_DEALS}'."
            )
        )
 
    logger.info(f"Phase 4: Starting scrape for {CATEGORY_DEALS}...")
    result = await crawler.arun(
            url=url,
            config=CrawlerRunConfig(
                extraction_strategy=_deals_strategy,
                wait_until="domcontentloaded",
            ),
            timeout=LONG_TIMEOUT_PER_URL
        )
 
    data = []  
    error = None  
    if _deals_strategy and _deals_strategy.total_usage:
        logTokenUsage(url, CATEGORY_DEALS, _deals_strategy.total_usage)
 
    if isinstance(result, Exception) or not result.success:
        error_msg = result.error_message if not isinstance(result, Exception) else repr(result)
        logger.error(f"Phase 4: Error scraping {CATEGORY_DEALS} from {url}: {error_msg}")
    else:
        if result.html:
            saveHTML(CARRIER_VERIZON, CATEGORY_DEALS, city_name, f"{CATEGORY_DEALS}.html", result.html)

        try:
            # Handle list of dicts or single dict output from LLM
            extracted_data = json.loads(result.extracted_content)
            extracted_data_dict = extracted_data[0] if isinstance(extracted_data, list) and extracted_data else extracted_data
            final_list = extracted_data_dict.get(CATEGORY_DEALS)
 
            if final_list and isinstance(final_list, list):
                for item in final_list:
                    item['carrier'] = 'Verizon'  # Set carrier to 'Verizon'
                    item['extracted_at'] = extracted_at
                    item['zip_code'] = zip_code
                    item['city'] = city_name
                    item['state'] = state
 
                    deal_name = item.get('name', 'Unknown_Deal')
                    # Robust sanitization for deal key
                    sanitized_name = re.sub(r'[^\w]', '', deal_name).lower()[:50] 
                    item['deal_key'] = f"vzw_{zip_code}_{sanitized_name}"  
                    item['brand'] = item.get('brand') or 'Verizon' 
                    item['model'] = item.get('model') or ""

                    # Ensure key fields are present for Pydantic model
                    item['name'] = item.get('name', 'Unknown Deal')
                    item['terms'] = item.get('terms', 'Not Specified')
                    
                logger.info(f"Phase 4: Successfully scraped {len(final_list)} items for {CATEGORY_DEALS}.")
                data = final_list
            else:
                logger.warning(f"Phase 4: Could not find the expected '{CATEGORY_DEALS}' list in the extracted data from {url}.")
                data = []
                error = ValueError(f"{CATEGORY_DEALS} processing failed")
        except KeyError | json.JSONDecodeError as e:
            logger.error(f"Phase 4: Error decoding JSON for {CATEGORY_DEALS} from {url}.")
            error = e
    return data, error


async def _scrape(vzw_url, city, location) -> Tuple[List[Any], List[Any], List[Any]]:
    """
    Scrapes phone variants and deals from Verizon and returns the results.
    """
    # Assuming location object has zip_code, city, and state
    zip_code = location.get('zip_code') or '00000' 
    city_name = location.get('city') or 'Unknown'
    state = location.get('state') or 'NA'
    extracted_at = datetime.now().date().isoformat()
 
    m, config = get_crawler4ai_llmconfig()
    llm_config = LLMConfig(**config)

    # Use a session-based crawler for better state management
    proxy, proxydict = getProxy(city)
    # async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy=getProxy(city))) as crawler:
    async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy_config=proxydict)) as crawler:
        logger.info(f"Starting to scrape Verizon data for {location} using {m}")
        scraped_data = {
            CATEGORY_PLANS: [],
            CATEGORY_DEVICES: [],
            CATEGORY_DEALS: []
        }
 
        # Phase 1: Get list of device links
        device_links_list, error = await _extract_device_links(VZ_URLS[CATEGORY_DEVICES], llm_config, crawler, city)
        if error:
            logger.warning(f"Received errors from collecting device links {error}")
            logger.warning(f"Received {len(device_links_list)} device links, proceeding with those devices")
        if device_links_list:
            # Phase 2: Extract all variants, prices, and variant-specific promos
            device_links_list = filterDeviceURLs(device_links_list)
            variants_map, error = await _extract_device_variants(llm_config, crawler, device_links_list)
            
            scraped_data[CATEGORY_DEVICES] = device_data = []
            
            if not error and variants_map:
                # Phase 3: Final data enrichment and Pydantic object creation
                device_data.extend(await _get_device_data(zip_code, city_name, state, extracted_at, crawler, variants_map, llm_config))
                logger.info(f"Phase 3: Successfully finalized {len(device_data)} final phone variants.")

        # Phase 4: Extract general deals
        deals, error = await _extract_deals(zip_code, city_name, state, extracted_at, VZ_URLS[CATEGORY_DEALS], llm_config, crawler)
        if not error:
            scraped_data[CATEGORY_DEALS] = deals
            
        # Save results (assuming these utility functions exist and work)
        saveAsJsonToFile(CARRIER_VERIZON, CATEGORY_DEVICES, city, scraped_data[CATEGORY_DEVICES])
        saveAsJsonToFile(CARRIER_VERIZON, CATEGORY_DEALS, city, scraped_data[CATEGORY_DEALS])

        logger.info("Scraping complete. Returning data to loader.")
        return [], scraped_data[CATEGORY_DEVICES], scraped_data[CATEGORY_DEALS]


def scrape(vzw_url, city, location) -> Tuple[List[Any], List[Any], List[Any]]:
    # CRITICAL: This needs to handle the main execution flow
    return asyncio.run(_scrape(vzw_url, city, location))
