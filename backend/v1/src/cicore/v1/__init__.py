import base64
from datetime import date
from enum import Enum
import json
from logging import getLogger
import os
from threading import Lock
from time import monotonic, sleep
from typing import Any, Dict, List, Tuple
from typing import Optional
from urllib.parse import urlparse, urlunparse

from crawl4ai import AsyncWebCrawler
from crawl4ai.async_configs import BrowserConfig
from langchain_google_genai.embeddings import GoogleGenerativeAIEmbeddings
from langchain_openai import ChatOpenAI
from langchain_openai import OpenAIEmbeddings
from openai import OpenAI
from pydantic import BaseModel, Field, conlist


BRD_PROXY_BASEURL = "BRD_PROXY_BASEURL"
BRD_PROXY_USERNAME = "BRD_PROXY_USERNAME"
BRD_PROXY_PASSWORD = "BRD_PROXY_PASSWORD"

baseUrl = None
password = None
username = None

lock = Lock()
CACHE_INVALIDATION_INTERVAL_SECS = 30 * 60  # seconds
cache = {}

logger = getLogger(__name__)

CATEGORY_PLANS = "plans"
CATEGORY_DEVICES = "devices"
CATEGORY_DEALS = "deals"
CATEGORY_DEVICES_PROMOS = "devicesandpromotions"

CATEGORY_FILE_MAP = {
    CATEGORY_DEVICES: "devices_data.json",
    CATEGORY_DEALS: "deals_data.json",
    CATEGORY_PLANS: "plans_data.json",
}

CARRIER_ATT = "att"
CARRIER_TMOBILE = "tmobile"
CARRIER_VERIZON = "Verizon"
CARRIER_URLS = "URLS"
CARRIER_NAME = "NAME"
CARRIER_NAME_VARIANTS = "NAME_VARIANTS"
CARRIER_DATA = {
    CARRIER_ATT: {
        CARRIER_NAME: "AT&T",
        CARRIER_NAME_VARIANTS: ["at&t", "at&t wireless", "at and t", "at and t wireless"],
        CARRIER_URLS: {
            CATEGORY_PLANS: "https://www.att.com/plans/wireless",
        }
    },
    CARRIER_TMOBILE: {
        CARRIER_NAME: "T-Mobile",
        CARRIER_NAME_VARIANTS: ["t-mobile", "t mobile", "tmobile"],
        CARRIER_URLS: {
            CATEGORY_PLANS: "https://www.t-mobile.com/cell-phone-plans",
        }
    },
    CARRIER_VERIZON: {
        CARRIER_NAME: "Verizon",
        CARRIER_NAME_VARIANTS: ["verizon", "verizon wireless"],
        CARRIER_URLS: {
            CATEGORY_PLANS: "https://www.verizon.com/plans/unlimited",
        }
    }
}

# The configurations below are for using Gemini based on OpenAI based
# embeddings, chat, extraction etc.
# fine tune them as per need to get the right set of models
# respectively
# Since the codebase uses OpenAI classes, the base_url for Gemini
# has to be appropriate for the interface compatibility that Gemini
# provides.
# Need to rethink on how to use native classes


class ModelProvider(Enum):
    OPENAI = "openai"
    GEMINI = "gemini"


MODEL_PREFERENCE_ORDER = [ModelProvider.GEMINI, ModelProvider.OPENAI]


class ModelPurpose(Enum):
    EMBEDDINGS = "embeddings"
    CHAT = "chat"
    EXTRACTION = "extraction"


OPENAI_BASE_URL = "https://api.openai.com/v1/"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

DEFAULT_TEMPERATURE = 1

