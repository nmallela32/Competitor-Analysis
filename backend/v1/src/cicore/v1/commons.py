from datetime import date
from enum import Enum
import importlib
from logging import getLogger, DEBUG
import os
from threading import Lock
from typing import Optional, List, Any, Type, Dict

from bs4.element import PageElement
from crawl4ai.extraction_strategy import JsonCssExtractionStrategy
from pydantic import BaseModel, Field
from pydantic.config import ConfigDict

from cicore.v1 import ModelProvider


class Category(str, Enum):
    PLAN = "plan"
    DEAL = "deal"
    DEVICE = "device"


class Carrier(str, Enum):
    ATT = "AT&T"
    TMOBILE = "T-Mobile"
    VERIZON = "Verizon"


class CIBase(BaseModel):
    carrier:Carrier = Field(..., description="The carrier for this record. AT&T, Verizon, ...")
    collected_on:date = Field(..., description="The date of collection")
    location:str = Field(..., description="The geography appllcable. Chicago, Dallas, Austin, Seattle, etc.")
    postcode:Optional[str] = Field(..., description="Postal code for the location")
    state:Optional[str] = Field(..., description="State for the location. WA, IL, AR, AK, etc.")


class Device(CIBase):
    brand:str = Field(..., description="The brand of the device.  Google, Apple, Samsung, Kyocera, Motorola, etc")
    model:str = Field(..., description="The model of the device.  Pixel 10, iPhone 17, Galaxy S25, etc.")
    category:str = Field(..., description="Category of the device. Smartphone, Tab, Watch, etc.")
    storage:str = Field(..., description="Permanent on device storage. 256GB, 512GB, 1TB, etc")
    color:str = Field(..., description="Color of the device. Blue, Red, Pantone, Orange, Black, etc.")
    full_price:float = Field(..., description="Full retail price.")
    monthly_price:float = Field(..., description="Monthly price to be billed every month")
    monthly_terms:Optional[List[str]] = Field(..., description="Terms and conditions for the monthly price")
    trade_in:bool = Field(..., description="Is the device eligible for trade in?")
    trade_in_details:Optional[List[str]] = Field(..., description="Trade in terms and conditions")
    availability:str = Field(..., description="Is the device available? Available, Out of stock, Available in 1 week, and so on.")
    features:List[str] = Field(..., description="Features of the device. Camera details, OS, charger, screensize etc.")
    refurbished:bool = Field(..., description="Is this a refurbished device?")
    model_year:int = Field(..., description="The year of this model")

    
class Plan(CIBase):
    title:str = Field(..., description="Title for the deal or promotion or offer")
    category:str = Field(..., description="Category: First responders, Veteran, Student, Data Only, Seniors, etc.")
    details:List[str] = Field(..., description="Details regarding the promotion")
    since:Optional[date] = Field(..., description="Starting date of the deal")
    till:Optional[date] = Field(..., description="The date till which the deal is offered")
    monthly:float = Field(..., description="monthly recurring charges")
    onetime:float = Field(..., description="Non recurring charges, activation fee, one time payment, etc")
    onetime_desc:str = Field(..., description="Detail regarding non recurring charges")
    eligibility:str = Field(..., description="Conditions for availing the plan")
    multiline:int = Field(..., description="Is multiline eligible? If so, # of lines that can be had under the plan")
    data_allowance:int = Field(..., description="Data allowance, in GB, per billing period. -1 for unlimited")
    talk_time:int = Field(..., description="Talk time per billing period, in minutes. -1 for unlimited")
    byod:bool = Field(..., description="Is this plan eligible for bring your won device. No need to buy a device with the plan")


class Deal(CIBase):
    title:str = Field(..., description="Title for the deal or promotion or offer")
    details:List[str] = Field(..., description="Details regarding the promotion")
    device:Optional[str] = Field(..., description="The deal related to device. Apple iPhone 17, Google Pixel 10, etc.")
    since:Optional[date] = Field(..., description="Starting date of the deal")
    till:Optional[date] = Field(..., description="The date till which the deal is offered")
    plan:Optional[str] = Field(..., description="The plan associated to the deal.  Verizon Unlimited, Verizon Unlimited 55+, TMobile Unlimited, etc.")


class CarrierConfig(BaseModel):
    carrier:Carrier = Field(..., description="Carrier for this config")
    planBaseUrl:str = Field(..., description="The base url for plans offered")
    deviceBaseUrl:str = Field(..., description="The base url for devices offered")
    dealBaseUrl:str = Field(..., description="The base url for deals offered")


CARRIER_CONFIGS = {
    Carrier.ATT: CarrierConfig(
        carrier=Carrier.ATT,
        planBaseUrl="https://www.att.com/wireless/",
        deviceBaseUrl="https://www.att.com/buy/phones/",
        dealBaseUrl="https://www.att.com/cell-phone-deals/"
    ),
    Carrier.TMOBILE: CarrierConfig(
        carrier=Carrier.TMOBILE,
        planBaseUrl="https://www.t-mobile.com/cell-phone-plans/",
        deviceBaseUrl="https://www.t-mobile.com/cell-phones/",
        dealBaseUrl="https://www.t-mobile.com/offers/"
    ),
    Carrier.VERIZON: CarrierConfig(
        carrier=Carrier.VERIZON,
        planBaseUrl="https://www.verizon.com/plans/unlimited/",
        deviceBaseUrl="https://www.verizon.com/smartphones/",
        dealBaseUrl="https://www.verizon.com/deals/"
    )
}


