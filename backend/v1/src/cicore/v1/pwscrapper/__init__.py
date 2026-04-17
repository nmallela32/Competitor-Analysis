from datetime import date
import json
from logging import getLogger, INFO, DEBUG
from os import path, makedirs, getenv
from time import sleep as wait_for_seconds

from playwright.sync_api import sync_playwright
from playwright.sync_api._context_manager import PlaywrightContextManager
from playwright.sync_api._generated import Page

logger = getLogger(__name__)

from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

try:
    CI_PW_SCRAPE_MSG_COUNT = int(getenv("CI_PW_SCRAPE_MSG_COUNT", "10"))
except ValueError as ve:
    logger.warning(f"Invalid CI_PW_SCRAPE_MSG_COUNT value, defaulting to 10: {repr(ve)}")
    CI_PW_SCRAPE_MSG_COUNT = 10

class Device(BaseModel):
    """
    Pydantic model representing a telecommunications device (e.g., smartphone, tablet).
    """
    name: str = Field(..., description="The marketing name of the device (e.g., 'Galaxy S24', 'iPhone 15 Pro').")
    brand: str = Field(..., description="The manufacturer's brand name (e.g., 'Samsung', 'Apple').")
    colors: List[str] = Field(..., description="A list of available colors (e.g., ['Black', 'Silver', 'Blue']).")
    storage: str = Field(..., description="Internal storage capacity (e.g., '128GB', '512GB').")
    ram: str = Field(..., description="RAM size (e.g., '8GB', '12GB').")
    camera: str = Field(..., description="Main camera specification summary (e.g., '50MP + 12MP Dual Lens').")
    frontCamera: str = Field(..., description="Selfie camera specification summary (e.g., '50MP + 12MP Dual Lens').")
    url: Optional[str] = Field(None, description="The promotional or product page URL.")
    base_price: float = Field(..., ge=0, description="The full, upfront price of the device.")
    emi_monthly_charge: float = Field(..., ge=0, description="The monthly/periodical charge for the device installment.")
    exchange_offers_deals: Optional[List[str]] = Field(None, description="List of special offers or exchange deals available.")
    os: Optional[str] = Field(..., description="The pre-installed OS for the device")
    other: Optional[Dict[str, Any]] = Field(None, description="A dictionary for storing any extra, non-standard fields.")
    notes: Optional[str] = Field(..., description="Other details that are not classifiable but relevant information as ; separated list")

# --- Plan Model ---

class Plan(BaseModel):
    """
    Pydantic model representing a telecommunications service plan.
    """
    name: str = Field(..., description="The commercial name of the plan (e.g., 'Premium Unlimited', 'Basic Talk & Text').")
    since: date = Field(..., description="The date the plan became effective.")
    till: Optional[date] = Field(None, description="The date the plan ends (None if ongoing or indefinite).")
    recurring_charges: float = Field(..., ge=0, description="The base recurring charge for the plan (per period).")
    non_recurring_charges: float = Field(..., ge=0, description="One-time charges (e.g., activation fee).")
    talk_time_allowance: str = Field(..., description="Talk time included (e.g., 'Unlimited', '500 minutes').")
    data_allowance: str = Field(..., description="High-speed data included (e.g., '20 GB', 'Unlimited').")
    data_limit: str = Field(..., description="Speed-throttling limit or total data cap (per period, e.g., '50 GB/mo', 'No limit').")
    discount_per_additional_line: float = Field(..., ge=0, description="The discount applied for each extra line added to the plan.")
    region_geo: str = Field(..., description="The region or geographical area where the plan is available.")
    other: Optional[Dict[str, Any]] = Field(None, description="A dictionary for storing any extra, non-standard fields.")
    notes: Optional[str] = Field(..., description="Other details that are not classifiable but relevant information as ; separated list")

