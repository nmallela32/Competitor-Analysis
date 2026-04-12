from datetime import date
import json
from logging import getLogger, DEBUG
from os import getenv
from time import sleep as wait_for_seconds
from typing import List

from playwright.sync_api._generated import Page
from pydantic import BaseModel

from cicore.v1.pwscrapper import DEAL_JSON_SCHEMA, DEVICE_JSON_SCHEMA,\
    Scrapper
from playwright.sync_api import expect


logger = getLogger(__name__)

DEFAULT_SCROLL_WAIT_TIME = 0.4  # SECONDS
try:
    SCROLL_WAIT_TIME = int(getenv("SCROLL_WAIT_TIME", "SCROLL_WAIT_TIME"))
except:
    SCROLL_WAIT_TIME = DEFAULT_SCROLL_WAIT_TIME

NO_TRADE_IN = "notradein"
TRADE_IN = "tradein"

class ATTScrapper(Scrapper):

    def _as_user_messages(self, data):
        user_messages = []
        for k, v in data.items():
            for item_id, item in v.items():
                user_messages.append({"role":"user", 
                        "content":f"""<div id='{item_id}' data-testid='{item_id}' category='{k}'>
                    {item['item_html']}
                    {item['details_html']}
                     </div>
                """})
        
        user_messages.append({
                "role":"user", 
                "content":f"</$$$>"})
        return user_messages

    
class PlansScrapper(ATTScrapper):
    pass

class DevicesScrapper(ATTScrapper):

    def collectPhones(self, pc:dict, page:Page) -> List[dict]:
        data = {
        }

        for tradeInSelector, tradeIn, key in [
                ("input#tradeInToggle_desktop", False, NO_TRADE_IN),
                ("input#tradeInToggle_desktop", True, TRADE_IN),
            ]:
            page.evaluate("window.scrollTo(0, 0)")
            if not (elem := page.locator(tradeInSelector).first):
                logger.warning(f"{tradeInSelector} not found, processing as is")
            else:
                if not tradeIn == elem.is_checked():
                    elem.click()
                    expect(elem).to_have_attribute("aria-checked", "true" if tradeIn else "false")
                    wait_for_seconds(3)
            d = data[key] = {}
            for i, card in enumerate(page.locator("div[aria-label='product_card']").all()):
                # page.evaluate(f"window.scrollTo(0, 300*{i+1})")
                item_id = card.get_attribute("data-testid")
                card.scroll_into_view_if_needed()
                logger.info(f"Processing item {i} id : {item_id}")
                if d.get(item_id):
                    continue
                d[item_id] = {}
                toClick = card.locator("a[aria-label='quick view link']")
                if toClick.is_visible():
                    toClick.click()
                    wait_for_seconds(0.2)
                    modal = page.locator("div#quick-view-modal[data-comp='modal-duc']")
                    d[item_id].update({
                        "details_html": modal.inner_html(),
                        "details_text": modal.inner_text()
                    })
                    page.locator("button[data-testid='duc-modal-close-btn']").click()
                toClick = card.locator("a.legal-text[role='link']") #, has_text="See price details")
                # logger.info(toClick)
                toClick.scroll_into_view_if_needed()
                if toClick.is_visible():
                    toClick.click()
                    wait_for_seconds(0.2)
                    modal = page.locator("div.duc-modal-content")
                    modal.wait_for(state="visible")
                    d[item_id].update({
                        "price_html": modal.inner_html(),
                        "price_text": modal.inner_text()
                    })
                    page.get_by_test_id("duc-modal-close-btn").click()
                d[item_id].update({
                    "item_text": card.inner_text(),
                    "item_html": card.inner_html()
                })
                logger.debug(f"{item_id} : {d[item_id].keys()}")
            logger.info(f"Collected {len(d.keys())} products for {key} category from {page.url}")
        logger.info(f"Collected products under {set(data.keys())} from {page.url}")

        # def _transform(data):
        #     d = {}
        #     for key in [NO_TRADE_IN, TRADE_IN]:
        #         for k, v in data[key].items():
        #             d[f"{key}|{k}"] = v
        #     return d
        # return _transform(data)
        return data
        
    def createElementsUserMessages(self, pc:dict, page:Page):
        data = {}
        for tab, method in [("Phones", self.collectPhones)]: #, "Tablets", "Smartwatches", "Accessories"]:
            logger.info(f"Processing {tab}")
            page.evaluate("window.scrollTo(0, 0)")
            page.locator("a[role='tab']", has_text=tab).click()
            wait_for_seconds(2)
            if dismissable := page.locator("div[role='button']", has_text="No thanks").first:
                if dismissable.is_visible():
                    dismissable.click()
            # if hide := page.locator("div[role='button']", has_text="Hide filters"):
            #     if hide.is_visible():
            #         hide.click()
            wait_for_seconds(3)
            data.update(method(pc, page))
        return self._as_user_messages(data)

    def extractData(self, pc:dict, page:Page, cleanse:bool=False):
        return super().extractData(pc, page, cleanse)


    def initAssistant(self):
        system_prompt = \