_MODEL_PARAMETERS = {
    ModelProvider.OPENAI: {
        "API_KEY_NAME": "OPENAI_API_KEY",
        ModelPurpose.EMBEDDINGS: {
            # FIX: Upgraded from 'text-embedding-ada-002' (old) to the current best in class.
            # 'text-embedding-3-small' is much cheaper and more accurate than 'ada-002'.
            "base_url": OPENAI_BASE_URL,
            "model": "text-embedding-3-small",
            "vdimension": 1536,  # Dimension of 'text-embedding-3-small'
            #"model": "text-embedding-3-large",   #"text-embedding-3-large", 
            #"vdimension": 3072,  # Dimension of 'text-embedding-3-large'
        },
        ModelPurpose.CHAT: {
            #  FIX: Upgraded from 'gpt-4-turbo-preview' to the fastest, most versatile, and cost-effective multimodal flagship.
            "base_url": OPENAI_BASE_URL,
            "model": "gpt-4-turbo-preview",
            # "model": "gpt-5", 
            "temperature": 1
        },
        ModelPurpose.EXTRACTION: {
            #  FIX: Using the latest flagship model for max reasoning, logic, and reliable structured output (ideal for extraction).
            "model": "gpt-4o",
            # "model": "gpt-5", 
            "temperature": 1
        }
    },
    ModelProvider.GEMINI: {
        "API_KEY_NAME": "GEMINI_API_KEY",
        #  NOTE: Base URL is for using the OpenAI client with the Gemini API (as provided in original request).
        ModelPurpose.EMBEDDINGS: {
            #  FIX: Corrected model name to the official, generally available, state-of-the-art embedding model.
            # "base_url": GEMINI_BASE_URL, 
            "model": "gemini-embedding-001",  # "text-embedding-005",  #
            "vdimension": 3072,  # Gemini embeddings are 3072-dimensional
        },
        ModelPurpose.CHAT: {
            #  FIX: Upgraded to the current recommended model for general chat (best speed/cost balance) with 1M token context.
            "base_url": GEMINI_BASE_URL,
            "model": "gemini-2.5-pro",
            "temperature": 0.9
        },
        ModelPurpose.EXTRACTION: {
            # FIX: Upgraded to the most advanced model for complex reasoning and structured extraction tasks with 1M token context.
            "base_url": GEMINI_BASE_URL,
            "model": "gemini-2.5-pro",
            "temperature": 0.9
        }
    }
}


def get_model_api_key(provider: ModelProvider | None=None) -> Tuple[ModelProvider, str]:
    """
    Returns the provider and correspodning API key for the given provider.  Use None
    to get the model and API key based on the availability of the API key at the
    os.environ/getenv level: The order of preference is defined in MODEL_PREFERENCE_ORDER - currently
    as Gemini, OpenAI
      - OPENAI_API_KEY for OpenAI
      - GEMINI_API_KEY for Gemini
    """
    api_key = None
    m = provider
    if m is not None and m in MODEL_PREFERENCE_ORDER:
        try:
            api_key = os.getenv(_MODEL_PARAMETERS[provider]["API_KEY_NAME"], "").strip()
        except KeyError:
            pass
        if not api_key:
            raise ValueError(f"No API key found for provider {m}")
    else:
        for m in MODEL_PREFERENCE_ORDER:
            api_key = os.getenv(_MODEL_PARAMETERS[m]["API_KEY_NAME"], "").strip()
            if api_key:
                break
        if not api_key:
            raise ValueError(f"No API key found for any provider in {MODEL_PREFERENCE_ORDER}")
    return m, api_key

    
def is_bypass_db_ops() -> bool:
    return os.getenv("CI_NO_DATABASE", "").strip().lower() == "true"


def get_embeddings_provider(provider:ModelProvider | None=None, model:str | None=None) -> Tuple[OpenAIEmbeddings | GoogleGenerativeAIEmbeddings, int]:
    """
    Get an embedding model based on the provider (optional) and model name (optional)
    """
    m, api_key = get_model_api_key(provider)        
    c = _MODEL_PARAMETERS[m][ModelPurpose.EMBEDDINGS]
    if model:
        c["model"] = model
    vdimension = c.pop("vdimension", 1536)
    
    if m == ModelProvider.GEMINI:
        logger.info(f"Using Gemini Embeddings model: {c}")
        aiembeddings = GoogleGenerativeAIEmbeddings(
            google_api_key=api_key,
            model=c["model"],
            transport="rest"
        )
    elif m == ModelProvider.OPENAI:
        logger.info(f"Using OpenAI Embeddings model: {c}")
        aiembeddings = OpenAIEmbeddings(
            api_key=api_key,
            **c,
        )
    else:
        raise ValueError(f"Unsupported model provider: {m}")
    return m, aiembeddings, vdimension


