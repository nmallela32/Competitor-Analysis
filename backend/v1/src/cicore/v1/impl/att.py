from datetime import date
from logging import getLogger
from typing import List, Iterable, Dict, Any

from cicore.v1.commons import Carrier, CrawlerFor, Location, \
    DataConfig
from cicore.v1.crawlerapi import AbstractCrawler


logger = getLogger(__name__)


@CrawlerFor(carrier=Carrier.ATT)
class Crawler(AbstractCrawler):

    def forDeal(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs) -> Dict[Location, List[Any]]:
        logger.info(dataConfig)
        return {}
        
    def forDevice(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs) -> Dict[Location, List[Any]]:
        logger.info(dataConfig)
        return {}

    def forPlan(self, extractedOn:date, locations:Iterable[Location], dataConfig:DataConfig, **kwargs) -> Dict[Location, List[Any]]:
        logger.info(dataConfig)
        return {}
    
