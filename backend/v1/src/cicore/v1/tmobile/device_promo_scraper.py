from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
from logging import getLogger
import json, time
import re
from signal import signal, SIGINT, SIGTERM
import threading
from time import sleep
from typing import Any, Optional, Tuple

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, expect

from cicore.v1 import CARRIER_TMOBILE, CATEGORY_DEALS, CATEGORY_DEVICES, get_device_variants_limit, getProxy, extract_content, logTokenUsage, saveHTML, wait_rate_limit, \
    filterDeviceURLs, saveAsJsonToFile


T_MOBILE_BASE_URL = "https://www.t-mobile.com"

logger = getLogger(__name__)

COOKIE_SELECTORS = [
    "button:has-text('Accept')",
    "button:has-text('Agree')",
    "button[aria-label*='Accept']",
    "[data-test*='accept']",
    "[id*='cookie']",
    "[class*='cookie']",
    "[class*='consent']",
    "[aria-label*='cookie']"
]

WINDOW_SIZE="1980,1024"

def isLocatorVisible(page, locator, times=8, wait=0.5):
    """
    Custom implementation to check for enabled/visibility with a 
    wait interval (in seconds) for times along with a set of
    clicks for popup suppression
    if the locator given results in > 1, the first one is returned
    along with state
    """
    llen = 1
    try:
        expect(locator).to_have_count(1, timeout=9000)
    except AssertionError:
        llen = locator.count()
        logger.warning(f"=========== {llen} {locator} found, using the first")
        if llen == 0:
            return False, locator, llen
        locator = locator.first

    for i in range(times):
        if locator.is_visible():
            logger.info(f"{locator} visible")
            return True, locator, llen
        for text in ["Not now"]:
            try:
                # did some popup come-up?  click
                page.locator("Not now").click(timeout=2000)
            except:
                pass
        sleep(wait)
    return False, locator, llen

def waitForCount(locator, times=20, wait=1):
    for i in range(times):
        count = locator.count()
        if count > 0:
            return True, count        
        sleep(wait)
    return False, 0

PROMO_CLICKABLE = [
    "div[itemtype='https://schema.org/Offer']",
    "div.upf-productCard__promo",
    "button.upf-productCard__promo--action",
    "p"
]
PROMO_CLICKABLE = " ".join(PROMO_CLICKABLE).strip()

PROMO_TEXT_RE = re.compile(r"^See [1-9]\d* promotions", re.IGNORECASE)

def scrape_device_promotions(url, page, brand, model):
    key = f"{url}:{brand}:{model}"
    device_promotions = []
    try:
        promo_card_button = page.locator(PROMO_CLICKABLE).filter(has_text=PROMO_TEXT_RE, visible=True)
        visible, promo_card_button, llen = isLocatorVisible(page, promo_card_button)
        if not visible:
            logger.warning(f"{key} promotions not clickable to collect data, found {llen} elems")
            return device_promotions
        # promo_card_button.wait_for(state="visible", timeout=120000)
        promo_card_button.click()
        visible, promoDetails, llen = isLocatorVisible(page, page.locator("div.upf-productPromoDetails"))
        if not visible:
            logger.warning(f"{key} promotions not visible to collect data, found {llen} elems")
            return device_promotions
        # promoDetails.wait_for(state="attached", timeout=60000)
   
        promo_html = promoDetails.inner_html()
        page.keyboard.press("Escape")  # close the promo dialog
        systemPrompt = build_deals_system_prompt()
        userPrompt = build_deals_user_prompt(promo_html)
        logger.info(f"Parsing the promotions data with llm for {key}")
        device_promotions, usage = chat_json(systemPrompt, userPrompt, f"{key}")
        logTokenUsage(url, CATEGORY_DEALS, usage)
        wait_rate_limit()
        device_promotions = device_promotions["promotions"]
        for promotion in device_promotions:
            promotion["carrier"] = "T-Mobile"
            promotion['brand'] = brand
            promotion['model'] = model
    except Exception as e:
            logger.error(f"Error scraping promotions for URL {url}:", e)
    return device_promotions