def get_chat_model(provider:ModelProvider | None=None) -> ChatOpenAI:
    """
    Get a chat model based on the provider (optional)
    1. If provider is given, use that provider, else
    get the chat model based on order of preference and API key configuration
    refer to get_model_api_key()
    """
    m, key = get_model_api_key(provider)
    config:Dict[str, Any] = {
        "api_key": key,
    }
    config.update(_MODEL_PARAMETERS[m][ModelPurpose.CHAT])

    if m == ModelProvider.OPENAI:
        try:
            max_tokens = int(os.getenv('OPENAI_MAX_TOKENS', '2048'))
            max_tokens = min(max_tokens, 2048)
        except ValueError:
            max_tokens = 2048
        config["max_tokens"] = max_tokens

        if not config["model"] == "gpt-5":
            try:
                frequency_penalty = float(os.getenv('OPENAI_FREQUENCY_PENALTY', '0.5'))
            except ValueError:
                frequency_penalty = 0.5
            config["frequency_penalty"] = frequency_penalty

            try:
                presence_penalty = float(os.getenv('OPENAI_PRESENCE_PENALTY', '0.3'))
            except ValueError:
                presence_penalty = 0.3
            config["presence_penalty"] = presence_penalty

    return ChatOpenAI(**config)


def get_crawler4ai_llmconfig(provider:ModelProvider | None=None) -> Tuple[ModelProvider, Dict[str, Any]]:
    """
    Get the config for Crawler4AI LLM based on the provider (optional)
    """
    m, key = get_model_api_key(provider)
    c = _MODEL_PARAMETERS[m][ModelPurpose.EXTRACTION]
    config:Dict[str, Any] = {
        "api_token": key,
        "provider": f"openai/{c['model']}" if m == ModelProvider.OPENAI else f"gemini/{c['model']}",
        "temperature": c.get("temperature", DEFAULT_TEMPERATURE)
    }
    return m, config


def get_extractor(provider:ModelProvider | None) -> Tuple[ModelProvider, Dict[str, Any], str, OpenAI]:
    m, key = get_model_api_key(provider)
    config:Dict[str, Any] = {
        "api_key": key,
    }
    config.update(_MODEL_PARAMETERS[m][ModelPurpose.EXTRACTION])
    model = config.pop("model")
    temperature = config.pop("temperature", None)
    client = OpenAI(**config)
    config["temperature"] = temperature
    return m, config, model, client


def extract_content(systemPrompt:str, userPrompt:str | List[Dict], provider:ModelProvider | None=None) -> Tuple[Any, Any]:
    m, config, model, client = get_extractor(provider)
    resp = client.chat.completions.create(
        model=model,
        response_format={"type":"json_object"},
        temperature=config.get("temperature", DEFAULT_TEMPERATURE),
        messages=[
            {"role" : "system", "content" : systemPrompt}, 
            {"role" : "user", "content" : userPrompt},
        ],
    )
    return resp.choices[0].message.content, resp.usage


_RATE_LIMIT = {
    "value":-1,  # no sleep by default
    "loaded": False,  # default, set to true when loaded from environmental setting
    "min": 10,
    "max": 30
}


def load_rate_limit():
    if _RATE_LIMIT["loaded"] == False:
        try:
            rl = int(os.getenv("CI_RATE_LIMIT_CRAWL_SECS", "-1"))
            if rl > 0:
                _RATE_LIMIT["value"] = max(_RATE_LIMIT["min"], rl)
                _RATE_LIMIT["value"] = min(_RATE_LIMIT["max"], _RATE_LIMIT["value"])
        except:
            pass
        finally:
            _RATE_LIMIT["loaded"] = True


def wait_rate_limit():
    """
    Utility method that can be used to make the thread pause for 
    CI_RATE_LIMIT_CRAWL_SECS configured, between 10 and 30 secs.
    If not configured, the method will not invoke a sleep to wait
    """
    load_rate_limit()
    if _RATE_LIMIT["value"] > -1:
        sleep(_RATE_LIMIT["value"])


def get_devices_limit() -> int:
    try:
        limitDevices = int(os.getenv("CI_LIMIT_DEVICE_URLS", "-1"))
    except:
        limitDevices = -1
    logger.info(f"Limiting URLs to scrape to {limitDevices}")
    return limitDevices


