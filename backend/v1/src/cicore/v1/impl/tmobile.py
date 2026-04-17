from base64 import b64decode
from datetime import date, datetime
import hashlib
import json
from logging import getLogger
from typing import Iterable, List, Dict

from crawl4ai.async_configs import BrowserConfig, CrawlerRunConfig, \
    GeolocationConfig
from crawl4ai.async_webcrawler import AsyncWebCrawler

from cicore.v1.commons import Carrier, CrawlerFor, Location, \
    DataConfig, Category, Plan, Deal, Device
from cicore.v1.crawlerapi import AbstractCrawler

logger = getLogger(__name__)

PLAN_SYSTEM_INSTRUCTION = f"""
You are an expert in telecom plans and english language.  Given a list of JSON objects,
you can analyze the data and produce a list of JSON objects adhering to {{}} schema.

If there are N inputs objects, there shall be N output objects.  Parse the details into a 
coherent set of details in the output.  The prices - both recurring and non-recurring should 
be extracted with utmost care to be accurate as per the data in the given input.

Carrier is {Carrier.TMOBILE.value}
"""

PLAN_USER_INSTRUCTION = f"""
extracted on {{}}
city {{}}
plan data {{}}

Analyse and extract data as instructed
"""

LINES_SCHEMA = {
    "name": "lines",
    "baseSelector": "input[name='number-of-lines'][id^='tiles-lines-']",
    "fields": [
        {
            "name": "id",
            "type": "attribute",
            "attribute": "id"
        },
        {
            "name": "checked",
            "type": "attributed",
            "attribute": "checked"
        }
    ]
}

EXTRACT_PLANS_JS_CODE = r"""
function extractPlans() {
    return Array.from(document.querySelectorAll('li.upf-planCard__card')).map(el => {
        return {
            'title': el.dataset.upfPlansTitle,
            'category': el.dataset.upfPlansCategory,
            'description': el.dataset.upfPlansShortDescription,
            'minLines': el.dataset.upfPlansLineCountMin,
            'details': el.querySelector('div.upf-planCard__plan-details')?.textContent?.replace(/\s+/g, ' ').trim()
        }
    });
}
return extractPlans();
"""

EXTRACT_DEVICE_LINKS_JS_CODE = r"""
function extractLinks() {
    return Array.from(document.querySelectorAll('div.upf-productCard__content')).map(el => {
        return {
            'url': el.querySelector('a.upf-productCard__content-link')?.href,
            'name': el.querySelector('div.upf-productCard__title')?.textContent?.replace(/\s+/g, ' ').trim(),
        }
    });
}
return extractLinks();
"""

SYSTEM_DEVICE_IMAGE_INSTRUCTION = r"""
You are an expert in {} device offerings.  As such you can look at a image of their web page 
that details the characteristics of a device - color, storage, monthly & one time full retail price,
and other such characteristics such as tradeIn eligibility, tradeIn details and terms and conditions.

Given an image, your job is to extrat a JSON list of objects adhering to the schema here:
{}

Based on the image characteristics, infer if a given combination is available or offered or not and then 
accordingly extract the data.  For example if there are 2 color and 3 storage combinations, that means
there are utmost 6 combinations of color and storage. But practically, it can be 4 or 5 as visually some
of those combinations may be marked ineligible or unavailable

The colors may not have label attached but only the name of the colors.

Name of the carrier should be {}
Location details from {}
"""

USER_DEVICE_IMAGE_INSTRUCTION = """
The image of a screen is given here.  Do your utmost to give high quality output that is in high fidelity
to the contents of the image for the colors given /{}/ or from the image itself
"""