def scrape_device_variants(url, page, brand, model):
    limitDeviceVariants = get_device_variants_limit()
    device_variants = []
    try:
        sleep(15)
        color_labels = page.locator("fieldset.upf-skuSelector__group--color label.color-swatch-card")
        color_count = color_labels.count()
        if color_count == 0:
            logger.warning(f"====== No colors found for {brand}, {model} =========")
        
        for i in range(color_count):
            color_label = color_labels.nth(i)
            color_name = color_label.locator("span.color-swatch-label").text_content().strip()
            color_label.scroll_into_view_if_needed()
            color_label.wait_for(state="visible", timeout=10000)
            color_label.click()
            page.wait_for_timeout(2000)
            key = f"{url}:{brand}:{model}:{color_name}"
            
            visible, pay_in_full_tab_button, llen = isLocatorVisible(page, page.locator("#pay-in-full-tab"))
            if not visible:
                logger.warning(f"{key} deviceOptions not clickable to collect data, found {llen} elems")
                continue
            pay_in_full_tab_button.click()
            
            visible, element, llen = isLocatorVisible(page, page.locator("#pay-in-full-tabpanel"))
            if not visible:
                logger.warning(f"{key} deviceOptions not visible to collect data, found {llen} elems")
                continue 
            html = element.inner_html()
            
            systemPrompt = build_deviceoptions_system_prompt()
            userPrompt = build_deviceoptions_user_prompt(html)
            logger.info(f"Parsing the device options data with llm for {key}")
            device_options, usage = chat_json(systemPrompt, userPrompt, f"{key}")
            logTokenUsage(url, CATEGORY_DEVICES, usage)
            
            device_options = device_options["deviceOptions"]
            for device_variant in device_options:
                device_variant["carrier"] = "T-Mobile"
                device_variant['brand'] = brand
                device_variant['model'] = model
                device_variant["color"] =  color_name
                device_variant["price"] = toPrice(device_variant["price"])
                device_variant["category"] = "smartphones"
                device_variant["family"] = ""
                device_variants.append(device_variant)
                if limitDeviceVariants > 0 and len(device_variants) >= limitDeviceVariants:
                    break
    except Exception as e:
            logger.error(f"Error scraping deviace variants for URL {url}:", e)
    return device_variants
    
def toPrice(price_str: str):
    if not price_str:
        return "0.0"
    cleaned = price_str.replace("$", "").replace(",", "")
    try:
        float_val = float(cleaned)
        return str(float_val)
    except:
        return "0.0"

def open_page(ctx, url):
    from time import sleep as wait_for_seconds
    page = ctx.new_page()
    page.goto(url, wait_until="domcontentloaded") #,timeout=120000
    total_height = page.evaluate("document.body.scrollHeight")
    increment = page.evaluate("window.innerHeight")
    to_height = 0
    count = 0
    while to_height < total_height and count < 8:
        page.evaluate(f"window.scrollTo(0, {to_height})")
        wait_for_seconds(0.2)
        total_height = page.evaluate("document.body.scrollHeight")
        to_height = to_height + increment
        count = count + 1
    page.evaluate("window.scrollTo(0, 0)")  # go back to top
    for sel in COOKIE_SELECTORS:
        try:
            for l in page.locator(sel).all():
                if l.is_visible() and l.is_enabled():
                    l.click(timeout=5000)
            break
        except Exception as e:
            logger.warn(f"Cookie selector {sel} not found or click error {e}")
    return page

def scrape_device(url, city, location):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, args=['--ignore-certificate-errors', f"--window-size={WINDOW_SIZE}"])
        ctx = browser.new_context(
            viewport=None,
            # viewport={"width": 1800, "height": 1800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
        )
        ctx.grant_permissions(["geolocation"], origin="https://www.t-mobile.com")
        ctx.set_geolocation({"latitude": location["latitude"], "longitude": location["longitude"]})
        device_variants = []
        device_promotions = []
        
        try:
            logger.info(f"Navigating to page {url}... for {city}")
            page = open_page(ctx, url)
            #frame = page.frame(url=url) or page
            saveHTML(CARRIER_TMOBILE, CATEGORY_DEVICES, city, "devices.html" , page.content())
            brand = (page.locator("div.upf-product-manufacturer").text_content() or "").strip()
            model = (page.locator("h1.upf-headline__title span").text_content() or "").strip()

            logger.info(f"{url} loaded and processing for {brand} {model}")

            device_variants = scrape_device_variants(url, page, brand, model)
            device_promotions = scrape_device_promotions(url, page, brand, model)

        except Exception as e:
            logger.error("Error scraping page: {e}")
        finally:
            if browser:
                browser.close()

    return device_variants, device_promotions

def scrape_devices(full_urls, city, location, max_threads=1):
    Deviceresults = []
    PromotionResults = []

    shutdown_event = threading.Event()
    def signal_handler(signum, frame):
        logger.warning(f"Received signal {signum}, shutting down...")
        shutdown_event.set()

    # Register signal handlers
    signal(SIGINT, signal_handler)
    signal(SIGTERM, signal_handler)

    try:
        with ThreadPoolExecutor(max_workers=max_threads) as executor:
            # submit all tasks
            futures_to_url = {executor.submit(scrape_device, url, city, location): url for url in full_urls}
            logger.info(f"Submitted {len(futures_to_url)} tasks")

            for future in as_completed(futures_to_url):
                url = futures_to_url[future]
                if shutdown_event.is_set():
                    logger.info("Shutdown event detected, cancelling remaining tasks...")
                    for f in futures_to_url:
                        f.cancel()  # cancel tasks that haven't started yet
                    break
                try:
                    device_variants, device_promotions = future.result(timeout=1200)
                    Deviceresults.extend(device_variants)
                    PromotionResults.extend(device_promotions)
                    logger.info(f"Scraping completed for URL: {url}")
                except TimeoutError:
                    logger.error(f"Timeout while scraping URL: {url}")
                except Exception as e:
                    logger.error(f"Error scraping URL {url}: {e}")
    except KeyboardInterrupt as e:
        logger.warning("KeyboardInterrupt received, shutting down executor...")
        shutdown_event.set()

    logger.info(f"Total Devices collected: {len(Deviceresults)}, Total Promotions collected: {len(PromotionResults)}")
    logger.info(f"Device Results: {Deviceresults} \n\n Promotion Results: {PromotionResults}")
    return Deviceresults, PromotionResults