class DataConfig(BaseModel):
    category:Category = Field(..., description="Category for this config")
    model:Type = Field(..., description="Pydantic model")
    json_schema:Dict[str, Any] = Field(..., description="JSON schema of the model")


DATA_CONFIGS = {
    Category.DEAL: DataConfig(
        category=Category.DEAL,
        model=Deal,
        json_schema=Deal.model_json_schema()
    ),
    Category.PLAN: DataConfig(
        category=Category.PLAN,
        model=Plan,
        json_schema=Plan.model_json_schema()
    ),
    Category.DEVICE: DataConfig(
        category=Category.DEVICE,
        model=Device,
        json_schema=Device.model_json_schema()
    ),
}


class Location(BaseModel, frozen=True):
    model_config = ConfigDict(frozen=True)
    city:str = Field(..., description="Name of the city")
    postcode:str = Field(..., description="Post code (zip in US) of the location")
    state:str = Field(..., description="State of the city")
    lat:float = Field(..., description="Latitude")
    long:float = Field(..., description="Longitude")

    
def getCarrierConfig(carrier:Carrier):
    return CARRIER_CONFIGS[carrier]


_CRAWLERIMPL_REGISTRY = {}
_DBAPIIMPL_REGISTRY = {}
_LOCK = Lock()


logger = getLogger(__name__)

def DBAPIFor(dbtype:str):
    
    if not dbtype or not dbtype.strip():
        raise ValueError(dbtype)
    
    dbtype = dbtype.strip().lower()
    
    def inner(cls):
        if c := _DBAPIIMPL_REGISTRY.get(dbtype, None):
            raise ValueError(f"DBAPI Impl {c} registered already for {dbtype}")
        _DBAPIIMPL_REGISTRY[dbtype] = cls
        cls.dbtype = dbtype
        logger.info(f"{cls} registered for {cls.dbtype}")
        return cls
    
    return inner

def CrawlerFor(carrier:Carrier):
    
    def inner(cls):
        if c := _CRAWLERIMPL_REGISTRY.get(carrier, None):
            raise ValueError(f"AbstractCrawler {c} registered already for {carrier}")
        _CRAWLERIMPL_REGISTRY[carrier] = cls
        cls.carrier = carrier
        logger.info(f"{cls} registered for {cls.carrier}")
        return cls
    
    return inner


def getCrawler(carrier:Carrier):
    with _LOCK:
        if not _CRAWLERIMPL_REGISTRY:
            for c in Carrier:
                importlib.import_module(f".impl.{c.name.lower()}", ModelProvider.__module__)

    return _CRAWLERIMPL_REGISTRY[carrier]

def getDBAPI(dbtype:str):
    with _LOCK:
        if not _DBAPIIMPL_REGISTRY:
            for c in ["neo4jdbapi"]:
                importlib.import_module(f".impl.{c.lower()}", ModelProvider.__module__)

    return _DBAPIIMPL_REGISTRY[dbtype.strip().lower()]


def createDatastoreConfig(datastore:str):
    if datastore.strip().lower() == "neo4j":
        return {
            "url": os.getenv("NEO4J_URI", ""), 
            "httpurl": os.getenv("NEO4J_HTTP_URL", ""),
            "username": os.getenv("NEO4J_USERNAME", ""),
            "password": os.getenv("NEO4J_PASSWORD", "")
        }
    raise NotImplementedError(f"datastore: {datastore.strip().lower()}")

_LOCATIONS = []

def getLocations(limitLocations:int = -1):
    with _LOCK:
        if not _LOCATIONS:
            import pandas as pd
            source = os.getenv("CI_TOPSITES_XLSX", "/app/topsites.xlsx")
            df = pd.read_excel(source)
            seen = set()
            loaded = []
            for _, row in df.iterrows():
                city = str(row.get('City', '')).strip()
                state = str(row.get('State', '')).strip()
                #TODO: this is US specific. need to tailor it for the country. details, details!
                postcode = str(row.get('ZIP Code', '')).zfill(5)
                
                lat, long = 42.0000, -93.5000  # latitude, longitude of somehwere in iowa, treat it as center of US
                try:
                    lat, long = float(row.get("Latitude", None)), float(row.get("Longitude", None))
                except:
                    pass
                if postcode.lower() in seen:
                    continue
                loaded.append(Location(city=city, 
                   state=state, 
                   postcode=postcode, 
                   lat=lat, 
                   long=long))
                seen.add(postcode.lower())
                
            logger.info(f"{len(loaded)} locations loaded from {source}")
            loaded = sorted(loaded, key=lambda l: l.postcode)
            
            if logger.isEnabledFor(DEBUG):
                for l in loaded:
                    logger.info(f"{l.city} => {l}")

            
            if limitLocations > 0:
                logger.warning(f"Limiting locations to the top {limitLocations} from {len(loaded)}, sorted alphabetically by postcode")
                _LOCATIONS.extend(loaded[:limitLocations])
            else:
                _LOCATIONS.extend(loaded)
                
            logger.info(f"Processing for {[(l.city, l.state, l.postcode) for l in _LOCATIONS]}")
                
    return _LOCATIONS

class CIJsonCssExtractionStrategy(JsonCssExtractionStrategy):
    """
    Custom JsonCssExtractionStrategy to be able to specify strip and separator
    to the underlying BS4 call
    """
    
    def __init__(self, schema:Dict[str, Any], strip:bool=True, separator:str="|", **kwargs):
        self.strip = strip
        self.separator = separator
        super().__init__(schema, **kwargs)
        
    def _get_element_text(self, element:PageElement):
        return element.get_text(strip=self.strip, separator=self.separator)