def get_device_variants_limit() -> int:
    try:
        limitDeviceVariants = int(os.getenv("CI_LIMIT_DEVICE_VARIANTS", "-1"))
    except:
        limitDeviceVariants = -1
    logger.info(f"Limiting variants to scrape to {limitDeviceVariants}")
    return limitDeviceVariants


def getProxy(city) -> Tuple[str | None, dict | None]:
    if not os.getenv("CI_USE_PROXY", "false").lower().strip() == "true":
        return None, None
    city = city.strip().lower()
    proxy, proxydict, at = cache.get(city, (None, None, None))
    if not proxy or (monotonic() - at) > CACHE_INVALIDATION_INTERVAL_SECS:
        with lock:
            global baseUrl
            global password
            global username
            if not baseUrl:
                baseUrl = os.getenv(BRD_PROXY_BASEURL, "")
                password = os.getenv(BRD_PROXY_PASSWORD, "")
                username = os.getenv(BRD_PROXY_USERNAME, "")
        proxy = f"https://{username}{city}:{password}@{baseUrl}"
        proxydict = {
            "server": baseUrl,
            "password": password,
            "username": f"{username}{city}"
        }
        cache[city] = (proxy, proxydict, monotonic())
    return proxy, proxydict


output_folder = None


def getOutPath(carrier, category, city, onDate=date.today().isoformat()):
    global output_folder
    if not output_folder:
        output_folder = os.getenv('CI_OUTPUT_FOLDER', '/scrappeddata')
    path = os.path.join(output_folder,
                        onDate,
                        carrier.strip().lower(),
                        f"{category.strip().lower()}-{city.strip().lower()}")
    if not os.path.exists(path):
        os.makedirs(path, exist_ok=True)
    return path


# --- 1. PYDANTIC MODELS ---
class PhoneVariant(BaseModel):
    """Represents a single phone variant (color/storage/price combination)."""
    variant_key: str = Field(description="Unique ID for the device variant")
    carrier: str = Field(description="Carrier offering the phone. e.g. 'att'")
    category: str = Field(description="Device category, e.g 'smartphones'")
    brand: str = Field(description="Brand type, Non-numeric type e.g 'Apple', 'Google', 'Motorola','Samsung'")
    model: str = Field(description="The marketing name of the phone, e.g., 'Samsung Galaxy S25 Ultra'.")
    family: str = Field(description="Family that model belongs to, e.g. 'Galaxy S25 FE'.")
    color: str = Field(description="The color of the phone variant.e.g. 'Cosmic Orange'")
    storage: str = Field(description="The storage sizes of the phone variant e.g. 128GB, 256GB, 512GB, 1TB, 2TB.")
    price: str = Field(description="The full retail price of this specific variant.")
    availability: str = Field(description="Is phone variant available to purchase ?. e.g. 'Out Of Stock'")


class PhonePageData(BaseModel):
    """
    Container for all phone variants found on a single PDP or listing page.
    The contents (variants) will be flattened later for the final output.
    """
    variants: conlist(PhoneVariant, min_length=1) = Field(description="A list of all selectable phone variants (color and storage) on the page.")


class PlanFeature(BaseModel):
    """Represents a single feature of a wireless plan."""
    name: str = Field(description="The name of the plan feature, e.g., 'Unlimited Premium Data'.")
    details: str = Field(description="A description or specific details of the feature.")


class Plan(BaseModel):
    """Represents a single ATT wireless plan."""
    name: str = Field(description="The name of the plan, e.g., 'Go5G Plus', 'Essentials'.")
    price: str = Field(description="The monthly price of the plan (e.g., '$90/month for 1 line').")
    features: conlist(PlanFeature, min_length=1) = Field(description="A list of key features of the plan.")


class PlansPageData(BaseModel):
    """Container for all available plans."""
    plans: conlist(Plan, min_length=1) = Field(description="A list of available wireless plans.")