def scrape(url, city, location):
    device_urls = set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, args=['--ignore-certificate-errors', f"--window-size={WINDOW_SIZE}"])
        proxy, proxydict = getProxy(city)
        ctx = browser.new_context(
            locale="en_US",
            viewport=None,
            # viewport={"width": 1800, "height": 1800},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"),
            java_script_enabled=True,
            accept_downloads=False,
            # proxy= {"server": proxy} if proxy else None,
            proxy= proxydict,
        )
        ctx.grant_permissions(["geolocation"], origin="https://www.t-mobile.com")
        ctx.set_geolocation({"latitude":location["latitude"], "longitude": location["longitude"]})
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        
        last_height = 0
        same_count = 0
        
        while True:
            # Scroll to bottom
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(2)  # allow JS to load new content

            # Measure scroll progress
            new_height = page.evaluate("document.body.scrollHeight")
            if new_height == last_height:
                same_count += 1
                if same_count >= 3:  # tried 3 times, no more new products
                    break
            else:
                same_count = 0
                last_height = new_height
        page.evaluate("window.scrollTo(0, 0)")  # scroll back to top
        page.wait_for_selector("div.upf-productCard__content a[itemprop='url']", timeout=60000)
        urls = page.eval_on_selector_all(
            "div.upf-productCard__content a[itemprop='url']",
            "elements => elements.map(el => el.getAttribute('href'))"
        )
        device_urls = [f"{T_MOBILE_BASE_URL}{u}" for u in urls if u and u.startswith("/cell-phone")]
        device_urls = filterDeviceURLs(device_urls)
        page.close()
        browser.close()

    devicesResults, promotionResults = scrape_devices(device_urls, city, location)
    
    saveAsJsonToFile(CARRIER_TMOBILE, CATEGORY_DEVICES, city, devicesResults)
    saveAsJsonToFile(CARRIER_TMOBILE, CATEGORY_DEALS, city, promotionResults)

    return [], devicesResults, promotionResults
        
    
def chat_json(system: str, user: str, id:str) -> Tuple[Optional[dict], Any]:
    try:
        content, usage = extract_content(system, user)
        if not content:
            raise ValueError(f"Empty response from LLM for {id}")
        return json.loads(content), usage
    except Exception as e:
        logger.error(f"Error in LLM interaction {repr(e)}", e)
        raise

def build_deals_system_prompt() -> str:
    return """
You are an intelligent web scraper specialized in extracting structured information from HTML content. 

Your task is to extract promotions from HTML snippets. Each promotion has two fields:
1. "name": The title of the promotion. This can be found in elements like:
   - <h4 class="upf-productPromoDetails__card--title" ...>...</h4>
   - x-text="promoDisplayName"
2. "description": The detailed description of the promotion. This can be found in elements like:
   - <p class="upf-productPromoDetails__card--description" ...>...</p>
   - x-text="promoDescription"
   
Expected output JSON format:
{
    "promotions": [
        {
            "name": "promotion name",
            "description": "promotion description"
        }
    ]
}

Only extract text content that is visible or meaningful. Ignore HTML tags unless the content is part of the description. 
Return the output strictly in JSON array format, each object within array has fields "name" and "description". 
Do not include any extra text or explanations.
    """
    
def build_deviceoptions_system_prompt() -> str:
    return """
You are an intelligent web scraper specialized in extracting structured information from HTML content. 

Your task is to extract info per device storage size from HTML snippets.
   
Expected output JSON format:
{
    "deviceOptions": [
        {
            "storage": "Storage size expressed in GB",
            "price": "Full price",
            "availability": "Whether device is available/out of stock. Defaults to available."
        }
    ]
}

Only extract text content that is visible or meaningful. Ignore HTML tags unless the content is part of the description. 
Return the output strictly in JSON array format.
Do not include any extra text or explanations.
    """
    
def build_deals_user_prompt(html: str) -> str:
    text = (
        f"Extract all promotions from the following HTML snippet. For each promotion, extract:\n"
        f"name: The promo title or display name.\n"
        f"description: The promo description or long description.\n"
        f"HTML snippet:\n"
        f"{html}\n"
    )
    return text

def build_deviceoptions_user_prompt(html: str) -> str:
    text = (
        f"Extract all device storage options from the following HTML snippet.\n"
        f"HTML snippet:\n"
        f"{html}\n"
    )
    return text
    
if __name__ == "__main__":
    load_dotenv()
    scrape("https://www.t-mobile.com/cell-phones", "bangalore")
