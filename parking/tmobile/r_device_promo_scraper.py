from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
import json, time
from logging import getLogger
import re
from signal import signal, SIGINT, SIGTERM
import threading
from time import sleep
from typing import Optional

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, expect

from cicore.v1 import get_device_variants_limit, get_devices_limit, getProxy, \
    extract_content, wait_rate_limit, saveAsJsonToFile, CATEGORY_DEVICES, \
    CARRIER_TMOBILE, CATEGORY_DEALS, saveHTML

from . import URLS as TMOBILE_URLS
from cicore.v1.tmobile.device_promo_scraper import isLocatorVisible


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

WINDOW_SIZE = "1980,1024"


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

    for _ in range(times):
        if locator.is_visible():
            logger.info(f"{locator} visible")
            return True, locator, llen
        for text in ["Not now","No"]:
            try:
                # did some popup come-up?  click
                page.locator(text).click(timeout=2000)
            except:
                pass
        sleep(wait)
    return False, locator, llen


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
        logger.info(f"Parsing the data with llm for {key}")
        device_promotions = chat_json(systemPrompt, userPrompt, f"{key}")
        wait_rate_limit()
        device_promotions = device_promotions["promotions"]
        for promotion in device_promotions:
            promotion["carrier"] = "T-Mobile"
            promotion['brand'] = brand
            promotion['model'] = model
    except Exception as e:
            logger.error(f"Error scraping promotions for URL {url}:", e)
    return device_promotions


def scrape_device_variants(url, page, frame, brand, model):
    limitDeviceVariants = get_device_variants_limit()
    device_variants = []
    try:
        storageSelector = "fieldset.upf-skuSelector__group--storage label.upf-skuSelector__label"
        frame.wait_for_selector(storageSelector, timeout=60000)
        storage_labels = frame.locator(storageSelector)
        storage_count = storage_labels.count()
        logger.info(f"Found {storage_count} storage options")
            
        prev_price = ""
        for i in range(storage_count):
            try:
                storage_label = frame.locator(storageSelector).nth(i)
                # isLocatorVisible(page, storage_label)
                storage_sku = storage_label.locator("input").get_attribute("data-upf-product-sku")
                logger.info(f"Clicking storage: {storage_sku}")
                storage_label.click()
                    
                frame.wait_for_function(
                        """(prev) => {
                        const el = document.querySelector('span.upf-pricing-selector__description[x-interpolate="{{payInFull}}"]');
                        return el && el.innerText.trim().length > 0 && el.innerText.trim() !== prev;
                        }""",
                        arg=prev_price,
                        timeout=120000
                )
                price_span = frame.locator('span.upf-pricing-selector__description[x-interpolate="{{payInFull}}"]')
                price = (price_span.text_content() or "").strip()
                prev_price = price
                
                frame.wait_for_selector("fieldset.upf-skuSelector__group--color", timeout=60000)
                color_labels = frame.locator("fieldset.upf-skuSelector__group--color label.upf-skuSelector__label")
                color_count = color_labels.count()
                colors = []
                for i in range(color_count):
                    label = color_labels.nth(i)
                    color_name = (
                        label.locator("input").get_attribute("data-upf-product-sku")
                        or label.locator("input").get_attribute("value")
                    )
                    colors.append(color_name)
                    
                device_variants.append({
                      "brand": brand,
                      "model": model,
                      "color": ", ".join(colors),
                      "storage": storage_sku,
                      "price": toPrice(price),
                      "carrier": "T-Mobile",
                      "category": "smartphones",
                      "family": "",
                      "availability": ""
                    })
                if limitDeviceVariants > 0 and len(device_variants) >= limitDeviceVariants:
                    break
                    
            except TimeoutError:
                logger.warning(f"Storage {i} click failed or no color options")
                continue
    except Exception as e:
            logger.error(f"Error scraping deviace variants for URL {url}:", e)
    return device_variants

    
def toPrice(price_str: str):
    if not price_str:
        return "0.0"
    cleaned = price_str.replace("$", "").replace(",", "")
    return cleaned


def open_page(ctx, url):
    from time import sleep as wait_for_seconds
    page = ctx.new_page()
    page.goto(url, wait_until="domcontentloaded")  # ,timeout=120000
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
            # page.locator(sel).first.click()
            # page.wait_for_timeout()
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
            frame = page.frame(url=url) or page

            brand = (frame.locator("div.upf-product-manufacturer").text_content() or "").strip()
            model = (frame.locator("h1.upf-headline__title span").text_content() or "").strip()

            logger.info(f"{url} loaded and processing for {brand} {model}")
            saveHTML(CARRIER_TMOBILE, CATEGORY_DEVICES, city, url.rsplit("/")[-1], page.content())
            device_promotions = scrape_device_promotions(url, page, brand, model)
            
            page.close()
            page = open_page(ctx, url)
            frame = page.frame(url=url) or page
            
            device_variants = scrape_device_variants(url, page, frame, brand, model)

        except Exception as e:
            logger.error("Error scraping page:", e)
        finally:
            if page:
                page.close()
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
    url = TMOBILE_URLS[CATEGORY_DEVICES]
    device_urls = set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, args=['--ignore-certificate-errors', f"--window-size={WINDOW_SIZE}"])
        proxy = getProxy(city)
        ctx = browser.new_context(
            locale="en_US",
            viewport=None,
            # viewport={"width": 1800, "height": 1800},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"),
            java_script_enabled=True,
            accept_downloads=False,
            proxy={"server": proxy} if proxy else None,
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
        saveHTML(CARRIER_TMOBILE, CATEGORY_DEVICES, city, f"{CATEGORY_DEVICES}.html", page.content())
        urls = page.eval_on_selector_all(
            "div.upf-productCard__content a[itemprop='url']",
            "elements => elements.map(el => el.getAttribute('href'))"
        )
        limitDevices = get_devices_limit()
        logger.info(f"Limiting URLs to scrape to {limitDevices}")
        if limitDevices <= 0:
            device_urls = sorted({f"{T_MOBILE_BASE_URL}{u}" for u in urls if u and u.startswith("/cell-phone")})
        else:
            device_urls = sorted({f"{T_MOBILE_BASE_URL}{u}" for u in urls if u and u.startswith("/cell-phone")})[:limitDevices]
        page.close()
        browser.close()
        # set(list(device_urls)[:5])
    devicesResults, promotionResults = scrape_devices(device_urls, city, location)
    saveAsJsonToFile(CARRIER_TMOBILE, CATEGORY_DEVICES, city, devicesResults)
    saveAsJsonToFile(CARRIER_TMOBILE, CATEGORY_DEALS, city, promotionResults)

    return [], devicesResults, promotionResults
        
    
def chat_json(system: str, user: str, id:str) -> Optional[dict]:
    try:
        content = extract_content(system, user)
        if not content:
            raise ValueError(f"Empty response from LLM for {id}")
        return json.loads(content)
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

    
def build_deals_user_prompt(html: str) -> str:
    text = (
        f"Extract all promotions from the following HTML snippet. For each promotion, extract:\n"
        f"name: The promo title or display name.\n"
        f"description: The promo description or long description.\n"
        f"HTML snippet:\n"
        f"{html}\n"
    )
    return text

    
if __name__ == "__main__":
    load_dotenv()
    scrape("https://www.t-mobile.com/cell-phones", "bangalore")