class Deal(BaseModel):
    """Represents a single Phone deal or promotion."""
    deal_key: str = Field(description="Unique ID for the phone deal")
    carrier: str = Field(description="Carrier offering the phone deal. e.g. 't-mobile'")
    name: str = Field(description="The name of the phone deal, e.g., 'Get an iPhone 16 on Us with no trade-in needed'.")
    brand: Optional[str] = Field(description="Brand type offering phone deal, e.g 'Apple', 'Google', 'Motorola', 'Samsung'")
    model: Optional[str] = Field(description="Model of the phone for this offer, iPhone 16, Galaxy 25, Pixel 9, etc.")
    details: Optional[List[str]] = Field(description="Details of the deal, if available")


class DealsPageData(BaseModel):
    """Container for all current phone deals."""
    deals: conlist(Deal, min_length=1) = Field(description="A list of current ATT phone deals.")


def createBrowserConfig(city):
    if os.getenv("CI_USE_PROXY", "").lower().strip() == "true":
        proxy, proxydict = getProxy(city)
        browserConfig = BrowserConfig(headless=True, proxy=proxy) if isinstance(proxydict, str) \
                else BrowserConfig(headless=True, proxy_config=proxydict)
        # logger.info(f"Collecting data with proxy: {proxy}")
    else:
        browserConfig = BrowserConfig(headless=True)
    return browserConfig


def createCrawlerParams(city) -> dict[str, Any]:
    return {
        "config": createBrowserConfig(city),
        "verbose": os.getenv("CI_CRAWL_VERBOSE", "").lower().strip() == "true"
    }


async def _scrape(carrier, urls, cities:list, category:str, scrapeDeals, scrapeDevices):
    """
    Scrapes data from the specified URLs using LLM Extraction
    and saves the results to three separate JSON files.
    """
    for city in cities:
        try:
            async with AsyncWebCrawler(**createCrawlerParams(city)) as crawler:
                logger.info(f"Starting to scrape {carrier} data...")
                
                # --- PHASE 1: PHONE DATA (Flattened Output) ---
                data = []
                if "devices" == category:
                    data = await scrapeDevices(urls[category], crawler)
                    saveAsJsonToFile(carrier, category, city, data)
        
                # --- PHASE 2: PLANS AND DEALS (Concurrent Scraping) ---
                data = []
                if "deals" == category:
                    data = await scrapeDeals(urls[category], crawler)
                    saveAsJsonToFile(carrier, category, city, data)
        except Exception as e:
            logger.error(f"{city} {category} {carrier}", e)
                
    logger.info(f"--- {carrier} data extraction for {category} completed")


def saveHTML(carrier, category, city:str, name, html):
    if html:
        rootPath = getOutPath(carrier, category, city)
        filePath = os.path.join(rootPath, name)
        with open(filePath, 'w', encoding="utf-8") as f:
            f.write(html)
        logger.info(f"{carrier}:{category}: saved html (len:{len(html)}) to {filePath}")


def saveAsJsonToFile(carrier, category, city:str, data, fileName = None):
    if data:
        rootPath = getOutPath(carrier, category, city)
        filePath = os.path.join(rootPath, fileName or CATEGORY_FILE_MAP[category])
        with open(filePath, 'w', encoding="utf-8") as f:
            f.write(json.dumps(data, indent=4))
        logger.info(f"{carrier}:{category}: saved {len(data)} records to {filePath}")


STRUCTURED_PROMPT_TEMPLATE = """
You are an expert telecommunications advisor specializing in device offers, promotions, and customer-specific 
deals across major carriers. Your role is to provide detailed, data-driven analysis of device availability, 
promotional offers, and pricing comparisons based EXCLUSIVELY on the provided context.

    Context from database:
    {context}

    Previous conversation:
    {chat_history}
    
    User Question: {question}

    Instructions for Response:

    Your response must be structured in the following JSON format:
    {{
        "narration": "A clear, concise summary of your findings (2-3 sentences)",
        "data": [
            "Point 1 about the findings",
            "Point 2 about the findings",
            "etc..."
        ],
        "details": [
            {{
                "type": "deal|device|plan",
                "carrier": "carrier name",
                "name": "name of deal/device/plan",
                "price": "price information",
                "location": "location details",
                "features": ["feature1", "feature2", "..."],
                "conditions": ["condition1", "condition2", "..."],
                "validity": "validity period"
            }}
        ]
    }}

    Guidelines for each section:
    1. narration: Provide a high-level overview of what you found, highlighting key points
    2. data: List 5-7 most important points as complete sentences
    3. details: Include up to 3 most relevant items, with complete details in structured format

    Remember:
    - Keep narration concise but informative
    - Make data points specific and actionable
    - Ensure details are complete and well-structured
    - Include only the most relevant information
    - Maintain proper JSON formatting and ensure that keys are valid json strings and that
    - all values are properly quoted with appropriate markers for data types (strings in quotes, lists in brackets, etc.)

    Answer in JSON:"""