f"""
You are an expert data extractor specialized in analyzing raw HTML code.
Your task is to identify and extract device only from the given HTML content  
Crucially, your entire response MUST be a valid, JSON object with good keys deviceName, 
brand, model, storage, ram, colors, basePrice, date (current date),
are captured for every device.  All else should be concisely converted to a single
coherent english sentence into other_details key
use this schema to produce the output {DEVICE_JSON_SCHEMA} per device.  Pay attention to 
the category element to discriminate between devices with trade in (exchange) or no trade in (no exchange).  
Its  essential that you identify it and then tag it appropriately in the output that 
you provide as it is a big determinant.
"""
        
        user_prompt = \
f"""
Analyze the following HTML content given over multiple prompts and extract all device 
information till </$$$> prompt that signifies end of the sequence. 
Include key details like prices, contract lengths, device models, and any promotional terms.
Return the consolidated data as a single JSON array named 'extracted_data'
"""
        
        messages = [
            {"role":"system", "content":system_prompt},
            {"role":"user", "content":user_prompt}
        ]
        return messages


class DealsScrapper(ATTScrapper):

    def extractData(self, pc: dict, page: Page, cleanse:bool=False):
        return super().extractData(pc, page, cleanse)

    def createElementsUserMessages(self, pc: dict, page: Page):
        data = {}
        data["prominent"] = self.extractCarouselDeals(page)
        data["smartphones"] = self.extractDeals(page, "Smartphones")
        data["apple"] = self.extractDeals(page, "Apple")
        data["android"] = self.extractDeals(page, "Android")
        outfile = f"{self.output}/att-deals-{date.today().isoformat()}.json"
        logger.debug(f"Writing {data.keys()} to {outfile}")
        for k in data.keys():
            logger.debug(f"{k} has {len(data[k])} elements")
        with open(outfile, "w", encoding="utf-8") as df:
            df.write(json.dumps(data, indent=2))
            logger.info(f"Wrote extracted data to {outfile}")
        user_messages = self._as_user_messages(data)
        return user_messages
    
    def fromPopup(self, page, parent, selector, has_text):
        elem = parent.locator(selector, has_text=has_text) if has_text \
            else parent.locator(selector)
        elem.click()
        content = page.locator("div.duc-modal-content")
        content.wait_for(state="visible")
        text, html = content.inner_text(), content.inner_html()
        page.get_by_test_id("duc-modal-close-btn").click()
        return text, html
    
    def scrollTill(self, page, selector, has_text=None):
        i = 0
        proceed = False
        elem = None
        while i < 12:
            elem = page.locator(selector, has_text=has_text) if has_text \
                else page.locator(selector)
            if proceed := elem.is_visible():
                break
            else:
                logger.debug(f"Failed to locate {selector} section, {i+1}/12")
                i += 1
                page.mouse.wheel(delta_x=0, delta_y=100)
                wait_for_seconds(SCROLL_WAIT_TIME)
        if not proceed:
            errText = f"{selector}/{has_text}" if has_text else selector
            logger.error(f"Failed to locate {errText} section")
            raise Exception(f"Failed to locate {errText} section")
        return elem, proceed

    def extractDeals(self, page: Page, sectionName: str):
        data = {}
        page.evaluate("window.scrollTo(0, 0)")
        # "button[role='tab']"
        elem, _ = self.scrollTill(page, "button[role='tab']", has_text=sectionName)
        elem.click()

        ariaControls = elem.get_attribute("aria-controls")
        logger.debug(f"{sectionName} : {ariaControls}")

        elem, _ = self.scrollTill(page, f"div[id='{ariaControls}']")
        i = 0
        while True:
            i += 1
            try:
                button = elem.locator("div.carousel-indicator > ul > li > button", has_text=f"Slide {i}").first
                button.click(timeout=2000)
            except:
                logger.warning(f"No more to process, Slide {i+1} not available")
                break   # no more slides to click
            for pcard in elem.get_by_test_id("product-card").all():
                item_text = pcard.inner_text()
                item_id = item_text[:50].replace("\n", "$")
                if item_id in data.keys():
                    continue
                # text, html = self.fromPopup(page, pcard, "a", "See offer details")
                data[item_id] = d = {}
                if toClick := pcard.locator("a", has_text="See offer details").first:
                    toClick.click()
                    details = page.locator("div.duc-modal-content")
                    details.wait_for(state="visible")
                    d = {
                        "details_html": details.inner_html(),
                        "details_text": details.inner_text()
                    }
                    page.get_by_test_id("duc-modal-close-btn").click()
                d.update({
                    "item_text": item_text,
                    "item_html": pcard.inner_html(),
                })
        return data

    def extractCarouselDeals(self, page):
        data = {}
        page.evaluate("window.scrollTo(0, 280)")
        carouselSectionSelector = "section[aria-roledescription='carousel']"
        carousel = page.locator(carouselSectionSelector)
        carousel.wait_for(state="visible")
        buttonsSelectors = [f"film-strip-carousel-button-{i+1}" for i in range(4)]
        # i = 0
        # while True:
        for bs in buttonsSelectors:
            # bs = f"film-strip-carousel-button-{i+1}"
            try:
                b = carousel.get_by_test_id(bs)
                b.scroll_into_view_if_needed()
                b.click()
            except:
                logger.error(f"{bs} not visited")
                break   # no more slides to click
            film = carousel.locator("div.film.active[aria-roledescription='slide']")
            film.wait_for(state="visible")
            item_text = film.inner_text()
            item_id = item_text[:50].replace("\n", "$")
            if item_id in data.keys():
                continue
            data[item_id] = d = {}
            # text, html = self.fromPopup(page, film, "button.nowrap", "See offer modal")
            if toClick := film.locator("button.nowrap", has_text="See offer details"):
                toClick.scroll_into_view_if_needed()
                toClick.click()
                modal = page.locator("div.duc-modal-content")
                modal.wait_for(state="visible")
                d = {
                    "details_html": modal.inner_html(),
                    "details_text": modal.inner_text()
                }
                page.get_by_test_id("duc-modal-close-btn").click()
            d.update({
                "item_text": item_text,
                "item_html": film.inner_html(),
            })
        return data
            

    def initAssistant(self):
        system_prompt = \
f"""
You are an expert data extractor specialized in analyzing raw HTML code.
Your task is to identify and extract deals only from the given HTML content  
Crucially, your entire response MUST be a valid, JSON object with good keys such 
as terms of deals, plans and devices included in the deal, discounts,
offer period, one time charges, upfront payment, contract obligations, offer 
locality, recurring and nonrecurring charges, exchange eligibility, etc.
use this schema to produce the output {DEAL_JSON_SCHEMA} per deal
data-testid of the root div for each element should be the key for the response
json being given.
Any terms and conditions and other data that is all a list of items - such as 
ul/li or ol/li or others - you should get them as separate line items into the
appropriate data element in the extracted data
"""
        
        user_prompt = \
f"""
Analyze the following HTML content given over multiple prompts and extract all device 
information till </$$$> prompt that signifies end of the sequence. Extract all relevant
and deal terms. Return the consolidated data as a single JSON array named 'extracted_data'
Wait till you get the </$$$> prompt to analyze all the contents and provide a single
response.
"""
        
        messages = [
            {"role":"system", "content":system_prompt},
            {"role":"user", "content":user_prompt}
        ]
        return messages