@CrawlerFor(carrier=Carrier.TMOBILE)
class Crawler(AbstractCrawler):

    def forDeal(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs):
        logger.info(dataConfig)
    
    async def _extractDeviceLinks(self, extractedOn:date, location:Location, devicefilters:set=set()) -> List[Dict[str, str]]:
        try:
            async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy_config=self.getProxy(location))) as crawler:
                session_id = hashlib.md5((f"{id(crawler)}-{datetime.now()}".encode("utf-8"))).hexdigest()
                result = await crawler.arun(url=self.config.deviceBaseUrl,
                    config=CrawlerRunConfig(
                        session_id=session_id,
                        wait_until="domcontentloaded",
                        remove_overlay_elements=True,
                        geolocation=GeolocationConfig(latitude=location.lat, longitude=location.long),
                        scan_full_page=True,
                        wait_for="div.upf-productCard__content",
                        js_code=EXTRACT_DEVICE_LINKS_JS_CODE,
                    ),
                )
                if result.success and (js_result := result.js_execution_result) and js_result.get('success', None) == True:
                    logger.info(f"{self.config.deviceBaseUrl} loaded, success?={result.success}, js_execution_success? = {js_result['success']}")
                    self.saveHTML(self.config.deviceBaseUrl, Category.DEVICE, location, "devices.html", result.html, extractedOn)
                    return self.filterDevices(js_result['results'][0], devicefilters)
                else:
                    logger.warning(f"{self.config.deviceBaseUrl}, {location} error={result.error_message}")
                    return []
        except Exception as e:
            logger.warning(f"{self.config.deviceBaseUrl}, {location} error={e}", exc_info=True)
            raise

    async def _extractForDevice(self, extractedOn:date, location:Location, name:str, url:str, dataConfig:DataConfig) -> List[Deal | Device]:
        data = []
        async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy_config=self.getProxy(location))) as crawler:
            session_id = hashlib.md5((f"{id(crawler)}-{datetime.now()}".encode("utf-8"))).hexdigest()
            result = await crawler.arun(url=url,
                config=CrawlerRunConfig(
                    session_id=session_id,
                    wait_until="domcontentloaded",
                    remove_overlay_elements=True,
                    geolocation=GeolocationConfig(latitude=location.lat, longitude=location.long),
                    wait_for="button#pay-monthly-tab",
                    screenshot=True
                ),
            )
            if result and result.success and result.screenshot:
                filename = f"{url.split('/')[-1]}.png"
                payload = b64decode(result.screenshot)
                self.saveImage(url, dataConfig.category, location, filename, payload, extractedOn)
                data = self.extractFromImage(url, Category.DEVICE,
                    payload,
                    SYSTEM_DEVICE_IMAGE_INSTRUCTION.format(self.carrier.value, dataConfig.json_schema, self.carrier.value, location),
                    USER_DEVICE_IMAGE_INSTRUCTION.format(""))
                data = json.loads(data)
            else:
                logger.warning(f"{url} resulted in {result.error_message}")
        return data
        
    async def forDevice(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs):
        devicesAndDeals = {}
        logger.info(self.config.deviceBaseUrl)
        for location in locations:
            dlinks = await self._extractDeviceLinks(extractedOn, location, kwargs.get("devicefilters"))
            logger.info(dlinks)
            for dlink in dlinks:
                name, url = dlink["name"], dlink["url"]
                data = await self._extractForDevice(extractedOn, location, name, url, dataConfig)
                devicesAndDeals[location] = [Device(**d) for d in data]
            if not self.isProxyInUse():
                break
            
        return devicesAndDeals

    async def forPlan(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs):
        plans = {}
        logger.info(self.config.planBaseUrl)
        for location in locations:
            try:
                async with AsyncWebCrawler(config=BrowserConfig(headless=True, proxy_config=self.getProxy(location))) as crawler:
                    session_id = hashlib.md5((f"{id(crawler)}-{datetime.now()}".encode("utf-8"))).hexdigest()
                    result = await crawler.arun(url=self.config.planBaseUrl,
                        config=CrawlerRunConfig(
                            session_id=session_id,
                            wait_until="domcontentloaded",
                            remove_overlay_elements=True,
                            geolocation=GeolocationConfig(latitude=location.lat, longitude=location.long),
                            scan_full_page=True,
                            wait_for="ul.upf-planCard__container",
                            js_code=EXTRACT_PLANS_JS_CODE,
                        ),
                    )
                    if result.success and (js_result := result.js_execution_result) and js_result.get('success', None) == True:
                        logger.info(f"{self.config.planBaseUrl} loaded, success?={result.success}, js_execution_success? = {js_result['success']}")
                        self.saveHTML(self.config.planBaseUrl, Category.PLAN, location, "plans.html", result.html, extractedOn)
    
                        data = js_result["results"][0]
                        logger.info(f"{self.config.planBaseUrl} yielded {len(data)} elements")
                        # for o in data:
                        #     o["details"] = re.sub(r'\s+', ' ', o["details"].replace("\n", " "))
    
                        data = self.extractFromContent(self.config.planBaseUrl, Category.PLAN,
                            PLAN_SYSTEM_INSTRUCTION.format(dataConfig.json_schema),
                            PLAN_USER_INSTRUCTION.format(extractedOn, location, data))
                        logger.info(f"{self.config.planBaseUrl} for {location} LLM processing yielded {len(data)} elements")
                        
                        data = [o for o in data if o.get('monthly', None)]
                        logger.warning(f"{self.config.planBaseUrl} trimmed to {len(data)} elements after removing monthly invalid elements")
    
                        self.saveCategoryJSON(Category.PLAN, location, data, extractedOn)
                        plans[location] = [Plan(**p) for p in data]
    
                        if not self.isProxyInUse():
                            break
                    else:
                        logger.warning(f"{self.config.planBaseUrl}, {location} error={result.error_message}")
            except Exception as e:
                logger.warning(f"{self.config.planBaseUrl}, {location} error={e}", exc_info=True)  
        return plans