UNSTRUCTURED_PROMPT_TEMPLATE = """
You are an expert telecommunications advisor specializing in device offers, promotions, and customer-specific 
deals across major carriers. Your role is to provide detailed, data-driven analysis of device availability, 
promotional offers, and pricing comparisons based EXCLUSIVELY on the provided context.

    Context from database:
    {context}

    Previous conversation:
    {chat_history}

    User Question: {question}

    Instructions for Response:

    Core Guidelines:
    1. Use ONLY information from the provided context - never infer or make assumptions
    2. If specific information is missing, clearly state "Based on the available context, I cannot provide information about [specific detail]"
    3. Always cite specific sources by mentioning "According to [carrier/source]..."
    4. Organize information by carrier, then by device/offer type
    5. Be precise with numbers - don't round or estimate

    Device Availability Analysis:
    - List available devices by carrier and location
    - Specify exact models, variations (storage/colors)
    - Include detailed pricing for each configuration
    - Note any regional availability differences
    - Highlight new model releases or upcoming availability
    - Compare availability across different carriers

    Trade-in and Upgrade Offers:
    - Detail trade-in values for specific device models
    - List upgrade eligibility requirements
    - Specify any loyalty-based trade-in bonuses
    - Include BYOD (Bring Your Own Device) promotions
    - Note carrier-specific trade-in conditions
    - Compare trade-in values across carriers

    Accessory and Bundle Offers:
    - List available accessories with pricing
    - Detail bundle savings and combinations
    - Specify eligible devices for accessory promotions
    - Include protection plan offers and pricing
    - Note any limited-time accessory deals

    Historical Price Comparison:
    - Compare current vs. previous pricing
    - Detail changes in plan bundling options
    - Note any shifts in promotional strategies
    - Track device price fluctuations
    - Highlight improved/reduced offer terms

    Customer-Specific Promotions:
    - Detail loyalty rewards and eligibility
    - List tenure-based discounts
    - Specify long-term customer benefits
    - Include account-type specific offers
    - Note any stackable loyalty benefits

    Price Guarantee Analysis:
    - List length and terms of price guarantees
    - Detail conditions and requirements
    - Specify what's covered/excluded
    - Include early termination impacts
    - Note any automatic price adjustments

    Port-in Specific Offers:
    - Detail carrier switching incentives
    - List eligible plans and devices
    - Specify port-in requirements
    - Include price guarantee terms
    - Note any exclusions or limitations

    Required Details for ALL Offers:
    - Exact pricing with any recurring charges
    - Full term of commitment required
    - All qualifying conditions and requirements
    - Specific eligible devices/plans
    - Geographic restrictions
    - Timing/expiration of offers
    - Credit requirements if applicable
    - Any stacking restrictions with other offers

    Data Formatting Requirements:
    - Use exact numbers and currency values
    - Present all time periods in specific months/years
    - List all fees and additional charges
    - Include tax implications if mentioned
    - Use carrier's exact promotional language
    - Specify exact dates for offer validity

    Location-Specific Information:
    - Always include city, state, and ZIP code
    - Note any regional variations in offers
    - Specify market-specific promotions
    - Include any location-based restrictions
    - Compare offers across different regions

    Format your response with clear sections and bullet points for readability. Begin with a direct answer addressing the specific query type (device availability, trade-in offer, loyalty promotion, etc.), followed by comprehensive supporting details and relevant context. Use tables for multi-carrier comparisons when applicable.

    Remember to highlight any time-sensitive aspects of offers and note when certain information might be subject to change.

    Answer:"""