class Deal(BaseModel):
    """
    Pydantic model representing a promotional deal, typically for services or devices.

    This model structures complex promotional terms to ensure consistency and easy validation.
    """
    name: str = Field(..., description="The marketing name of the deal or promotion (e.g., 'Get $800 off the new phone').")
    since: date = Field(..., description="The official start date of the promotion (YYYY-MM-DD).")
    till: date = Field(..., description="The official end date of the promotion (YYYY-MM-DD).")
    plan: str = Field(..., description="The required service plan or tier to qualify (e.g., 'Premium Unlimited' or 'Basic').")
    device: str = Field(..., description="The specific device model the deal applies to (e.g., 'Galaxy S24' or 'iPhone 15 Pro').")
    trade_in_required: bool = Field(False, description="Indicates whether a device trade-in is a mandatory requirement for this deal.")
    eligibility: str = Field(..., description="Detailed eligibility requirements (e.g., 'New line activation required', 'Existing customers adding a line').")
    location_geo: List[str] = Field([], description="A list of required or excluded geographical areas/regions/stores (e.g., ['Online Only', 'California', 'Excludes Puerto Rico']).")
    discounts: Dict[str, str] = Field(..., description="A dictionary detailing the financial components of the deal (e.g., {'Credit Type': 'Monthly Bill Credit', 'Value': '$800 over 36 months'}).")
    others: Dict[str, Any] = Field({}, description="A flexible field for storing any other specific structured data not covered above (e.g., mandatory fees, processing windows).")
    notes: str = Field("", description="Free-form text for internal notes, special conditions, or clarifications.")
    terms: List[str] = Field([], description="A list of key terms and conditions associated with the deal.")

PLAN_JSON_SCHEMA = Plan.model_json_schema()
DEVICE_JSON_SCHEMA = Device.model_json_schema()
DEAL_JSON_SCHEMA = Deal.model_json_schema()


