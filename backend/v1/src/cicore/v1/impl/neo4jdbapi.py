from datetime import date
from logging import getLogger
import re
from typing import Iterable

from neo4j._sync.driver import GraphDatabase

from cicore.v1.commons import Plan, Device, Deal, DBAPIFor, Carrier, Category
from cicore.v1.dbapi import DBAPI
from ciutils.v1.utils import check_neo4j_availability

_PLAN_PROPS = ", ".join([f"{k} : ${k}" for k, _ in Plan.model_fields.items()])
_DEAL_PROPS = ", ".join([f"{k} : ${k}" for k, _ in Deal.model_fields.items()])
_DEVICE_PROPS = ", ".join([f"{k} : ${k}" for k, _ in Device.model_fields.items()])

_SAVE_PLAN_QUERY = r"""
MERGE (l:Location {postcode: $postcode})
ON CREATE SET
    l.location = $location,
    l.state = $state
ON MATCH SET
    l.location = $location,
    l.state = $state
MERGE (pc:PlanCategory {name: $category})
MERGE (c:Carrier {name: $carrier})
MERGE (co:CollectedOn {value: $collected_on}) 
CREATE (p:Plan {_PROPS_PLACEHOLDER_})
CREATE (p)-[:FOR_LOCATION]->(l)
CREATE (p)-[:OF_CATEGORY]->(pc)
CREATE (p)-[:OFFERED_BY]->(c)
CREATE (p)-[:AS_ON]->(co)
RETURN p, l, pc, c, co
""".replace("_PROPS_PLACEHOLDER_", _PLAN_PROPS)

_SAVE_DEAL_QUERY = r"""
MERGE (l:Location {postcode: $postcode})
ON CREATE SET
    l.location = $location,
    l.state = $state
ON MATCH SET
    l.location = $location,
    l.state = $state
MERGE (dc:DealCategory {name: $category})
MERGE (c:Carrier {name: $carrier})
MERGE (co:CollectedOn {value: $collected_on}) 
MERGE (dd:DealDevice {device: $device}) 
CREATE (de:Deal {_PROPS_PLACEHOLDER_})
CREATE (de)-[:FOR_LOCATION]->(l)
CREATE (de)-[:OF_CATEGORY]->(dc)
CREATE (de)-[:OFFERED_BY]->(c)
CREATE (de)-[:AS_ON]->(co)
CREATE (de)-[:ON_DEVICE]->(dd)
RETURN de, l, dc, c, co, dd
""".replace("_PROPS_PLACEHOLDER_", _DEAL_PROPS)

_SAVE_DEVICE_QUERY = r"""
MERGE (l:Location {postcode: $postcode})
ON CREATE SET
    l.location = $location,
    l.state = $state
ON MATCH SET
    l.location = $location,
    l.state = $state
MERGE (dc:DeviceCategory {name: $category})
MERGE (c:Carrier {name: $carrier})
MERGE (b:Brand {name: $brand})
MERGE (co:CollectedOn {value: $collected_on}) 
CREATE (de:Device {_PROPS_PLACEHOLDER_})
CREATE (de)-[:FOR_LOCATION]->(l)
CREATE (de)-[:OF_CATEGORY]->(dc)
CREATE (de)-[:OFFERED_BY]->(c)
CREATE (de)-[:AS_ON]->(co)
CREATE (de)-[:OF_BRAND]->(b)
RETURN de, l, dc, c, co, b
""".replace("_PROPS_PLACEHOLDER_", _DEVICE_PROPS)

_SAVE_NODES_QUERIES = {
    Plan: re.sub(r"\s+", " ", _SAVE_PLAN_QUERY).strip(),
    Deal: re.sub(r"\s+", " ", _SAVE_DEAL_QUERY).strip(),
    Device: re.sub(r"\s+", " ", _SAVE_DEVICE_QUERY).strip(),
}

_READ_STATUS_QUERY = r"""
MATCH
    (c:Carrier {name: $carrier}),
    (y:CrawlCategory {name: $category}),
    (d:ExecutionOn {value: $executionOn})
MATCH 
    (d)-[:FOR_CRAWL_CATEGORY]->(y),
    (y)-[:FOR_CARRIER]->(c),
    (c)-[:HAS_STATUS]->(s:CrawlerStatus {category: $category})
RETURN 
    s.value AS status
"""

_SAVE_STATUS_QUERY = r"""
MERGE (c:Carrier {name: $carrier})
MERGE (y:CrawlCategory {name: $category})
MERGE (d:ExecutionOn {value: $executionOn})
MERGE (d)-[:FOR_CRAWL_CATEGORY]->(y)
MERGE (y)-[:FOR_CARRIER]->(c)
MERGE (c)-[:HAS_STATUS]->(s:CrawlerStatus {category: $category})
    ON CREATE SET s.value = $status, s.carrier = $carrier, s.category = $category, s.created_at = datetime()
    ON MATCH SET s.value = $status, s.updated_at = datetime()
RETURN
    s.value AS status
"""

_EXECUTION_STATUS_QUERIES = {
    "GET": re.sub(r"\s+", " ", _READ_STATUS_QUERY).strip(),
    "SAVE": re.sub(r"\s+", " ", _SAVE_STATUS_QUERY).strip(),
}

logger = getLogger(__name__)


@DBAPIFor("neo4j")
class Neo4jAPI(DBAPI):

    def __init__(self, *, url, httpurl, username, password):
        self.url, self.httpurl, self.username, self.password = \
            url, httpurl, username, password
        check_neo4j_availability(self.httpurl)
        self.driver = GraphDatabase.driver(self.url,
            auth=(self.username, self.password),
            encrypted=False)
        self.driver.verify_connectivity()
        for q in [_SAVE_NODES_QUERIES, _EXECUTION_STATUS_QUERIES]:
            logger.info("*" * 80)
            for k, v in q.items():
                logger.info(k)
                logger.info(v)
            logger.info("*" * 80)

    def getExecutionStatus(self, carrier:Carrier, category:Category, executionOn:date):
        with self.driver.session() as session:
            r = session.run(_EXECUTION_STATUS_QUERIES['GET'], carrier=carrier.value, category=category.value, executionOn=executionOn).single()
            return r['status'] if r else None

    def saveExecutionStatus(self, carrier:Carrier, category:Category, executionOn:date, status: str):
        with self.driver.session() as session:
            r = session.run(_EXECUTION_STATUS_QUERIES['SAVE'], carrier=carrier.value, category=category.value, executionOn=executionOn, status=status).single()
            return r['status'] if r else None
        
    def saveData(self, data:Iterable[Plan | Device | Deal]):
        with self.driver.session() as session:
            for d in data:
                session.run(_SAVE_NODES_QUERIES[type(d)], **d.model_dump()) 