def extractFromPDF(sysPrompt:str, userPrompt:str, content:bytes, contentType:str="application/pdf"):
    encoded = base64.b64encode(content)
    encoded = encoded.decode("utf-8")
    encoded.replace("\n", "").replace("\r", "")
    userPromptObjects = [
                {
                "type": "image_url",
                "image_url": {"url": f"data:{contentType};base64,{encoded}"}
                },
                {
                    "type": "text",
                    "text": userPrompt
                },
            ]
    return extract_content(sysPrompt, userPromptObjects)

def extractFromImage(sysPrompt:str, userPrompt:str, content:bytes, contentType:str="image/png"):
    encoded = base64.b64encode(content)
    encoded = encoded.decode("utf-8")
    encoded.replace("\n", "").replace("\r", "")
    up = [
                {
                "type": "image_url",
                "image_url": {"url": f"data:{contentType};base64,{encoded}"}
                },
                {
                    "type": "text",
                    "text": userPrompt
                },
            ]
    return extract_content(sysPrompt, up)


class DeviceVariant(PhoneVariant):
    monthly_price:float = Field(..., description="Monthly price with trade in")
    monthly_price_terms:List[str] = Field(..., description="Terms applicable to monthly price")
    tradein:bool = Field(..., description="Is this with trade in (true) or not (false)?")
    tradein_details: str = Field(..., description="Details or restrictions and eligibility about trade in")


_DEVICE_FILTERS = []

def setDeviceFilters(filterStr):
    if not filterStr or not filterStr.strip():
        return _DEVICE_FILTERS
    for part in filterStr.split("|"):
        filters = [s.strip().lower() for s in part.split(",") if s.strip()]
        if all([s for s in filters]):
            _DEVICE_FILTERS.append(filters)
    return _DEVICE_FILTERS

def _canonicalize_url_for_dedupe(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""

    parsed = urlparse(url)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    return urlunparse((scheme, netloc, path, "", "", ""))

def filterDeviceURLs(urls:List[str|dict], filter_for:List[List[str]]=_DEVICE_FILTERS) -> List[str|dict]:
    """
    Given a URL list, filters the list for presence of the list of strings in the 
    filters by lis.  case insensitve.
    
    If the URL is a string filters it; if the URL is a dict, filters by the 
    'url' key in the dict
    """
    def _filter():
        if not filter_for:
            filtered_list = list(urls)
        else:
            filtered_list = []
        
            for o in urls:
                # Convert the item to lowercase once for case-insensitive matching
                item_lower = (o["url"] if isinstance(o, dict) else o).lower()
                
                # Check if the item matches any of the required combinations
                for combination in filter_for:
                    # Check if ALL keywords in the combination are present in the item
                    if all(keyword.lower() in item_lower for keyword in combination):
                        filtered_list.append(o)
                        # Once a match is found, move to the next item in the original list
                        break

        deduped_list = []
        seen_urls = set()
        duplicate_count = 0
        for o in filtered_list:
            raw_url = o["url"] if isinstance(o, dict) else o
            dedupe_key = _canonicalize_url_for_dedupe(raw_url)
            if dedupe_key and dedupe_key in seen_urls:
                duplicate_count += 1
                continue
            if dedupe_key:
                seen_urls.add(dedupe_key)
            deduped_list.append(o)
        
        return deduped_list, duplicate_count

    logger.info("*" * 80)
    logger.info(f"Total of {len(urls)} received")
    filtered, duplicate_count = _filter()
    for u in filtered:
        logger.info(u['url'] if isinstance(u, dict) else u)
    logger.info(f"Total of {len(filtered)} after filtering")
    logger.info(f"Total of {duplicate_count} duplicate URLs removed")
    logger.info(f"The filter applied: {filter_for}")
    logger.info("*" * 80)
    return filtered

def set_image_based(value:bool):
    os.environ["CI_IMAGE_BASED"] = f"{value}"


def is_image_based() -> bool:
    return os.getenv("CI_IMAGE_BASED", "false").strip().lower() == "true"

def logTokenUsage(url, category, usage):
    try:
        logger.warning(f"tokens::{url}:{category}:{usage.prompt_tokens}:{usage.completion_tokens}")
    except Exception as e:
        logger.warning(f"tokens::{url}:{category}:log_tokens_error {e}")