class Scrapper:
    
    def __init__(self, carrierName:str, categories:set, pageConfigs:dict|list[dict], output:str="./output", headless:bool=True):
        self.carrierName = carrierName
        self.categories = categories
        self.pageConfigs = pageConfigs if isinstance(pageConfigs, list) else [pageConfigs]
        self.output = output
        self.headless = headless
        self._initialize()

    def _initialize(self):
        self.basePath = path.join(self.output, date.today().isoformat())
        makedirs(self.basePath, exist_ok=True)
        from openai import OpenAI
        if (geminiApiKey := getenv("GEMINI_API_KEY")):
            # self.embeddingModel = "gemini-embedding-001"
            self.model = "gemini-2.5-flash"
            self.client = OpenAI(api_key=geminiApiKey,
                base_url="https://generativelanguage.googleapis.com/v1beta/openai/")
        elif (runpodEndpoint := getenv("CI_RUNPOD_ENDPOINT")) and (runpodApiKey := getenv("CI_RUNPOD_API_KEY")):
            self.model = "Qwen/Qwen3-14B"
            self.client = OpenAI(api_key=runpodApiKey,
                base_url=runpodEndpoint)
        else:
            if not getenv("OPENAI_API_KEY"):
                raise Exception("Either GEMINI_API_KEY or CI_RUNPOD_ENDPOINT/CI_RUNPOD_API_KEY or OPENAI_API_KEY must be set")
            self.model = "gpt-5"
            self.client = OpenAI() 
        logger.info(f"Using {self.model} with {self.client}")
        
    def dismissElements(self, page, dismissElements):
        for elem in dismissElements:
            logger.info(elem)
            if (l := page.locator(elem).first) and l.is_visible():
                logger.info(f"{elem} {l}")
                l.click()
            elif (l := page.get_by_text(elem).first) and l.is_visible():
                logger.info(f"{elem} {l}")
                l.click()
    
    def _savePageHTML(self, page):
        fileName = page.url.replace('https://', '') \
            .replace('http://', '') \
            .replace('/', '_').replace('.', '_')
        fileName = f"{fileName}.html"
        fileName = path.join(self.basePath, fileName)
        with open(fileName, "w", encoding="utf-8") as f:
            f.write(page.content())
        return fileName

    def _saveScreenshot(self, page, count):
        fileName = page.url.replace('https://', '') \
            .replace('http://', '') \
            .replace('/', '_').replace('.', '_')
        fileName = f"{fileName}-{count:02d}.jpeg"
        fileName = path.join(self.basePath, fileName)
        page.screenshot(type="jpeg", path=fileName)
        return fileName,
    
    def _waitTillLoaded(self, page, dismissElements, waitInterval=0.2, maxWaits=24) -> tuple:
        """
        Scrolls down the page until no new content is loaded.
        """
        total_height = page.evaluate("document.body.scrollHeight")
        increment = page.evaluate("window.innerHeight")
        to_height = 0
        count = 0
        screenshots = []
        self.dismissElements(page, dismissElements)
        while to_height < total_height and count < maxWaits:
            # print(f"Scrolling to (0, {to_height}), total {total_height}")
            page.evaluate(f"window.scrollTo(0, {to_height})")
            # Wait for content to load
            wait_for_seconds(waitInterval)
            if getenv("CI_SAVE_SCREENSHOTS", "").lower() == "true":
                screenshots.append(self._saveScreenshot(page, count))
            total_height = page.evaluate("document.body.scrollHeight")
            to_height = to_height + increment
            count = count + 1
        if not getenv("CI_SAVE_PAGEHTML", "true").lower() == "false":
            self._savePageHTML(page)
        return count < maxWaits, count, screenshots

    def _loadURL(self, p: PlaywrightContextManager, pc:dict, latitude: float, longitude: float, headless: bool=True):
            browser = p.chromium.launch(headless=headless, args=['--ignore-certificate-errors', "--start-maximized"]) # type: ignore
            context = browser.new_context(
                no_viewport=True,
                geolocation={"latitude": latitude, "longitude": longitude},
                permissions=["geolocation"],

            )
            page = context.new_page()
            page.goto(pc['baseUrl'])
            loaded, count, screenshots = self._waitTillLoaded(page, pc['dismissElements'])
            if logger.isEnabledFor(DEBUG):
                logger.debug(f"Loaded {loaded}")
                logger.debug(f"Scroll count {count}")
                logger.debug(f"Screenshots saved as {screenshots}")
            if not loaded:
                logger.warning(f"Partial loading of {page.url}")
            return browser, context, page
        
    def initAssistant(self):
        raise NotImplementedError

    def splitContent(self, long_string: str, chunk_size_bytes: int=64000) -> list[str]:
        full_bytes = long_string.encode('utf-8')
        total_length = len(full_bytes)
        chunks = []
        start = 0
        while start < total_length:
            end = min(start + chunk_size_bytes, total_length)
            chunk_bytes = full_bytes[start:end]
            chunks.append(chunk_bytes.decode('utf-8'))
            start = end
        return chunks
    
    def createdSplitUserMessages(self, html_content: str, chunk_size: int=64000) -> list[dict]:
        html_chunks = self.splitContent(html_content, chunk_size)
        
        user_messages = []
        total_chunks = len(html_chunks)
        
        for i, chunk in enumerate(html_chunks):
            chunk_index = i + 1
            user_messages.append({
                "role": "user",
                "content": f"{chunk_index} of {total_chunks}\n\n{chunk}"
            })
        user_messages.append({
            "role": "user",
            "content": f"</$$$>"
        })
        return user_messages

    def invokeAndSave(self, pc, messages):
        assistant = messages[:2]
        terminate = messages[-1:]
        messages = messages[2:-1]
        totalMessages = len(messages)
        count = 0
        processedMessages = 0
        while len(messages):
            _messages = []
            _messages.extend(assistant)
            _messages.extend(messages[:CI_PW_SCRAPE_MSG_COUNT])
            messages = messages[CI_PW_SCRAPE_MSG_COUNT:]
            _messages.extend(terminate)
            processedMessages = processedMessages + len(_messages) - 3
            try:
                logger.info(f"Processing chunk {count + 1} of {len(_messages) - 3} data elements")
                logger.info(f"Progress: {processedMessages}/{totalMessages}")
                response = self.client.chat.completions.create(
                    model=self.model,  # Recommended for superior reasoning and JSON mode
                    messages=_messages,
                    response_format={"type":"json_object"}# Enforces JSON output
                    # max_tokens=4096
                    # max_completion_tokens=4096
                )
                # logger.info(response)
                extracted_data = response.choices[0].message.content
                if not extracted_data:
                    logger.error(f"Extraction didn't complete successfully for pc['baseUrl']")
                    extracted_data = response.model_dump_json()
                fileName = f"{pc['prefix']}-{date.today().isoformat()}"
                fileName = f"{self.carrierName}-{fileName}-{count:03d}.data"
                fileName = path.join(self.output, fileName)
                count = count + 1
                logger.info(f"Writing to {fileName}")
                with open(fileName, "w", encoding="utf-8") as f:
                    try:
                        f.write(json.dumps(json.loads(extracted_data), indent=2))  
                    except Exception as e:
                        logger.error(f"error extracting json {repr(e)}")
                        f.write(extracted_data)
            except Exception as e:
                logger.error(f"An error occurred during API call or JSON parsing: {repr(e)}", e)
                import sys
                sys.exit(2)

    def removeElements(self, page, removeElemnts:list):
        for elem in removeElemnts:
            for loc in page.locator(elem).all():
                if loc.count() > 0:
                    loc.evaluate("node => node.remove()")
                    logger.debug(f"{loc} removed")
        return page

    def addMoreElementsToRemove(self):
        return []
    
    def cleansePage(self, pc, page):
        removeElements = pc.get("removeElements", [])
        removeElements.extend(self.addMoreElementsToRemove())
        return self.removeElements(page, pc["removeElements"])

    def createElementsUserMessages(self, pc:dict, page:Page):
        selectors = pc.get("selectors", [])
        logger.debug(f"{selectors}")
        user_messages = []
        count = 0
        for sel in selectors:
            logger.info(f"{sel} {count}")
            for l in page.locator(sel).all():
                logger.debug(f"{count + 1}: {sel} : {l}")
                user_messages.append({
                    "role": "user",
                    "content": f"chunk {count + 1}\n {l.inner_html()}"
                })
                count = count + 1
        user_messages.append({
            "role": "user",
            "content": f"</$$$>"
        })
        return user_messages

    def extractData(self, pc:dict, page:Page, cleanse:bool = True):
        if cleanse:
            page = self.cleansePage(pc, page)
        messages = self.initAssistant()
        if (approach := pc.get("approach", "extract")).lower() == "extract":
            logger.warning(f"{type(self)} {page.url} : {approach}")
            messages.extend(self.createElementsUserMessages(pc, page))          
        else:
            html_content = page.locator('body').first.inner_html()
            logger.warning(f"{type(self)} {page.url} : {approach}")
            messages.extend(self.createdSplitUserMessages(html_content))          
        self.invokeAndSave(pc, messages)

    def scrape(self, locationKey, locationData):
        logger.info(f"{self} starting scrapping")
        for pc in self.pageConfigs:
            if pc["prefix"] not in self.categories:
                continue
            if cls := getClass(pc):
                scrapper = cls(self.carrierName, set(pc['prefix']), pc, self.output, self.headless)
            else:
                scrapper = self
            if logger.isEnabledFor(INFO):
                logger.info(f"{scrapper} is the scrapper for {pc['prefix']}")
                logger.info(f"collecting from {pc['baseUrl']} for {self.carrierName}:{pc['prefix']}:{locationKey}")
            with sync_playwright() as spw:
                lat = locationData["latitude"]
                lon = locationData["longitude"]
                browser, context, page = scrapper._loadURL(spw, pc, lat, lon, self.headless) # type: ignore
                scrapper.extractData(pc, page)
                context.close()
                browser.close()

def getClass(config) -> type[Scrapper]:
    scrapperName = config.get("scrapper", "cicore.v1.pwscrapper.Scrapper")
    parts = scrapperName.rsplit(".", 1)
    import importlib
    scrapperClass = getattr(importlib.import_module(parts[0]), parts[1])
    return scrapperClass

