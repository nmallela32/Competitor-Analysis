from playwright.sync_api import sync_playwright
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError

from dotenv import load_dotenv
import os

from typing import Optional
import os, json, time

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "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")
OPENAI_MODEL   = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
T_MOBILE_BASE_URL = "https://www.t-mobile.com"

COOKIE_SELECTORS = [
    "button:has-text('Accept')","button:has-text('Agree')",
    "button[aria-label*='Accept']","[data-test*='accept']"
]

def scrape_device_promotions(url, page, brand, model):
    device_promotions = []
    try:
        promo_card_button = page.locator("div.upf-productCard__promo button.upf-productCard__promo--action").first
        promo_card_button.wait_for(state="visible", timeout=120000)
        promo_card_button.click(force=True)
        promoDetails = page.locator("div.upf-productPromoDetails")
        promoDetails.wait_for(state="attached", timeout=60000)
   
        promo_html = promoDetails.inner_html()
        systemPrompt = build_deals_system_prompt()
        userPrompt = build_deals_user_prompt(promo_html)
    
        device_promotions = openai_chat_json(systemPrompt, userPrompt)
        device_promotions = device_promotions["promotions"]
        for promotion in device_promotions:
            promotion["carrier"] = "tmobile"
            promotion['brand'] = brand
            promotion['model'] = model
    except Exception as e:
            print(f"Error scraping promotions for URL {url}:", e)
    return device_promotions

def scrape_device_variants(url, frame, brand, model):
    device_variants = []
    try:
        frame.wait_for_selector("fieldset.upf-skuSelector__group--storage label.upf-skuSelector__label", timeout=60000)
        storage_labels = frame.locator("fieldset.upf-skuSelector__group--storage label.upf-skuSelector__label")
        storage_count = storage_labels.count()
        print(f"Found {storage_count} storage options")
            
        prev_price = ""
        for i in range(storage_count):
            try:
                storage_label = frame.locator(
                    "fieldset.upf-skuSelector__group--storage label.upf-skuSelector__label"
                ).nth(i)
                storage_sku = storage_label.locator("input").get_attribute("data-upf-product-sku")
                print(f"\nClicking storage: {storage_sku}")
                storage_label.click(force=True)
                    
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
                      "colors": colors,
                      "storage": storage_sku,
                      "price": price,
                      "carrier": "tmobile",
                      "category": "smartphones"
                    })
                    
            except TimeoutError:
                print(f"Storage {i} click failed or no color options")
                continue
    except Exception as e:
            print(f"Error scraping deviace variants for URL {url}:", e)
    return device_variants
    

def open_page(ctx, url):
    page = ctx.new_page()
    page.goto(url, wait_until="domcontentloaded", timeout=120000)
    for sel in COOKIE_SELECTORS:
        try:
            page.locator(sel).first.click(force=True)
            page.wait_for_timeout(5000)
            break
        except:
            pass
    return page

def scrape_device(url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width": 1320, "height": 1800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
        )
        
        device_variants = []
        device_promotions = []

        try:
            print(f"Navigating to page {url}...")
            page = open_page(ctx, url)
            frame = page.frame(url=url) or page
            
            brand = (frame.locator("div.upf-product-manufacturer").text_content() or "").strip()
            model = (frame.locator("h1.upf-headline__title span").text_content() or "").strip()
            
            device_promotions = scrape_device_promotions(url, page, brand, model)
            
            page.close()
            page = open_page(ctx, url)
            frame = page.frame(url=url) or page
            
            device_variants = scrape_device_variants(url, frame, brand, model)

        except Exception as e:
            print("Error scraping page:", e)
        finally:
            if page:
                page.close()
            if browser:
                browser.close()

    return device_variants, device_promotions

def scrape_devices(full_urls, max_threads=8):
    Deviceresults = []
    PromotionResults = []

    with ThreadPoolExecutor(max_workers=max_threads) as executor:
        # submit all tasks
        futures_to_url = {executor.submit(scrape_device, url): url for url in full_urls}
        print(f"Submitted {len(futures_to_url)} tasks")

        for future in as_completed(futures_to_url):
            url = futures_to_url[future]
            try:
                device_variants, device_promotions = future.result(timeout=1200)
                Deviceresults.extend(device_variants)
                PromotionResults.extend(device_promotions)
                print(f"Scraping completed for URL: {url}")
            except TimeoutError:
                print(f"Timeout while scraping URL: {url}")
            except Exception as e:
                print(f"Error scraping URL {url}: {e}")

    print(f"Total Devices collected: {len(Deviceresults)}, Total Promotions collected: {len(PromotionResults)}")
    print(f"Device Results: {Deviceresults} \n\n Promotion Results: {PromotionResults}")
    return Deviceresults, PromotionResults


def scrape(url):
    device_urls = set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width": 1320, "height": 1800},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"),
            java_script_enabled=True,
            accept_downloads=False
            # proxy={
            #  "server": "http://brd.superproxy.io:33335",
            #  "username": "brd-customer-hl_0d69e83b-zone-residential_proxy1",
            #  "password": "lo9f035bdukw"
            # }
        )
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
        
        page.wait_for_selector("div.upf-productCard__content a[itemprop='url']", timeout=60000)
        urls = page.eval_on_selector_all(
            "div.upf-productCard__content a[itemprop='url']",
            "elements => elements.map(el => el.getAttribute('href'))"
        )
        device_urls = sorted({f"{T_MOBILE_BASE_URL}{u}" for u in urls if u and u.startswith("/cell-phone")})
        page.close()
        browser.close()
        # set(list(device_urls)[:5])
    devicesResults, promotionResults = scrape_devices(device_urls)
        
    
def openai_chat_json(system: str, user: str) -> Optional[dict]:
    if not OPENAI_API_KEY:
        return None
    
    # New 1.x SDK
    try:
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY)
        resp = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[{"role":"system","content":system},{"role":"user","content":user}],
                response_format={"type":"json_object"},
                temperature=0,
            )
        content = resp.choices[0].message.content
        return _extract_best_json(content)
    except Exception as e:
        print(e)
        return None

def _extract_best_json(text: str):
    try:
        return json.loads(text)
    except Exception:
        pass
    return None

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
        f"Return the output strictly as JSON array.\n"
    )
    return text
    
if __name__ == "__main__":
    load_dotenv()
    scrape("https://www.t-mobile.com/cell-phones")
    
    
   