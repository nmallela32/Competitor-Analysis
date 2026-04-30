from abc import ABC, abstractmethod
import asyncio
from datetime import date
from io import BytesIO
import json
from logging import getLogger
import os
from time import perf_counter
from typing import List, Iterable, Dict, Any

from PIL import Image

from cicore.v1 import getProxy, getOutPath, extract_content, logTokenUsage, \
    is_bypass_db_ops, extractFromImage
from cicore.v1.commons import Category, CarrierConfig, getDBAPI, Location, \
    DataConfig, DATA_CONFIGS, createDatastoreConfig
from cicore.v1.url_utils import dedupe_device_urls

logger = getLogger(__name__)


class AbstractCrawler(ABC):

    def __init__(self, categories:List[Category], config:CarrierConfig, datastore:str):
        categoriesAbsent = not categories
        configAbsent = not config
        datastoreAbsent = not datastore or not datastore.strip().lower()
        
        if categoriesAbsent or configAbsent or datastoreAbsent:
            raise ValueError(f"categoriesAbsent: {categoriesAbsent}, configAbsent: {configAbsent}, datastoreAbsent: {datastoreAbsent}")
        
        self.categories = categories
        self.config = config
        self.datastore = datastore.strip().lower()
        
        try:
            self.dbapi = getDBAPI(self.datastore)(**createDatastoreConfig(self.datastore)) if not is_bypass_db_ops() else None
        except Exception as e:
            raise ValueError(datastore) from e

    def isProxyInUse(self):
        return os.getenv("CI_USE_PROXY", "false").strip().lower() == "true"
    
    def getProxy(self, location):
        """
        Convenience method on getProxy to only return the 2nd dict config value from
        getProxy's tuple
        """
        return getProxy(location.city)[1]

    def filterDevices(self, toFilter:List[str | Any], filtercriteria:set=set()):
        unique_urls = dedupe_device_urls(toFilter)
        if not filtercriteria:
            return unique_urls
        
        filtered_list = []
    
        for o in unique_urls:
            # Convert the item to lowercase once for case-insensitive matching
            item_lower = (o["url"] if isinstance(o, dict) else o).lower()
            
            # Check if the item matches any of the required combinations
            for combination in filtercriteria:
                # Check if ALL keywords in the combination are present in the item
                if all(keyword.lower() in item_lower for keyword in combination):
                    filtered_list.append(o)
                    # Once a match is found, move to the next item in the original list
                    break
                    
        return filtered_list

    def _writeToFile(self, folder, filename, content, mode="w", encoding="utf-8"): 
        file = f"{folder}/{filename}"
        if mode == "wb":
            with open(file, mode) as f:
                f.write(content)
        else:
            with open(file, mode, encoding=encoding) as f:
                f.write(content)

    def saveImage(self, url, category, location, filename, content, onDate:date=date.today()):
        self._writeToFile(getOutPath(self.carrier.name, category.name, f"{location.city}-{location.postcode}", onDate.isoformat()),
            filename,
            content,
            mode="wb")

    def saveHTML(self, url, category, location, filename, html, onDate:date=date.today()):
        self._writeToFile(getOutPath(self.carrier.name, category.name, f"{location.city}-{location.postcode}", onDate.isoformat()),
            filename,
            html)

    def savePageJSON(self, url, filename, data, onDate:date=date.today()):
        pass
    
    def saveCategoryJSON(self, category, location, data, onDate:date=date.today()):
        self._writeToFile(getOutPath(self.carrier.name, category.name, f"{location.city}-{location.postcode}", onDate.isoformat()),
            "data.json",
            data if isinstance(data, str) else json.dumps(data, indent=4))

    def extractFromImage(self, context, category:Category, content:bytes, systemInstruction, userInstruction, maxHeight:int=1500):
        try:
            started = perf_counter()
            buffer = None
            with Image.open(BytesIO(content)) as img:
                if img.height > maxHeight:
                    buffer = BytesIO()
                    limitto = (0, 0, img.width, maxHeight)
                    img.crop(limitto).save(buffer, format="png")
            content, usage = extractFromImage(systemInstruction, userInstruction, buffer.getvalue() if buffer else content)
            logTokenUsage(context, category, usage)
            return content
        finally:
            ended = perf_counter()
            logger.info(f"{context} {category.name} took {(ended - started):.3f} seconds")
        
    def extractFromContent(self, context, category, systemInstruction, userInstruction, asJson=True):
        try:
            started = perf_counter()
            content, usage = extract_content(systemInstruction, userInstruction)
            logTokenUsage(context, category, usage)
            if asJson:
                return json.loads(content)
            return content
        finally:
            ended = perf_counter()
            logger.info(f"{context} {category.name} took {(ended - started):.3f} seconds")
    
    @abstractmethod
    async def forDeal(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs) -> Dict[Location, List[Any]]:
        pass
        # raise NotImplementedError
    
    @abstractmethod
    async def forDevice(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs) -> Dict[Location, List[Any]]:
        pass
        # raise NotImplementedError

    @abstractmethod
    async def forPlan(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs) -> Dict[Location, List[Any]]:
        pass
        # raise NotImplementedError

    def duplicateFirstLocationDataForOthers(self, locations, dataMap) -> Dict[Location, List[Any]]:
        if not self.isProxyInUse() and dataMap:
            data = dataMap[locations[0]]
            for l in locations[1:]:
                copied = [d.model_copy() for d in data]
                dataMap[l] = copied
                for d in copied:
                    d.location = l.city
                    d.postcode = l.postcode
                    d.state = l.state
        return dataMap

    def crawl(self, locations:List[Location], extractedOn:date=date.today(), *, devicefilters:set=set()):
        kwargs = {
            "devicefilters": devicefilters
        }
        if not self.config:
            raise ValueError(f"{self} isn't initiated")
        if not locations:
            raise ValueError(f"No locations to process")
        for category in self.categories:
            started = perf_counter()
            try:
                status = None
                status = self.dbapi and self.dbapi.getExecutionStatus(self.carrier, category, extractedOn)
                if status == "in process":
                    raise Exception(f"{self.carrier.value}:{category.value}:{extractedOn} is in {status}")
                else:
                    self.dbapi and self.dbapi.saveExecutionStatus(self.carrier, category, extractedOn, "in process")
                logger.info(f"{self.carrier} {category} started.")
                to_run = getattr(self, f"for{category.name.capitalize()}")
                locationsData = asyncio.run(to_run(extractedOn, locations, DATA_CONFIGS[category], **kwargs))
                locationsData = self.duplicateFirstLocationDataForOthers(locations, locationsData)
                self.dbapi and self.dbapi.saveExecutionStatus(self.carrier, category, extractedOn, "crawled")
                for k, v in locationsData.items():
                    logger.info(f"{self.carrier} {category} {k} saving {len(v)} records to database")
                    self.dbapi and self.dbapi.saveData(v)
                self.dbapi and self.dbapi.saveExecutionStatus(self.carrier, category, extractedOn, "completed")
            except Exception as e:
                logger.error(f"{self.carrier} {category} resulted in error {e}", exc_info=True)
                self.dbapi and self.dbapi.saveExecutionStatus(self.carrier, category, extractedOn, "errored")
            finally:
                ended = perf_counter()
                logger.info(f"{self.carrier} {category} finished. duration: {(ended-started):.3f} seconds")
