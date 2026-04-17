import asyncio
from datetime import date, datetime, timedelta
import json
from logging import getLogger
import os
import re
import time
from typing import Any
from typing import Dict, List, Tuple
from typing import Optional
import uuid

from collections import defaultdict
from bs4 import BeautifulSoup
from langchain.chains import ConversationalRetrievalChain
from langchain.memory import ConversationBufferMemory
from langchain.prompts import PromptTemplate
from langchain.schema import BaseRetriever
from langchain.schema import Document
from pydantic import Field, ConfigDict

from cicore.v1 import CARRIER_DATA, CARRIER_NAME, CARRIER_URLS, STRUCTURED_PROMPT_TEMPLATE, UNSTRUCTURED_PROMPT_TEMPLATE, createCrawlerParams, CATEGORY_PLANS, CATEGORY_DEVICES, \
    CATEGORY_DEALS, get_embeddings_provider, get_chat_model, ModelProvider, get_crawler4ai_llmconfig, get_model_api_key, is_bypass_db_ops

from crawl4ai import AsyncWebCrawler, LLMConfig, LLMExtractionStrategy
from langchain_community.vectorstores import Neo4jVector
from neo4j import GraphDatabase
import pandas as pd

MIN_PLAN_PRICE = 10.0
MAX_PLAN_PRICE = 120.0

logger = getLogger(__name__)

PLAN_QUERY = """
MATCH (p:Plan {plan_type: 'service'})-[:OFFERED_BY]->(c:Carrier)
MATCH (p)-[:AVAILABLE_IN]->(l:Location)-[:PART_OF]->(a:Area)
MATCH (p)-[:EXTRACTED_AT]->(d:Date)
WHERE date(d.extracted_at) >= date($since)
RETURN p.id as plan_id,
    p.name as plan_name,
    p.price as price,
    p.price_text as price_text,
    p.data as data,
    p.features as features,
    p.multi_line_prices as multi_line_prices,
    c.name as carrier,
    l.zip_code as zip_code,
    l.city as city,
    l.state as state,
    a.name as area_name,
    d.extracted_at as extracted_at
ORDER BY c.name, p.price
"""

DEVICE_QUERY = """
MATCH (dv:Device)-[:OFFERED_BY]->(c:Carrier)
MATCH (dv)-[:AVAILABLE_IN]->(l:Location)-[:PART_OF]->(a:Area)
MATCH (dv)-[:EXTRACTED_AT]->(d:Date)
WHERE date(d.extracted_at) >= date($since)
RETURN dv.id as device_id,
    dv.category as category,
    dv.brand as brand,
    dv.model as model,
    dv.storage as storage,
    dv.color as color,
    dv.price as price,
    dv.monthly_price as monthly_price,
    dv.tradein as tradein,
    dv.tradein_details as tradein_details,
    dv.available as available,
    c.name as carrier,
    l.zip_code as zip_code,
    l.city as city,
    l.state as state,
    a.name as area_name,
    d.extracted_at as extracted_at
ORDER BY dv.brand
"""

DEAL_QUERY = """
MATCH (dl:Deal)-[:OFFERED_BY]->(c:Carrier)
MATCH (dl)-[:AVAILABLE_IN]->(l:Location)-[:PART_OF]->(a:Area)
MATCH (dl)-[:EXTRACTED_AT]->(d:Date)
WHERE date(d.extracted_at) >= date($since)
RETURN dl.id as deal_id,
    dl.brand as brand,
    dl.name as name,
    c.name as carrier,
    l.zip_code as zip_code,
    l.city as city,
    l.state as state,
    a.name as area_name,
    d.extracted_at as extracted_at
ORDER BY dl.name
"""

PLAN_EMBEDDING_MERGE = """
UNWIND $data AS row
CALL {
WITH row
MERGE (c:PlanEmbeddingEnhanced {id: row.id})
// If you have the helper proc, you can use it instead of the next line:
// CALL db.create.setNodeVectorProperty(c, 'embedding', row.embedding)
SET c.embedding = row.embedding,
    c.content   = row.text,
    c += row.metadata
} IN TRANSACTIONS OF 1000 ROWS
"""

DEVICE_EMBEDDING_MERGE = """
UNWIND $data AS row
CALL {
WITH row
MERGE (dv:DeviceEmbeddingEnhanced {id: row.id})
// If you have the helper proc, you can use it instead of the next line:
// CALL db.create.setNodeVectorProperty(c, 'embedding', row.embedding)
SET dv.embedding = row.embedding,
    dv.content   = row.text,
    dv += row.metadata
} IN TRANSACTIONS OF 1000 ROWS
"""

DEAL_EMBEDDING_MERGE = """
UNWIND $data AS row
CALL {
WITH row
MERGE (dl:DealEmbeddingEnhanced {id: row.id})
// If you have the helper proc, you can use it instead of the next line:
// CALL db.create.setNodeVectorProperty(c, 'embedding', row.embedding)
SET dl.embedding = row.embedding,
    dl.content   = row.text,
    dl += row.metadata
} IN TRANSACTIONS OF 1000 ROWS
"""

METHOD_KEY = "method"
QUERY_KEY = "query"
MERGE_KEY = "merge"
IDFIELD_KEY = "idField"

_CATEGORY_MAP = {
    CATEGORY_PLANS: {
        METHOD_KEY: "_createPlanDoc",
        QUERY_KEY: PLAN_QUERY,
        MERGE_KEY: PLAN_EMBEDDING_MERGE,
        IDFIELD_KEY: "plan_id",
    },
    CATEGORY_DEVICES: {
        METHOD_KEY: "_createDeviceDoc",
        QUERY_KEY: DEVICE_QUERY,
        MERGE_KEY: DEVICE_EMBEDDING_MERGE,
        IDFIELD_KEY: "device_id",
    },
    CATEGORY_DEALS: {
        METHOD_KEY: "_createDealDoc",
        QUERY_KEY: DEAL_QUERY,
        MERGE_KEY: DEAL_EMBEDDING_MERGE,
        IDFIELD_KEY: "deal_id",
    }
}

class DataAPI:
    """Data API for querying plans, devices, deals, and generating embeddings."""
    
    def get_location_summary(self) -> pd.DataFrame:
        """Get summary statistics for all locations."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (l:Location)-[:PART_OF]->(a:Area)
                MATCH (p:Plan {plan_type: 'service'})-[:AVAILABLE_IN]->(l)
                MATCH (p)-[:OFFERED_BY]->(c:Carrier)
                WITH a.name as area_name, 
                     l.city as city,
                     l.state as state,
                     l.zip_code as zip_code,
                     COUNT(DISTINCT p) as total_plans,
                     COUNT(DISTINCT c) as carriers,
                     AVG(p.price) as avg_price,
                     MIN(p.price) as min_price,
                     MAX(p.price) as max_price
                RETURN area_name, city, state, zip_code, total_plans, carriers, 
                       round(avg_price, 2) as avg_price,
                       round(min_price, 2) as min_price, 
                       round(max_price, 2) as max_price
                ORDER BY area_name
            """)
            
            data = []
            for record in result:
                data.append({
                    'Area': record['area_name'],
                    'City': record['city'],
                    'State': record['state'],
                    'ZIP Code': record['zip_code'],
                    'Total Plans': record['total_plans'],
                    'Carriers': record['carriers'],
                    'Avg Price': f"${record['avg_price']}",
                    'Price Range': f"${record['min_price']} - ${record['max_price']}"
                })
            
            return pd.DataFrame(data)
    
    def compareplans(self, fromDate: str, toDate: str, carrier: str=None, location: str=None, priceMin: int=None, priceMax: int=None) -> str:
            query = """
                    MATCH (plan:Plan)-[r1]-(date:Date),
                    (plan)-[r2]-(carrier:Carrier),
                    (plan)-[r3]-(location:Location),
                    (location)-[r4]-(area:Area)
                    WHERE date(datetime(date.extracted_at)) >= date($fromDate)
                    AND date(datetime(date.extracted_at)) <= date($toDate)
                    """

            params = {"fromDate": fromDate, "toDate": toDate}

            if carrier and carrier.lower() != "all" and carrier.lower() != "":
                query += "AND toLower(carrier.name) = toLower($carrier)"
                params["carrier"] = carrier

            if location and location.lower() != "":
                query += """
                AND (
                    toLower(location.zip_code) = toLower($location)
                    OR toLower(location.city) = toLower($location)
                    OR toLower(location.state) = toLower($location)
                )
                """
                params["location"] = location 
            if priceMin is not None:
                query += "AND toFloat(plan.price) >= toFloat($priceMin)"
                params["priceMin"] = priceMin
            if priceMax is not None:
                query += "AND toFloat(plan.price) <= toFloat($priceMax)"
                params["priceMax"] = priceMax
                
            query += """
            RETURN
                type(r1) AS date_relationship,
                date.extracted_at AS date,
                plan.name as name,
                plan.price as price,
                plan.data as data,
                plan.plan_type as plan_type,
                plan.multi_line_prices as multi_line_prices,
                plan.features as features,
                type(r2) AS carrier_relationship,
                carrier.name AS carrier_name,
                type(r3) AS location_relationship,
                location.zip_code as zip_code,
                location.city as city,
                location.state as state,
                location.area_code as area_code,
                type(r4) AS area_relationship,
                area.name AS area_name
            """

            with self.driver.session() as session:
             result = session.run(query, **params)
             rows = [record.data() for record in result]
            return rows
        
    def get_phone_deals(self, fromDate: str, toDate: str, location: str = None, carrier: str = None, brand: str = None, model: str = None) -> List[Dict[str, Any]]:
        """Retrieve phone deals with flexible filters (brand, carrier, location, model)."""

        query = """
            MATCH (dl:Deal)-[:OFFERED_BY]->(c:Carrier),
                (dl)-[:AVAILABLE_IN]->(l:Location),
                (dl)-[:EXTRACTED_AT]->(d:Date)
        """

        where_clauses = []
        params = {}

        # Date filters
        if fromDate:
            where_clauses.append("date(datetime(d.extracted_at)) >= date($fromDate)")
            params["fromDate"] = fromDate
        if toDate:
            where_clauses.append("date(datetime(d.extracted_at)) <= date($toDate)")
            params["toDate"] = toDate

        # Carrier filter
        if carrier and carrier.lower() != "all":
            where_clauses.append("toLower(c.name) = toLower($carrier)")
            params["carrier"] = carrier

        # Location filter (city/state/zip)
        if location and location.lower() != "all":
            where_clauses.append("""
                (
                    toLower(l.city) = toLower($location)
                    OR toLower(l.state) = toLower($location)
                    OR toLower(l.zip_code) = toLower($location)
                )
            """)
            params["location"] = location

        # Brand filter (including "Others")
        if brand and brand.lower() != "all":
            if brand == "Others":
                where_clauses.append("""
                    NOT toLower(dl.brand) IN ['samsung', 'apple', 'google', 'motorola']
                """)
            else:
                where_clauses.append("toLower(dl.brand) = toLower($brand)")
                params["brand"] = brand

        # Model filter
        if model and model.lower() != "all":
            where_clauses.append("""
                (
                    (dl.model IS NOT NULL AND toLower(dl.model) CONTAINS toLower($model))
                    OR (dl.name IS NOT NULL AND toLower(dl.name) CONTAINS toLower($model))
                )
            """)
            params["model"] = model

        # Combine all filters
        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)

        # Return consistent output
        query += """
            RETURN
                dl.brand AS brand,
                dl.model AS model,
                dl.name AS deal_name,
                c.name AS carrier,
                l.city AS city,
                l.state AS state,
                l.zip_code AS zip_code,
                d.extracted_at AS date
            ORDER BY d.extracted_at DESC
        """

        with self.driver.session() as session:
            result = session.run(query, **params)
            return [record.data() for record in result]
        
    def get_devices(self, fromDate: str, toDate: str, model: str=None, storage_gb: str=None,
                    carrier: str=None, location: str=None, priceMin: int=None, priceMax: int=None,
                    brand: str=None) -> List[Dict[str, Any]]:
        """Retrieves device data based on various filters, with optional date filtering."""
        
        query = """
            MATCH (dv:Device)-[r1]-(date:Date),
            (dv)-[r2]-(carrier:Carrier),     
            (dv)-[r3]-(location:Location),
            (location)-[r4]-(area:Area)
            """
        
        where_clauses = []
        params = {}

        # Date filters
        if fromDate:
            where_clauses.append("date(datetime(date.extracted_at)) >= date($fromDate)")
            params["fromDate"] = fromDate

        if toDate:
            where_clauses.append("date(datetime(date.extracted_at)) <= date($toDate)")
            params["toDate"] = toDate

        # Brand filter
        if brand and brand.lower() != "all":
            where_clauses.append("toLower(dv.brand) = toLower($brand)")
            params["brand"] = brand

        # Other filters
        if carrier and carrier.lower() != "all":
            where_clauses.append("toLower(carrier.name) = toLower($carrier)")
            params["carrier"] = carrier

        if model and model.lower() != "all":
            where_clauses.append("toLower(dv.model) CONTAINS toLower($model)")
            params["model"] = model

        if storage_gb and storage_gb.lower() != "all":
            where_clauses.append("dv.storage = $storage_gb")
            params["storage_gb"] = int(storage_gb)
        
        if location and location.lower() != "all":
            where_clauses.append("""
            (
                toLower(location.zip_code) = toLower($location)
                OR toLower(location.city) = toLower($location)
                OR toLower(location.state) = toLower($location)
            )
            """)
            params["location"] = location

        if priceMin is not None:
            where_clauses.append("toFloat(REPLACE(dv.price, '$', '')) >= $priceMin")
            params["priceMin"] = priceMin

        if priceMax is not None:
            where_clauses.append("toFloat(REPLACE(dv.price, '$', '')) <= $priceMax")
            params["priceMax"] = priceMax

        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)
                
        query += """
            RETURN
                type(r1) AS date_relationship,
                date.extracted_at AS date,
                dv.category AS category,
                dv.brand AS brand,
                dv.model AS model,
                dv.family AS family,
                dv.storage AS storage,
                dv.color AS color,
                dv.price AS price,
                dv.available AS availability,
                type(r2) AS carrier_relationship,
                carrier.name AS carrier_name,
                type(r3) AS location_relationship,
                location.city as city,
                location.state as state,
                location.zip_code as zip_code,
                type(r4) AS area_relationship,
                area.name AS area_name
            """

        with self.driver.session() as session:
            result = session.run(query, **params)
            rows = [record.data() for record in result]
            return rows

    def get_all_cities(self):
        with self.driver.session() as session:
            query = """
            MATCH (n) WHERE n:Deal OR n:Device
            OPTIONAL MATCH (n)-[:AVAILABLE_IN]->(l:Location)
            WITH COLLECT(DISTINCT trim(coalesce(n.city, ''))) +
            COLLECT(DISTINCT trim(coalesce(l.city, ''))) AS all_cities
            UNWIND all_cities AS city
            WITH DISTINCT city
            WHERE city IS NOT NULL AND city <> ''
            RETURN city
            ORDER BY city
            """
            result = session.run(query)
            cities = ["All"] + [record["city"] for record in result]
            return cities

    def get_promo_activity(self, start_date=None, end_date=None, brand=None, city=None, model=None):
        group_by = "day"
        if start_date and end_date:
            try:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                end_dt = datetime.strptime(end_date, "%Y-%m-%d")
                delta_days = (end_dt - start_dt).days
                if delta_days > 30:
                    group_by = "month"
                elif delta_days > 7:
                    group_by = "week"
            except Exception:
                pass

        with self.driver.session() as session:
            if city and city.lower() != "all":
                deals_city_filter = "AND toLower(trim(coalesce(dl.city, l.city, ''))) = toLower(trim($city))"
                devices_city_filter = "AND toLower(trim(coalesce(dv.city, l.city, ''))) = toLower(trim($city))"

                query_deals = f"""
                    MATCH (dl:Deal)-[:OFFERED_BY]->(c:Carrier)
                    OPTIONAL MATCH (dl)-[:AVAILABLE_IN]->(l:Location)
                    MATCH (dl)-[:EXTRACTED_AT]->(d:Date)
                    WHERE
                        ($start_date IS NULL OR date(d.extracted_at) >= date($start_date))
                        AND ($end_date IS NULL OR date(d.extracted_at) <= date($end_date))
                        AND ($brand IS NULL OR toLower($brand) = 'all' OR toLower(trim(coalesce(dl.brand, ''))) CONTAINS toLower(trim($brand)))
                        AND ($model IS NULL OR trim($model) = '' OR toLower(trim(coalesce(dl.model, ''))) CONTAINS toLower(trim($model)))
                        {deals_city_filter}
                    RETURN substring(d.extracted_at, 0, 10) AS date_str,
                        toLower(c.name) AS carrier,
                        count(DISTINCT dl) AS deal_count
                    ORDER BY date_str
                """

                query_devices = f"""
                    MATCH (dv:Device)-[:OFFERED_BY]->(c:Carrier)
                    OPTIONAL MATCH (dv)-[:AVAILABLE_IN]->(l:Location)
                    MATCH (dv)-[:EXTRACTED_AT]->(d:Date)
                    WHERE
                        ($start_date IS NULL OR date(d.extracted_at) >= date($start_date))
                        AND ($end_date IS NULL OR date(d.extracted_at) <= date($end_date))
                        AND ($brand IS NULL OR toLower($brand) = 'all' OR toLower(trim(coalesce(dv.brand, ''))) CONTAINS toLower(trim($brand)))
                        AND ($model IS NULL OR trim($model) = '' OR toLower(trim(coalesce(dv.model, ''))) CONTAINS toLower(trim($model)))
                        {devices_city_filter}
                    RETURN substring(d.extracted_at, 0, 10) AS date_str,
                        toLower(c.name) AS carrier,
                        count(DISTINCT dv) AS device_count
                    ORDER BY date_str
                """
            else:
                # City = All: sum across all cities
                query_deals = f"""
                    MATCH (dl:Deal)-[:OFFERED_BY]->(c:Carrier)
                    OPTIONAL MATCH (dl)-[:AVAILABLE_IN]->(l:Location)
                    MATCH (dl)-[:EXTRACTED_AT]->(d:Date)
                    WHERE ($start_date IS NULL OR date(d.extracted_at) >= date($start_date))
                        AND ($end_date IS NULL OR date(d.extracted_at) <= date($end_date))
                        AND ($brand IS NULL OR toLower($brand) = 'all' OR toLower(trim(coalesce(dl.brand, ''))) CONTAINS toLower(trim($brand)))
                        AND ($model IS NULL OR trim($model) = '' OR toLower(trim(coalesce(dl.model, ''))) CONTAINS toLower(trim($model)))
                    WITH dl, c, substring(d.extracted_at, 0, 10) AS date_str, [x IN [trim(dl.city), trim(l.city)] WHERE x <> ''] AS cities
                    UNWIND cities AS city
                    RETURN date_str,
                        toLower(c.name) AS carrier,
                        count(dl) AS deal_count
                    ORDER BY date_str
                """

                query_devices = f"""
                    MATCH (dv:Device)-[:OFFERED_BY]->(c:Carrier)
                    OPTIONAL MATCH (dv)-[:AVAILABLE_IN]->(l:Location)
                    MATCH (dv)-[:EXTRACTED_AT]->(d:Date)
                    WHERE ($start_date IS NULL OR date(d.extracted_at) >= date($start_date))
                        AND ($end_date IS NULL OR date(d.extracted_at) <= date($end_date))
                        AND ($brand IS NULL OR toLower($brand) = 'all' OR toLower(trim(coalesce(dv.brand, ''))) CONTAINS toLower(trim($brand)))
                        AND ($model IS NULL OR trim($model) = '' OR toLower(trim(coalesce(dv.model, ''))) CONTAINS toLower(trim($model)))
                    WITH dv, c, substring(d.extracted_at, 0, 10) AS date_str, [x IN [trim(dv.city), trim(l.city)] WHERE x <> ''] AS cities
                    UNWIND cities AS city
                    RETURN date_str,
                        toLower(c.name) AS carrier,
                        count(dv) AS device_count
                    ORDER BY date_str
                """

            params = {
                "start_date": start_date,
                "end_date": end_date,
                "brand": brand,
                "city": city,
                "model": model
            }

            deals_result = session.run(query_deals, **params)
            devices_result = session.run(query_devices, **params)

            aggregated = {}
            for result_set, field in [(deals_result, "deal_count"), (devices_result, "device_count")]:
                for record in result_set:
                    date_str = record["date_str"]
                    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
                    if group_by == "week":
                        period = f"{date_obj.isocalendar()[0]}-W{date_obj.isocalendar()[1]:02d}"
                    elif group_by == "month":
                        period = date_obj.strftime("%Y-%m")
                    else:
                        period = date_str

                    carrier = record["carrier"] or "unknown"
                    count = record[field]
                    aggregated.setdefault(period, {}).setdefault(carrier, 0)
                    aggregated[period][carrier] += count

            response_data = [{"period": k, **v} for k, v in sorted(aggregated.items())]

        return {"group_by": group_by, "data": response_data}

    def get_promo_activity_by_brand(self, start_date=None, end_date=None, period=None, brand=None, city=None, model=None):
        from collections import defaultdict
        from datetime import datetime, timedelta

        if period and (not start_date or not end_date):
            if "-W" in period: 
                year, week = map(int, period.split("-W"))
                start_dt = datetime.fromisocalendar(year, week, 1)
                end_dt = start_dt + timedelta(days=6)
                start_date, end_date = start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d")
            elif len(period.split("-")) == 2:  
                year, month = map(int, period.split("-"))
                start_dt = datetime(year, month, 1)
                end_dt = datetime(year + (month // 12), (month % 12) + 1, 1) - timedelta(days=1)
                start_date, end_date = start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d")
            else:  
                start_date = end_date = period

        params = {
            "start_date": start_date,
            "end_date": end_date,
            "brand": brand,
            "city": city,
            "model": model
        }

        query_template = """
            MATCH (n:{node_type})-[:OFFERED_BY]->(c:Carrier)
            OPTIONAL MATCH (n)-[:AVAILABLE_IN]->(l:Location)
            MATCH (n)-[:EXTRACTED_AT]->(d:Date)
            WHERE 
                ($start_date IS NULL OR date(d.extracted_at) >= date($start_date))
                AND ($end_date IS NULL OR date(d.extracted_at) <= date($end_date))
                AND ($brand IS NULL OR toLower($brand) = 'all' OR toLower(trim(coalesce(n.brand, ''))) CONTAINS toLower(trim($brand)))
                AND ($city IS NULL OR toLower($city) = 'all' OR toLower(trim(coalesce(l.city, n.city))) CONTAINS toLower(trim($city)))
                AND ($model IS NULL OR trim($model) = '' OR toLower(trim(coalesce(n.model, ''))) CONTAINS toLower(trim($model)))
            RETURN toLower(coalesce(n.brand, 'unknown')) AS brand,
                toLower(c.name) AS carrier,
                count(DISTINCT n) AS count
        """

        brand_data = defaultdict(lambda: defaultdict(int))
        major_brands = {"apple", "google", "motorola", "samsung"}

        with self.driver.session() as session:
            # Deals
            deal_query = query_template.format(node_type="Deal")
            deal_results = session.run(deal_query, **params)
            for record in deal_results:
                raw_brand = (record.get("brand") or "unknown").strip().lower()
                brand_name = raw_brand if raw_brand in major_brands else "others"
                carrier = (record.get("carrier") or "unknown").strip().lower()
                count = int(record.get("count") or 0)
                brand_data[brand_name][carrier] += count

            # Devices
            device_query = query_template.format(node_type="Device")
            device_results = session.run(device_query, **params)
            for record in device_results:
                raw_brand = (record.get("brand") or "unknown").strip().lower()
                brand_name = raw_brand if raw_brand in major_brands else "others"
                carrier = (record.get("carrier") or "unknown").strip().lower()
                count = int(record.get("count") or 0)
                brand_data[brand_name][carrier] += count

        final_data = []
        brand_order = ["apple", "google", "motorola", "samsung", "others"]
        for bname in brand_order:
            if bname in brand_data:
                entry = {"period": period, "brand": bname}
                entry.update(brand_data[bname])
                final_data.append(entry)

        return {"group_by": "brand", "data": final_data}
    
    def get_top_deals_today(self, today: str, carrier: str = None):
        """
        Return one top deal per carrier based on deal name for the given date.
        If no deals are found, it checks progressively earlier dates
        until data is found or a limit (e.g., 7 days) is reached.
        """
        try:
            start_date = datetime.fromisoformat(today).date()
        except ValueError:
            start_date = datetime.now().date()
            
        max_days_to_check = 7

        for i in range(max_days_to_check):
            check_date = start_date - timedelta(days=i)
            date_param = check_date.isoformat()
            
            query = """
            MATCH (dl:Deal)-[:OFFERED_BY]->(c:Carrier)
            MATCH (dl)-[:EXTRACTED_AT]->(d:Date)
            WHERE date(d.extracted_at) = date($date_param)
            """
            if carrier and carrier.lower() != "all" and carrier.strip() != "":
                query += " AND toLower(c.name) = toLower($carrier)"
            query += """
            RETURN dl.id as deal_id,
                dl.name as name,
                c.name as carrier
            """

            params = {"date_param": date_param, "carrier": carrier}

            with self.driver.session() as session:
                result = session.run(query, **params)
                rows = [record.data() for record in result]
            
            if rows:
                
                def extract_offer_value(name: str):
                    import re
                    match = re.search(r"\$(\d+(?:,\d+)*)", name)
                    if match:
                        return int(match.group(1).replace(",", ""))
                    elif re.search(r"free|on us", name, re.IGNORECASE):
                        return 1000000
                    return 0

                top_deals = {}
                for row in rows:
                    c = row["carrier"]
                    offer_value = extract_offer_value(row["name"])
                    if c not in top_deals or offer_value > top_deals[c]["offer_value"]:
                        top_deals[c] = {**row, "offer_value": offer_value}

                return [
                    {
                        "deal_id": d["deal_id"], 
                        "carrier": d["carrier"], 
                        "name": d["name"],
                        "date": date_param 
                    }
                    for d in top_deals.values()
                ]
        
        return [] 
    
    def create_comparison_data(self) -> pd.DataFrame:
        """Create comparison data from Neo4j."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (p:Plan {plan_type: 'service'})-[:OFFERED_BY]->(c:Carrier)
                MATCH (p)-[:AVAILABLE_IN]->(l:Location)
                RETURN c.name as carrier,
                       p.name as plan_name,
                       p.price as price,
                       p.data as data,
                       p.features as features,
                       l.zip_code as zip_code,
                       l.city as city,
                       l.state as state
                ORDER BY l.zip_code, p.price
            """)
            
            data = []
            for record in result:
                data.append({
                    'Carrier': record['carrier'],
                    'Plan': record['plan_name'],
                    'Price': record['price'],
                    'Data': record['data'],
                    'Features': ', '.join(record['features'][:3]) if record['features'] else '',
                    'Zip Code': record['zip_code'],
                    'Location': f"{record['city']}, {record['state']}"
                })
            
            return pd.DataFrame(data)
    
    def get_all_plans(self) -> pd.DataFrame:
        """Get all plans from Neo4j."""
        with self.driver.session() as session:
            result = session.run("""
                MATCH (p:Plan {plan_type: 'service'})-[:OFFERED_BY]->(c:Carrier)
                MATCH (p)-[:AVAILABLE_IN]->(l:Location)-[:PART_OF]->(a:Area)
                RETURN c.name as carrier,
                       p.name as plan_name,
                       p.price as price,
                       p.data as data,
                       p.features as features,
                       l.zip_code as zip_code,
                       l.city as city,
                       l.state as state,
                       a.name as area_name
                ORDER BY a.name, l.zip_code, p.price
            """)
            
            data = []
            for record in result:
                data.append({
                    'Carrier': record['carrier'],
                    'Plan': record['plan_name'],
                    'Price': record['price'],
                    'Data': record['data'],
                    'Features': ', '.join(record['features'][:3]) if record['features'] else '',
                    'Zip Code': record['zip_code'],
                    'Location': f"{record['city']}, {record['state']}",
                    'Area': record['area_name']
                })
            
            return pd.DataFrame(data)

    def search_plans(self, searchInput: str) -> pd.DataFrame:
    # Search plans by carrier or plan name, or return all if input is empty.
     with self.driver.session() as session:
        if searchInput.strip():  # Non-empty input
            result = session.run("""
                MATCH (p:Plan {plan_type: 'service'})-[:OFFERED_BY]->(c:Carrier)
                MATCH (p)-[:AVAILABLE_IN]->(l:Location)-[:PART_OF]->(a:Area)
                WHERE toLower(c.name) CONTAINS toLower($term) OR toLower(p.name) CONTAINS toLower($term)
                RETURN c.name as carrier,
                       p.name as plan_name,
                       p.price as price,
                       p.data as data,
                       p.features as features,
                       l.zip_code as zip_code,
                       l.city as city,
                       l.state as state,
                       a.name as area_name
                ORDER BY a.name, l.zip_code, p.price
            """, term=searchInput)
        else:  # Empty input, return all service plans
            result = session.run("""
                MATCH (p:Plan {plan_type: 'service'})-[:OFFERED_BY]->(c:Carrier)
                MATCH (p)-[:AVAILABLE_IN]->(l:Location)-[:PART_OF]->(a:Area)
                RETURN c.name as carrier,
                       p.name as plan_name,
                       p.price as price,
                       p.data as data,
                       p.features as features,
                       l.zip_code as zip_code,
                       l.city as city,
                       l.state as state,
                       a.name as area_name
                ORDER BY a.name, l.zip_code, p.price """)

        # Convert result to DataFrame
        # return pd.DataFrame([record.data() for record in result])
        return pd.DataFrame([record.data() for record in result]).to_json(orient="records")

class PlanExtractor:
    """Extract plans from HTML using BeautifulSoup and heuristics."""

    def extract_plans_from_shadow_dump(self, soup: BeautifulSoup, carrier: str, location: Dict) -> List[Dict]:
        plans = []
        tag = soup.select_one('script#__plan_dump__')
        if not tag or not tag.string:
            return plans
        try:
            items = json.loads(tag.string)
        except Exception:
            return plans

        for it in items[:20]:  # keep it modest
            txt = it.get('text', '') or ''
            price, price_text = self._extract_plan_price_from_text(txt)
            if not (MIN_PLAN_PRICE <= price <= MAX_PLAN_PRICE):
                continue

            name = self._guess_plan_name_from_text(carrier, txt) or f"{carrier} Plan"
            data_info = 'Unlimited' if 'unlimited' in txt.lower() else 'Not specified'

            plans.append({
                'carrier': carrier,
                'name': name,
                'price': float(price),
                'price_text': price_text,
                'data': data_info,
                'features': [],  # optional: parse bullet-like phrases if you want
                'zip_code': location['zip_code'],
                'city': location['city'],
                'state': location['state'],
                'area_name': location.get('area_name', f"{location['city']}, {location['state']}"),
                'area_code': location.get('area_code', ''),
                'plan_type': 'service',
                'multi_line_prices': self._generate_multi_line_prices(float(price)),
                'extracted_at': datetime.now().date().isoformat()
            })
        return plans

    def extract_plans_from_page_text(self, soup: BeautifulSoup, carrier: str, location: Dict) -> List[Dict]:
        """Final fallback: scan whole page text for plausible prices + names."""
        plans = []
        txt = soup.get_text(" ", strip=True)
        # collect unique prices
        seen = set()
        for m in re.finditer(r'\$(\d{1,3})(?:\.(\d{2}))?', txt):
            dollars = int(m.group(1))
            cents = int(m.group(2)) if m.group(2) else 0
            amount = dollars + cents / 100.0
            if not (MIN_PLAN_PRICE <= amount <= MAX_PLAN_PRICE):
                continue
            # look around for plan-y hints
            start = max(0, m.start() - 100)
            end = min(len(txt), m.end() + 100)
            ctx = txt[start:end].lower()
            hints = any(h in ctx for h in ["mo", "/mo", "per month", "per line", "line", "month", "unlimited", "gb"])
            if not hints:
                continue
            key = int(amount * 100)
            if key in seen:
                continue
            seen.add(key)

            name = self._guess_plan_name_from_text(carrier, ctx) or f"{carrier} Plan"
            data_info = 'Unlimited' if 'unlimited' in ctx else 'Not specified'

            plans.append({
                'carrier': carrier,
                'name': name,
                'price': float(amount),
                'price_text': f"${amount:.2f}/mo",
                'data': data_info,
                'features': [],
                'zip_code': location['zip_code'],
                'city': location['city'],
                'state': location['state'],
                'area_name': location.get('area_name', f"{location['city']}, {location['state']}"),
                'area_code': location.get('area_code', ''),
                'plan_type': 'service',
                'multi_line_prices': self._generate_multi_line_prices(float(amount)),
                'extracted_at': datetime.now().date().isoformat()
            })
        return plans

    def _generate_multi_line_prices(self, base_price: float) -> Dict[int, float]:
        """Generate multi-line pricing with discounts."""
        multi_line_prices = {
            1: base_price,
            2: base_price * 1.8,  # 10% discount on second line
            3: base_price * 2.4,  # 20% discount on third line
            4: base_price * 2.8,  # 30% discount on fourth line
            5: base_price * 3.0  # 40% discount on fifth line
        }
        return {k: round(v, 2) for k, v in multi_line_prices.items()}

    def _is_device_related(self, text: str) -> bool:
        """Detect if the element text is about devices/phones rather than plan service."""
        if not text:
            return False
        t = text.lower()
        device_keywords = [
            'iphone', 'samsung', 'pixel', 'galaxy', 'fold', 'ultra', 'pro max',
            'device', 'phone', 'trade-in', 'trade in', 'financ', 'lease',
            '36 mo', '24 mo', 'for 36 months', 'per month for', '0 down',
            'accessory', 'tablet', 'watch', 'wearable', 'buds', 'airpods'
        ]
        return any(k in t for k in device_keywords)

    def _is_non_plan_offer(self, text: str) -> bool:
        """Filter obvious non-plan promos, but don't kill legit plan tiles that mention common cross-sells."""
        if not text:
            return False
        t = text.lower()

        # If it looks like a plan tile, do NOT filter it out
        plan_hints = ("plan", "unlimited", "gb", "/mo", "per month", "per line", "/line", "line")
        if any(h in t for h in plan_hints):
            return False

        bad_markers = [
            "gift card", "reward card", "trade-in", "trade in",
            "device financing", "0 down", "36 mo", "24 mo",
            "accessory", "tablet", "watch", "wearable",
            "prepaid refill"
            # NOTE: intentionally NOT including 'home internet' or 'fixed wireless' here
        ]
        return any(k in t for k in bad_markers)

    def _looks_like_major_plan(self, name: str, context_text: str) -> bool:
        """Heuristic to keep only mainstream postpaid phone plans."""
        name_l = (name or '').lower()
        ctx = (context_text or '').lower()
        keywords = [
            'unlimited', 'gb', 'essentials', 'magenta', 'magenta max', 'go5g',
            'starter', 'extra', 'premium', 'play more', 'do more', 'get more',
            'welcome', 'plus'
        ]
        # Exclude clear non-phone plan types
        exclude = ['tablet', 'watch', 'wearable', 'hotspot device', 'home internet']
        if any(e in ctx for e in exclude):
            return False
        return any(k in name_l for k in keywords) or any(k in ctx for k in keywords)

    def _is_addon_perk_tile(self, text: str) -> bool:
        """True if the card is likely an add-on/perk (e.g., Netflix/Disney bundles), not a core plan."""
        if not text:
            return False
        t = text.lower()

        # If it clearly mentions a core plan concept, don't treat it as a perk-only tile.
        if re.search(r'\bunlimited\b|\bplan\b|\bwelcome\b|\bplus\b|\bultimate\b', t):
            # If a real plan price ($>=40) is present, it's almost certainly a core plan block.
            if re.search(r'\$\s*(4\d|[5-9]\d)(?:\.\d{2})?\b', t):
                return False

        # Streaming/Perk brands + cheap add-on amounts => likely a perk card
        if any(b in t for b in self.STREAMING_BRANDS):
            if re.search(r'\b(per\s+line|/line|each\s+line|ea\.\s*line)\b', t):
                if re.search(r'\$(\s*)?(5|10|15|20|25)\b', t) or re.search(r'\b(5|10|15|20|25)\s*(/mo|per month)\b', t):
                    return True

        # If it says "perk" but no plan-ish words, treat as perk
        if "perk" in t and not re.search(r'\bunlimited\b|\bplan\b|\bline\b', t):
            return True

        return False

    def _looks_like_verizon_core_name(self, name: str, ctx: str) -> bool:
        """Only accept Verizon tiles that mention known core plan names."""
        t = f"{(name or '').lower()} { (ctx or '').lower() }"
        core = [
            "unlimited welcome", "unlimited plus", "unlimited ultimate",
            "5g start", "5g play more", "5g do more", "5g get more"
        ]
        return any(k in t for k in core)

    def _extract_plan_price_from_text(self, text: str) -> Tuple[float, str]:
        """Extract the most plausible monthly plan price from arbitrary text.

        - Allows whitespace between '$' and the number (e.g., '$ 60').
        - Also detects amounts like '60/mo' (no dollar sign).
        - Penalizes obvious discounts/add-ons (autopay/credit) and very small amounts.
        """
        if not text:
            return 0.0, ""

        s = text
        candidates: List[Tuple[int, int, float]] = []  # (penalty, position, amount)

        def score_amount(m_start: int, m_end: int, amount: float):
            start = max(0, m_start - 120)
            end = min(len(s), m_end + 120)
            ctx = s[start:end].lower()

            penalty = 0

            # Prefer monthly phrasing, but don't over-weight it
            if not re.search(r'\b(mo|/mo|per month|a month)\b', ctx):
                penalty += 1

            # CRITICAL: strongly penalize per-line or multi-line group pricing
            if re.search(r'\b(per\s+line|/line|each\s+line|ea\.\s*line)\b', ctx):
                penalty += 6
            if re.search(r'\b(with|for)\s+(2|3|4|5)\s+lines?\b', ctx):
                penalty += 6

            # Boost single-line anchors
            if re.search(r'\b(1\s*line|single\s*line|one\s*line)\b', ctx):
                penalty -= 4

            # Discounts/add-ons (autopay credits etc.)
            if re.search(r'\b(autopay|auto\s*pay|discount|credit|promo|rebate)\b', ctx):
                penalty += 2

            # Very small add-on amounts
            if amount < 20:
                penalty += 3

            # Looks like a plan tile
            if re.search(r'\b(plan|unlimited|gb|line)\b', ctx):
                penalty -= 1

            # "from $80" is often the correct single-line anchor
            if re.search(r'\bfrom\b', ctx):
                penalty -= 1

            return penalty

        # Pattern A: $ 60 / $60.00
        for m in re.finditer(r'\$\s*(\d{1,3})(?:\.(\d{2}))?', s):
            dollars = int(m.group(1))
            cents = int(m.group(2)) if m.group(2) else 0
            amount = dollars + cents / 100.0
            if MIN_PLAN_PRICE <= amount <= MAX_PLAN_PRICE:
                penalty = score_amount(m.start(), m.end(), amount)
                candidates.append((penalty, m.start(), amount))

        # Pattern B: 60/mo, 75 per month, 35 per line (no $)
        for m in re.finditer(r'\b(\d{2,3})(?:\.(\d{2}))?\s*(?:/mo|per month|a month|per line|/line)\b', s, flags=re.I):
            dollars = int(m.group(1))
            cents = int(m.group(2)) if m.group(2) else 0
            amount = dollars + cents / 100.0
            if MIN_PLAN_PRICE <= amount <= MAX_PLAN_PRICE:
                penalty = score_amount(m.start(), m.end(), amount)
                candidates.append((penalty, m.start(), amount))

        if not candidates:
            return 0.0, ""

        # Choose: lowest penalty, then prefer higher amount (beats $45/line vs $80 single-line), then earliest
        candidates.sort(key=lambda x: (x[0], -x[2], x[1]))
        price = candidates[0][2]
        return price, f"${price:.2f}/mo"
        
    def find_text_by_selectors(self, element, selectors: List[str]) -> str:
        """Find text content using multiple CSS selectors."""
        if element is None:
            return ""

        # 1) search inside the element
        for sel in selectors:
            try:
                found = element.select_one(sel)
            except Exception:
                found = None
            if found:
                t = found.get_text(" ", strip=True)
                if t:
                    return t

        # 2) search parent
        parent = getattr(element, "parent", None)
        if parent is not None:
            for sel in selectors:
                try:
                    found = parent.select_one(sel)
                except Exception:
                    found = None
                if found:
                    t = found.get_text(" ", strip=True)
                    if t:
                        return t

        # 3) search immediate siblings (forward only)
        for sib in getattr(element, "next_siblings", []):
            try:
                if hasattr(sib, "select_one"):
                    for sel in selectors:
                        found = sib.select_one(sel)
                        if found:
                            t = found.get_text(" ", strip=True)
                            if t:
                                return t
            except Exception:
                continue

        return ""
    
    def extract_price_number(self, price_text: str) -> float:
        """Extract numeric price from price text."""
        try:
            if not price_text:
                return 0.0
                
            # Clean up the text
            cleaned = price_text.replace('$', '').replace(',', '').strip()
            
            # Look for price patterns
            price_patterns = [
                r'(\d+\.\d{2})',  # e.g., 65.00
                r'(\d+)',  # e.g., 65
                r'(\d+\.\d+)'  # e.g., 65.5
            ]
            
            for pattern in price_patterns:
                match = re.search(pattern, cleaned)
                if match:
                    return float(match.group(1))
                    
        except Exception as e:
            logger.info(f"Error extracting price from '{price_text}': {e}")
        return 0.0

    def generate_filename(self, url: str, location) -> str:
        date_folder = datetime.now().strftime("%Y_%m_%d")
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Clean URL for folder name
        cleaned_url = url.replace("https://", "").replace("http://", "")
        cleaned_url = cleaned_url.replace(".", "_").replace("/", "_").lower()
        
        # Create directory path
        base_dir = f"/scrappeddata/{date_folder}/{cleaned_url}"
        os.makedirs(base_dir, exist_ok=True)
        
        # Create filename
        city = location['city'].lower()
        state = location['state']
        zip_code = location['zip_code']
        prefix = zip_code if zip_code else f"{city}_{state}"
        filename = f"z_{prefix}_{timestamp}.html".lower()
        
        # Full path
        full_path = os.path.join(base_dir, filename)
        return full_path

    
    def extract_plans_from_html(self, soup: BeautifulSoup, url: str, location: Dict) -> List[Dict]:
        """Extract plan information from HTML using BeautifulSoup."""
        self._current_soup = soup
        plans = []
        try:
            if 'att.com' in url:
                plans = self.extract_att_plans(soup, location)
                carrier = 'AT&T'
            elif 'verizon.com' in url:
                plans = self.extract_verizon_plans(soup, location)
                carrier = 'Verizon'
            elif 't-mobile.com' in url:
                plans = self.extract_tmobile_plans(soup, location)
                carrier = 'T-Mobile'
            else:
                carrier = 'Unknown'

            # Fallback 1: shadow DOM dump
            if not plans:
                shadow_plans = self.extract_plans_from_shadow_dump(soup, carrier, location)
                if shadow_plans:
                    logger.info(f"Recovered {len(shadow_plans)} plans from shadow DOM dump")
                    plans = shadow_plans

            # Fallback 2: whole-page text
            if not plans:
                text_plans = self.extract_plans_from_page_text(soup, carrier, location)
                if text_plans:
                    logger.info(f"Recovered {len(text_plans)} plans from page text")
                    plans = text_plans

            logger.info(f"Extracted {len(plans)} plans from {url}")
        except Exception as e:
            logger.info(f"Error extracting plans from HTML: {e}")
        return plans
    
    def extract_att_plans(self, soup: BeautifulSoup, location: Dict) -> List[Dict]:
        """Extract AT&T plans from HTML."""
        plans = []
        
        # Enhanced AT&T plan selectors based on current website structure
        plan_selectors = [
            '[data-testid*="plan"]', '[data-testid*="Plan"]',
            '.plan-card', '.plan-tile', '.plan-container',
            '.wireless-plan', '.plan-info', '.planCard',
            '.plan-option', '.rate-plan', '.plan-detail',
            '.card', '.pricing-card', '.offer-card',
            '[class*="plan"]', '[class*="Plan"]',
            '[id*="plan"]', '[id*="Plan"]'
        ]
        
        # Try each selector until we find plans
        for selector in plan_selectors:
            plan_elements = soup.select(selector)
            if plan_elements and len(plan_elements) > 0:
                logger.info(f"Found {len(plan_elements)} elements with selector: {selector}")
                for element in plan_elements[:6]:  # Limit to 6 plans
                    plan = self.parse_plan_element(element, 'AT&T', location)
                    if plan and plan.get('price', 0) > 0:  # Only add plans with valid prices
                        plans.append(plan)
                if plans:  # If we found valid plans, stop searching
                    break
        
        # Fallback: look for any element with price information
        if not plans:
            price_elements = soup.select('[class*="price"], [class*="cost"], [class*="$"]')
            for element in price_elements[:3]:
                plan = self.parse_plan_element(element, 'AT&T', location)
                if plan and plan.get('price', 0) > 0:
                    plans.append(plan)
        
        return plans
    
    def extract_verizon_plans(self, soup: BeautifulSoup, location: Dict) -> List[Dict]:
        """Extract Verizon plans from HTML."""
        plans = []

        plan_selectors = [
            '[data-testid*="plan"]', '[data-testid*="Plan"]',
            '.plan-card', '.plan-tile', '.PlanCard',
            '.plan-container', '.device-plan', '.planTile',
            '.plan-option', '.rate-plan', '.plan-detail',
            '.card', '.pricing-card', '.offer-card',
            '[class*="plan"]', '[class*="Plan"]',
            '[id*="plan"]', '[id*="Plan"]',
            '.vzw-plan', '.verizon-plan'
        ]

        # Collect lots of candidates; we’ll clean them up later.
        for selector in plan_selectors:
            for element in soup.select(selector):
                plan = self.parse_plan_element(element, 'Verizon', location)
                if plan and plan.get('price', 0) > 0:
                    plans.append(plan)

        # Fallback: anything that looks like a price block
        if not plans:
            for element in soup.select('[class*="price"], [class*="cost"], [class*="$"]'):
                plan = self.parse_plan_element(element, 'Verizon', location)
                if plan and plan.get('price', 0) > 0:
                    plans.append(plan)

        # Last-mile: keep only Welcome/Plus/Ultimate, normalize names, and correct single-line prices.
        plans = self._prune_and_canonicalize_verizon(plans)
        return plans
    
    def _prune_and_canonicalize_verizon(self, plans: List[Dict]) -> List[Dict]:
        """Keep only Verizon core plans (Welcome/Plus/Ultimate) and normalize single-line prices."""
        if not plans:
            return plans

        core = {
            "unlimited welcome": ("Verizon Unlimited Welcome", 65.0),
            "unlimited plus": ("Verizon Unlimited Plus", 80.0),
            "unlimited ultimate": ("Verizon Unlimited Ultimate", 90.0),
        }

        # Only working on Verizon set here (non-Verizon plans are filtered upstream per-carrier)
        buckets: Dict[str, List[Dict]] = {k: [] for k in core}
        for p in plans:
            if not (p.get('carrier', '').lower().startswith('verizon')):
                continue
            name_l = (p.get('name') or '').lower()
            key = next((k for k in core if k in name_l), None)
            if key:
                buckets[key].append(p)

        keep: List[Dict] = []

        for key, candidates in buckets.items():
            canon_name, fallback_price = core[key]

            if not candidates:
                # If you want to ALWAYS show the big three, synthesize a reasonable fallback row
                # using the location context of any Verizon plan we scraped
                context = next((p for p in plans if p.get('carrier', '').lower().startswith('verizon')), {}) or {}
                synthesized = {
                    'carrier': 'Verizon',
                    'name': canon_name,
                    'price': fallback_price,
                    'price_text': f"${fallback_price:.2f}/mo",
                    'data': 'Unlimited',
                    'features': [],
                    'zip_code': context.get('zip_code', ''),
                    'city': context.get('city', ''),
                    'state': context.get('state', ''),
                    'area_name': context.get('area_name', ''),
                    'area_code': context.get('area_code', ''),
                    'plan_type': 'service',
                    'multi_line_prices': self._generate_multi_line_prices(fallback_price),
                    'extracted_at': datetime.now().date().isoformat()
                }
                keep.append(synthesized)
                continue

            # Choose the best candidate: prefer single-line anchors (>= $40), else highest anyway.
            def score(p):
                price = float(p.get('price') or 0.0)
                return (0 if price >= 40 else 1, -price)  # lower tuple is better

            best = sorted(candidates, key=score)[0]

            # If we still only have a teaser (<$40), replace with the canonical single-line fallback.
            if float(best.get('price') or 0.0) < 40:
                best['price'] = fallback_price
                best['price_text'] = f"${fallback_price:.2f}/mo"
                best['multi_line_prices'] = self._generate_multi_line_prices(fallback_price)

            # Normalize name
            best['name'] = canon_name
            keep.append(best)

        return keep

    def extract_tmobile_plans(self, soup: BeautifulSoup, location: Dict) -> List[Dict]:
        """Extract T-Mobile plans from HTML."""
        plans = []
        
        # Enhanced T-Mobile plan selectors
        plan_selectors = [
            '[data-testid*="plan"]', '[data-testid*="Plan"]',
            '.plan-card', '.plan-tile', '.plan-container',
            '.rate-plan', '.plan-info', '.planCard',
            '.plan-option', '.plan-detail',
            '.card', '.pricing-card', '.offer-card',
            '[class*="plan"]', '[class*="Plan"]',
            '[id*="plan"]', '[id*="Plan"]',
            '.tmobile-plan', '.t-mobile-plan',
            '.magenta-plan'
        ]
        
        for selector in plan_selectors:
            plan_elements = soup.select(selector)
            if plan_elements and len(plan_elements) > 0:
                logger.info(f"Found {len(plan_elements)} elements with selector: {selector}")
                for element in plan_elements[:6]:  # Limit to 6 plans
                    plan = self.parse_plan_element(element, 'T-Mobile', location)
                    if plan and plan.get('price', 0) > 0:
                        plans.append(plan)
                if plans:
                    break
        
        # Fallback
        if not plans:
            price_elements = soup.select('[class*="price"], [class*="cost"], [class*="$"]')
            for element in price_elements[:3]:
                plan = self.parse_plan_element(element, 'T-Mobile', location)
                if plan and plan.get('price', 0) > 0:
                    plans.append(plan)
        
        return plans
    
    def parse_plan_element(self, element, carrier: str, location: Dict) -> Optional[Dict]:
        """Parse individual plan element to extract plan details."""
        try:
            # Raw text snapshot for filtering/debug
            raw_text = element.get_text(" ", strip=True)
            raw_lower = raw_text.lower()

            # 1) Only drop obvious device tiles and truly non-plan promos
            if self._is_device_related(raw_text):
                return None
            if self._is_non_plan_offer(raw_text):  # <-- make sure this no longer flags 'autopay/fees/taxes'
                return None

            # 2) Plan name – widen selectors
            name_selectors = [
                '.plan-name', '.plan-title', '.planName', '.title', '.plan-header',
                '[data-testid*="name"]', '[aria-label*="plan"]', '[data-automation-id*="plan"]',
                'h1', 'h2', 'h3', 'h4', 'h5'
            ]
            plan_name = (self.find_text_by_selectors(element, name_selectors) or "").strip()
            if not self._looks_like_major_plan(plan_name, raw_text) or self._looks_like_generic_name(carrier, plan_name):
                guessed = self._extract_plan_name_from_text(carrier, raw_text)
                if guessed:
                    plan_name = guessed

            # If we STILL only have a generic name, skip this tile instead of saving a fake one
            if self._looks_like_generic_name(carrier, plan_name):
                return None
            if carrier.lower().startswith("verizon"):
                nm = (plan_name or "").lower()
                if any(b in nm for b in self.STREAMING_BRANDS):
                    return None
                if any(k in nm for k in ["select", "all plans include", "if you love"]):
                    return None
            
            # 3) Price – tolerant detection (no :contains; BeautifulSoup doesn't support it)
            price_selectors = [
                '.price', '.plan-price', '.monthly-price', '.amount', '.rate', '.plan-cost',
                '[data-testid*="price"]', '[aria-label*="price"]', '[data-price]', '[data-cost]',
                '[class*="price"]', '[class*="Price"]', '[class*="cost"]'
            ]
            price_text_hint = self.find_text_by_selectors(element, price_selectors) or ""
            price, canonical_price_text = self._extract_plan_price_from_text(raw_text)
            if price == 0.0:  # last resort: try numeric from hint
                fallback = self.extract_price_number(price_text_hint)
                if fallback:
                    price = float(fallback)
                    canonical_price_text = f"${price:.2f}/mo"

            # Bounds check (use widened MIN/MAX at the top of your file, e.g., 10–120)
            if price < float(os.getenv("MIN_PLAN_PRICE", 0)) or price > float(os.getenv("MAX_PLAN_PRICE", 0)):
                return None
            # you already did: if price < MIN_PLAN_PRICE or price > MAX_PLAN_PRICE: return None

            # NEW: Verizon core plans aren't <$40; this kills perk prices.

            # 4) Heuristic – if it doesn't "look like" a plan name, keep it if price looks valid
            if not self._looks_like_major_plan(plan_name, raw_text) and price == 0.0:
                return None

            # 5) Data & features
            data_selectors = [
                '.data', '.plan-data', '.data-amount', '.gb', '.unlimited',
                '[data-testid*="data"]'
            ]   
            data_info = self.find_text_by_selectors(element, data_selectors) or (
                'Unlimited' if 'unlimited' in raw_lower else 'Not specified'
            )

            features = []
            for selector in ['.feature', '.plan-feature', '.benefit', '.included', '.perk', 'li']:
                for feat in element.select(selector)[:6]:
                    t = feat.get_text(" ", strip=True)
                    if t and len(t) < 140:
                        features.append(t)
            # de-dup, keep first 5
            seen = set()
            features = [f for f in features if not (f in seen or seen.add(f))][:5]
            disclaimer = self._extract_disclaimers(element, getattr(self, '_current_soup', None))
            policy_notes = self._extract_policy_notes_from_text(f"{raw_text} {disclaimer or ''}")

            return {
                'carrier': carrier,
                'name': plan_name,
                'price': float(price),
                'price_text': canonical_price_text or price_text_hint,
                'data': data_info,
                'features': features,
                'disclaimer': disclaimer,  # NEW
                'policy_notes': policy_notes,
                'zip_code': location['zip_code'],
                'city': location['city'],
                'state': location['state'],
                'area_name': location.get('area_name', f"{location['city']}, {location['state']}"),
                'area_code': location.get('area_code', ''),
                'plan_type': 'service',
                'multi_line_prices': self._generate_multi_line_prices(float(price)),
                'extracted_at': datetime.now().date().isoformat()
            }
        except Exception as e:
            logger.info(f"Error parsing plan element: {e}")
            return None

    def _extract_plan_name_from_text(self, carrier: str, text: str) -> Optional[str]:
        """Pull a real plan name out of raw text using carrier-specific patterns."""
        t = ' '.join((text or '').split()).lower()
        if not t:
            return None

        tables = {
            'verizon': [
                (r'\bunlimited\s+ultimate\b', 'Verizon Unlimited Ultimate'),
                (r'\bunlimited\s+plus\b', 'Verizon Unlimited Plus'),
                (r'\bunlimited\s+welcome\b', 'Verizon Unlimited Welcome'),
                (r'\b5g\s+get\s+more\b', 'Verizon 5G Get More'),
                (r'\b5g\s+play\s+more\b', 'Verizon 5G Play More'),
                (r'\b5g\s+do\s+more\b', 'Verizon 5G Do More'),
                (r'\b5g\s+start\b', 'Verizon 5G Start'),
            ],
            't-mobile': [
                (r'\bgo5g\s+next\b', 'T-Mobile Go5G Next'),
                (r'\bgo5g\s+plus\b', 'T-Mobile Go5G Plus'),
                (r'\bgo5g\b', 'T-Mobile Go5G'),
                (r'\bmagenta\s+max\b', 'T-Mobile Magenta MAX'),
                (r'\bmagenta\b', 'T-Mobile Magenta'),
                (r'\bessentials\b', 'T-Mobile Essentials'),
                (r'\bconnect\b', 'T-Mobile Connect'),
            ],
            'att': [
                (r'\bunlimited\s+premium\b', 'AT&T Unlimited Premium'),
                (r'\bunlimited\s+extra\b', 'AT&T Unlimited Extra'),
                (r'\bunlimited\s+starter\b', 'AT&T Unlimited Starter'),
                (r'\b4gb\b', 'AT&T 4GB Plan'),
            ],
        }

        key = 'verizon' if 'verizon' in carrier.lower() else (
            't-mobile' if 't-mobile' in carrier.lower() or 'tmobile' in carrier.lower() else
            'att')
        for rx, canon in tables.get(key, []):
            if re.search(rx, t):
                return canon

        # Generic “Unlimited …” / “… Plus/Max/Starter/Extra” phrases
        m = re.search(r'\b(unlimited\s+(?:plus|welcome|starter|extra|premium|max))\b', t)
        if m:
            name = m.group(1)
            brand = 'Verizon' if key == 'verizon' else ('T-Mobile' if key == 't-mobile' else 'AT&T')
            return f"{brand} {name.title()}"

        # Last-resort: “Go5G (Plus|Next)?”
        m = re.search(r'\b(go5g(?:\s+(plus|next))?)\b', t)
        if m:
            g = m.group(1)
            return f"T-Mobile {g.upper()}"

        return None

    def _extract_disclaimers(self, element, soup: Optional[BeautifulSoup]) -> str:
        """Collect legal/footnote/fine-print text near the plan card or page."""

        def collect_from(root):
            texts = []
            selectors = [
                '.disclaimer', '.disclaimers', '.legal', '.fineprint', '.fine-print', '.footnotes', '.footnote',
                '[data-testid*="disclaimer"]', '[data-qa*="disclaimer"]',
                '[id*="disclaimer"]', '[class*="disclaimer"]', '[class*="legal"]',
                '[aria-label*="disclaimer"]', '[aria-label*="legal"]',
                # superscript notes often sit nearby
                'sup', 'small'
            ]
            for sel in selectors:
                for n in root.select(sel):
                    txt = n.get_text(" ", strip=True)
                    if txt and len(txt) > 15:
                        texts.append(txt)
            return texts

        chunks = collect_from(element)

        # Fallback to page-level blocks if card-local text is empty
        if not chunks and soup is not None:
            # often disclaimers live at the bottom of the page
            page_blocks = collect_from(soup)
            # keep only unique longer chunks
            seen = set()
            cleaned = []
            for c in page_blocks:
                c_norm = c.lower()
                if c_norm not in seen:
                    seen.add(c_norm)
                    cleaned.append(c)
            # take a few; pages can be very long
            chunks = cleaned[:5]

        disclaimer = " ".join(chunks)
        # trim to something reasonable so it fits DB/UI, but keep the meat
        return disclaimer[:2000]

    def _extract_policy_notes_from_text(self, text: str) -> List[str]:
        """Pull concise, human-readable notes (deprioritization, throttle, hotspot caps, autopay) from fine print."""
        t = ' '.join((text or '').split()).lower()
        notes = []

        # data priority / throttle
        m = re.search(r'after\s+(\d{2,4})\s*gb.*?(?:speeds|data).*?(?:reduced|throttle|to\s+up\s*to\s+([\d\.]+\s*mbps))', t)
        if m:
            cap = m.group(1)
            spd = m.group(2) or ''
            if spd:
                notes.append(f"After {cap}GB, speeds up to {spd}.")
            else:
                notes.append(f"After {cap}GB, data may be deprioritized/reduced.")

        # generic deprioritization
        if re.search(r'\bdeprioritiz', t):
            notes.append("Data may be deprioritized during congestion.")

        # hotspot caps
        m = re.search(r'(\d{1,3})\s*gb.*hotspot', t)
        if m:
            notes.append(f"Hotspot high-speed data: {m.group(1)}GB.")

        # taxes/fees included or not
        if re.search(r'taxes\s+and\s+fees\s+included', t):
            notes.append("Taxes & fees included.")
        elif re.search(r'(taxes|fees)\s+(?:not\s+included|extra|additional)', t):
            notes.append("Taxes/fees extra.")

        # autopay requirements
        if re.search(r'\bautopay\b', t):
            notes.append("Price may require AutoPay.")

        # streaming quality
        if re.search(r'\b4k\b|\bultra\s+hd\b', t):
            notes.append("Supports 4K/UHD streaming on eligible lines.")
        elif re.search(r'\bhd\b\s+stream', t):
            notes.append("HD streaming available; plan/conditions apply.")

        # roaming
        if re.search(r'\bcanada\b|\bmexico\b', t) and re.search(r'\broam|talk|text|data', t):
            notes.append("Canada & Mexico usage included (see details).")

        # keep short & unique
        out = []
        seen = set()
        for n in notes:
            if n not in seen:
                seen.add(n)
                out.append(n)
        return out[:5]

    def _looks_like_generic_name(self, carrier: str, name: str) -> bool:
        nm = (name or "").strip().lower()
        return (nm == f"{carrier.lower()} plan") or (nm == "plan") or (nm == "")

    def _guess_plan_name_from_text(self, carrier: str, text: str) -> str:
        t = (text or "").lower()
        carrier = carrier.lower()
        # carrier-specific keywords → plan name guesses
        patterns = []
        if 't-mobile' in carrier or 'tmobile' in carrier:
            patterns = [
                (r'go5g plus', 'T-Mobile Go5G Plus'),
                (r'go5g next', 'T-Mobile Go5G Next'),
                (r'go5g', 'T-Mobile Go5G'),
                (r'magenta max', 'T-Mobile Magenta MAX'),
                (r'magenta', 'T-Mobile Magenta'),
                (r'essentials', 'T-Mobile Essentials'),
                (r'connect', 'T-Mobile Connect'),
            ]
        elif 'verizon' in carrier:
            patterns = [
                (r'unlimited ultimate', 'Verizon Unlimited Ultimate'),
                (r'unlimited plus', 'Verizon Unlimited Plus'),
                (r'unlimited welcome', 'Verizon Unlimited Welcome'),
                (r'get more', 'Verizon 5G Get More'),
                (r'play more', 'Verizon 5G Play More'),
                (r'do more', 'Verizon 5G Do More'),
                (r'start', 'Verizon 5G Start'),
            ]
        elif 'at&t' in carrier or 'att' in carrier:
            patterns = [
                (r'unlimited premium', 'AT&T Unlimited Premium'),
                (r'unlimited extra', 'AT&T Unlimited Extra'),
                (r'unlimited starter', 'AT&T Unlimited Starter'),
                (r'\b4gb\b', 'AT&T 4GB Plan'),
            ]
        for rx, name in patterns:
            if re.search(rx, t):
                return name
        # generic
        if 'unlimited' in t:
            return f"{carrier.title()} Unlimited"
        return ""

    def extract_plans_from_carriers(self, locations: List[Dict], runDate:date, excludedCarriers:List[str]=[]) -> Tuple[List[Dict], bool]:
        """Extract plans from major carriers using requests and BeautifulSoup."""
        all_plans = []
        using_sample_data = False
        
        # Major carrier URLs for plan extraction
        carrier_plan_urls = { 
            v[CARRIER_NAME] : v[CARRIER_URLS][CATEGORY_PLANS] \
                for k, v in CARRIER_DATA.items()
                if k not in excludedCarriers
        }
        # {
            # 'AT&T': 'https://www.att.com/plans/wireless',
            # 'Verizon': 'https://www.verizon.com/plans/unlimited',
            # 'T-Mobile': 'https://www.t-mobile.com/cell-phone-plans'
        # }
             
        logger.info(carrier_plan_urls)
        try:
            # Try to scrape actual data
            extracted_any_real_data = False
            for location in locations:  # Process all locations
                logger.info(f"Processing location: {location['city']}, {location['state']}")
                
                for carrier_name, url in carrier_plan_urls.items():
                    try:
                        logger.info(f"Attempting to scrape {carrier_name} plans...")
                        # plans_data = self.scrape_telecom_site(url, location)
                        plans_data = asyncio.run(self.scrape_with_crawl4ai(url, location))
                        if plans_data:
                            all_plans.extend(plans_data)
                            extracted_any_real_data = True
                            logger.info(f"Successfully extracted {len(plans_data)} plans for {carrier_name} from {url}")
                        else:
                            logger.warning(f"No plans extracted for {carrier_name} from {url}")
                    except Exception as e:
                        logger.error(f"Error extracting for {carrier_name} from {url}: {repr(e)}", e)
                        continue
                # Add some delay between locations to be respectful
                time.sleep(2)
            
            if not extracted_any_real_data:
                logger.warning("No real data extracted")
            #     using_sample_data = True
            #     all_plans = []
            #     for location in locations:
            #         sample_plans = self.generate_sample_plans(location)
            #         all_plans.extend(sample_plans)
            
        except Exception as e:
            raise
            # logger.info(f"Error in plan extraction: {e}")
            # using_sample_data = True
            # all_plans = []
            # for location in locations:
            #     sample_plans = self.generate_sample_plans(location)
            #     all_plans.extend(sample_plans)
        
        return all_plans, using_sample_data
    
    def extract_all_plans(self, locations: List[Dict], runDate:date, excludedCarriers:List[str]=[]) -> Tuple[List[Dict], bool]:
        """Extract plans from all carriers and locations."""
        return self.extract_plans_from_carriers(locations, runDate, excludedCarriers)

    async def scrape_with_crawl4ai(self, url: str, location: Dict) -> List[Dict]:
        """Scrape telecom website using crawl4ai with enhanced Playwright automation."""
        try:
            logger.info(f"Scraping {url} for {location['city']}, {location['state']}")
            
            # Enhanced JavaScript for location-specific scraping
            enhanced_js = f"""
            (async () => {{
                try {{
                    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
                    window.scrollTo(0, 0);
                    await sleep(800);

                    // Try to set ZIP if the page has an input (best-effort)
                    const z = '{location.get('zip_code','')}';
                    if (z) {{
                    const inputs = Array.from(document.querySelectorAll('input, [contenteditable="true"]'));
                    for (const el of inputs) {{
                        const hint = ((el.placeholder||'') + ' ' + (el.name||'') + ' ' + (el.id||'')).toLowerCase();
                        if (/zip|zipcode|postal/.test(hint)) {{
                        try {{
                            el.focus();
                            if ('value' in el) el.value = z;
                            el.dispatchEvent(new Event('input', {{bubbles:true}}));
                            el.dispatchEvent(new Event('change', {{bubbles:true}}));
                        }} catch(_) {{}}
                        }}
                    }}
                    }}

                    // helpers to pierce shadow DOM and get deep text
                    function getDeepText(node) {{
                    let out = "";
                    function walk(n) {{
                        if (!n) return;
                        if (n.nodeType === Node.TEXT_NODE) {{
                        out += n.textContent + " ";
                        return;
                        }}
                        if (n.nodeType === Node.ELEMENT_NODE) {{
                        if (n.shadowRoot) walk(n.shadowRoot);
                        for (const c of n.childNodes) walk(c);
                        }}
                    }}
                    walk(node);
                    return out.replace(/\\s+/g, ' ').trim();
                    }}

                    function deepQueryAll(selector, root = document) {{
                    const results = new Set();
                    function walk(r) {{
                        try {{
                        r.querySelectorAll?.(selector)?.forEach(el => results.add(el));
                        }} catch(_) {{}}
                        const all = r.querySelectorAll ? r.querySelectorAll('*') : [];
                        for (const el of all) {{
                        if (el.shadowRoot) walk(el.shadowRoot);
                        }}
                    }}
                    walk(root);
                    return Array.from(results);
                    }}

                    // Close popups; try common CTA clicks
                    const clickByText = (needles) => {{
                    const els = Array.from(document.querySelectorAll('button, a, [role="button"], input[type="submit"]'));
                    for (const el of els) {{
                        const txt = (el.innerText || el.value || '').toLowerCase();
                        if (txt && needles.some(n => txt.includes(n))) {{
                        try {{ el.click(); }} catch(_){{
                        }}
                        }}
                    }}
                    }};
                    clickByText(['close','no thanks','maybe later','skip','continue','apply','set location','update location','check availability','submit']);

                    // Expand accordions
                    Array.from(document.querySelectorAll('[aria-expanded="false"], details summary')).forEach(el => {{
                    try {{ el.click(); }} catch(_) {{}}
                    }});

                    // Force lazy content to load
                    for (let i=0;i<6;i++) {{
                    window.scrollTo(0, document.body.scrollHeight);
                    await sleep(700);
                    }}

                    // Collect plan-like elements (normal & shadow DOM)
                    const SELS = [
                    '[data-testid*="plan"]', '.plan-card', '.plan-tile', '.plan-container', '.plan-info',
                    '.plan-option', '.rate-plan', '.plan-detail', '.pricing-card', '.offer-card',
                    '[class*="plan"]', '[id*="plan"]'
                    ];
                    let candidates = [];
                    for (const s of SELS) candidates = candidates.concat(deepQueryAll(s));
                    // fail-safe: also look for elements that *look* like prices (with $)
                    const dollarElems = deepQueryAll('*').filter(el => /\\$\\s*\\d/.test(getDeepText(el)));
                    candidates = Array.from(new Set(candidates.concat(dollarElems))).slice(0, 50);

                    const dump = candidates.map(el => {{
                    const txt = getDeepText(el).slice(0, 5000);
                    const cls = (el.getAttribute('class')||'');
                    const id  = (el.getAttribute('id')||'');
                    return {{ text: txt, tag: el.tagName.toLowerCase(), className: cls, id }};
                    }}).filter(o => o.text && /\\$\\s*\\d/.test(o.text));

                    // Store JSON in a script tag we can pick up server-side
                    const tag = document.createElement('script');
                    tag.id = '__plan_dump__';
                    tag.type = 'application/json';
                    tag.textContent = JSON.stringify(dump);
                    document.body.appendChild(tag);
                }} catch(e) {{
                    console.log('plan dump error', e);
                }}
                }})();
            """
            m, config = get_crawler4ai_llmconfig()
            llmconfig = LLMConfig(**config)
            llmstrategy = LLMExtractionStrategy(llm_config=llmconfig)
            async with AsyncWebCrawler(**createCrawlerParams(location['city'])) as crawler:
                result = await crawler.arun(
                    llm_strategy=llmstrategy,
                    url=url,
                    wait_for=8000,  # Increased wait time for location processing
                    js_code=enhanced_js,
                    css_selector="body",
                    bypass_cache=True,
                    # Additional crawl4ai options for better scraping
                    page_timeout=30000,
                    delay_before_return_html=3000
                )
                
                if result.success:
                    # Parse the HTML content
                    with open(self.generate_filename(url, location), "w", encoding="utf-8") as f:
                        f.write(result.html)
                    soup = BeautifulSoup(result.html, 'html.parser')
                    plans = self.extract_plans_from_html(soup, url, location)
                    return plans
                else:
                    logger.info(f"Failed to crawl {url}: {result.error_message}")
                    return []
                    
        except Exception as e:
            logger.info(f"Error scraping {url}: {e}")
            return []
    
    def scrape_telecom_site(self, url: str, location: Dict) -> List[Dict]:
        """Scrape telecom website using crawl4ai with JavaScript support."""
        try:
            # Run the async scraping function
            plans = asyncio.run(self.scrape_with_crawl4ai(url, location))
            # loop = asyncio.new_event_loop()
            # asyncio.set_event_loop(loop)
            # plans = loop.run_until_complete(self.scrape_with_crawl4ai(url, location))
            # loop.close()
            return plans
        except Exception as e:
            logger.error(f"Error in scrape_telecom_site: {repr(e)}", e)
            return []

class Agent(PlanExtractor, DataAPI):
    """
    Advanced agent that automates customer journeys across telecom websites,
    extracts location-specific plan information, and provides comparison features.
    """
    STREAMING_BRANDS = {
        "netflix", "hulu", "disney", "disney+", "disney plus", "espn+",
        "max", "hbo", "apple tv", "apple one", "apple music", "paramount+", "paramount plus",
        "walmart+", "walmart plus", "xbox", "peacock", "amc+", "amc plus",
        "youtube premium", "youtube tv", "discovery+", "discovery plus", "spotify",
    }

    def __init__(self, neo4j_uri, neo4j_user, neo4j_password):
        self.neo4j_uri = neo4j_uri
        self.neo4j_user = neo4j_user
        self.neo4j_password = neo4j_password
        self.driver = None
        self.rag_chain = None
        self.neo4j_vector_store = None
        self.neo4j_device_vector_store = None
        self.device_retriever = None
        self.retriever = None
        self.deal_retriever = None
        self.connect_to_neo4j()
        
    def connect_to_neo4j(self):
        """Establishes a connection to the Neo4j database."""
        if is_bypass_db_ops():
            return
        try:
            self.driver = GraphDatabase.driver(self.neo4j_uri, auth=(self.neo4j_user, self.neo4j_password), encrypted=False)
            self.driver.verify_connectivity()

            logger.info("Successfully connected to Neo4j.")
        except Exception as e:
            logger.info(f"Failed to connect to Neo4j: {e}")
            raise

    def has_existing_data(self) -> bool:
        """Check if there are already Plan nodes in the database."""
        try:
            with self.driver.session() as session:
                result = session.run("MATCH (p:Plan) RETURN count(p) as cnt")
                record = result.single()
                return (record and record.get("cnt", 0) > 0)
        except Exception as e:
            logger.info(f"Error checking existing data: {e}")
            return False
        
    def upsert_scraper_status(self, category: str, status_dict: dict[str, str]):
        """
        Insert or Update a ScraperStatus for a given category.
        """
        if is_bypass_db_ops():
            return None
        cypher_query = """
        MERGE (s:ScraperStatus {category: $category})
        SET s.status = $status_json
        RETURN s
        """
        try:
            status_json = json.dumps(status_dict)
            with self.driver.session() as session:
                result = session.run(cypher_query, category=category, status_json=status_json)
                record = result.single()
                if record:
                    return record["s"]
                else:
                    return None
        except Exception as e:
            logger.error(f"Error while updating scraper status for '{category}': {e}")
            return None
    
    def get_scraper_status(self, category: str) -> dict[str, str]:
        """
        Fetch the 'status' map for a given category.
        Returns an empty dict if the category does not exist or has no status.
        """
        if is_bypass_db_ops():
            return {}
        cypher_query = """
        MATCH (s:ScraperStatus {category: $category})
        RETURN s.status AS status_json
        """
        try:
            with self.driver.session() as session:
                result = session.run(cypher_query, category=category)
                record = result.single()
                if record and record["status_json"]:
                    return json.loads(record["status_json"])
                else:
                    return {}
        except Exception as e:
            logger.error(f"Error while fetching scraper status for '{category}': {e}")
            return {}
    
    # Database methods
    def save_plans_to_neo4j(self, plans: List[Dict]):
        """Save extracted plans to Neo4j database with enhanced data model."""
        with self.driver.session() as session:
            # Create constraints
            constraints = [
                "CREATE CONSTRAINT plan_id IF NOT EXISTS FOR (p:Plan) REQUIRE p.id IS UNIQUE",
                "CREATE CONSTRAINT carrier_name IF NOT EXISTS FOR (c:Carrier) REQUIRE c.name IS UNIQUE",
                "CREATE CONSTRAINT location_zip IF NOT EXISTS FOR (l:Location) REQUIRE l.zip_code IS UNIQUE",
                "CREATE CONSTRAINT area_name IF NOT EXISTS FOR (a:Area) REQUIRE a.name IS UNIQUE"
                "CREATE CONSTRAINT extraction_date IF NOT EXISTS FOR (d:Date) REQUIRE d.extraction_date IS UNIQUE"
            ]
            
            for constraint in constraints:
                try:
                    session.run(constraint)
                except:
                    pass
            
            # Save plans
            saved_count = 0
            for plan in plans:
                try:
                    # Create unique plan ID
                    plan_id = f"{plan['carrier']}_{plan['name']}_{plan['zip_code']}".replace(" ", "_")
                    
                    # Save plan with enhanced data
                    session.run("""
                        MERGE (p:Plan {id: $plan_id})
                        SET p.name = $name,
                            p.price = $price,
                            p.price_text = $price_text,
                            p.features = $features,
                            p.data = $data,
                            p.plan_type = $plan_type,
                            p.multi_line_prices = $multi_line_prices,
                            p.extracted_at = $extracted_at,
                            p.disclaimer = $disclaimer,           
                            p.policy_notes = $policy_notes
                        
                        MERGE (c:Carrier {name: $carrier})
                        
                        MERGE (l:Location {zip_code: $zip_code})
                        SET l.city = $city,
                            l.state = $state,
                            l.area_code = $area_code
                        
                        MERGE (a:Area {name: $area_name})
                        
                        MERGE (d:Date {extracted_at: $extracted_date})
                        
                        MERGE (p)-[:OFFERED_BY]->(c)
                        MERGE (p)-[:AVAILABLE_IN]->(l)
                        MERGE (p)-[:EXTRACTED_AT]->(d)
                        MERGE (l)-[:PART_OF]->(a)
                    """,
                        plan_id=plan_id,
                        name=plan['name'],
                        price=plan['price'],
                        price_text=plan.get('price_text', ''),
                        features=plan.get('features', []),
                        data=plan.get('data', 'Not specified'),
                        plan_type=plan.get('plan_type', 'service'),
                        multi_line_prices=json.dumps(plan.get('multi_line_prices', {})),
                        extracted_at=plan['extracted_at'],
                        disclaimer=plan.get('disclaimer', ''),
                        policy_notes=plan.get('policy_notes', []),
                        carrier=plan['carrier'],
                        zip_code=plan['zip_code'],
                        city=plan['city'],
                        state=plan['state'],
                        area_code=plan.get('area_code', ''),
                        area_name=plan.get('area_name', f"{plan['city']}, {plan['state']}"),
                        extracted_date=plan['extracted_at'],
                    )
                    saved_count += 1
                except Exception as e:
                    logger.info(f"Error saving plan {plan.get('name', 'Unknown')}: {e}")
            
            logger.info(f"Successfully saved {saved_count} plans to Neo4j")
            
    def save_devices_to_neo4j(self, devices: List[Dict], location: Dict):
        """Save extracted devices to Neo4j database with enhanced data model."""
        if is_bypass_db_ops():
            return
        with self.driver.session() as session:
            # Create constraints
            constraints = [
                "CREATE CONSTRAINT device_id IF NOT EXISTS FOR (dv:Device) REQUIRE dv.id IS UNIQUE",
                "CREATE CONSTRAINT carrier_name IF NOT EXISTS FOR (c:Carrier) REQUIRE c.name IS UNIQUE",
                "CREATE CONSTRAINT location_zip IF NOT EXISTS FOR (l:Location) REQUIRE l.zip_code IS UNIQUE",
                "CREATE CONSTRAINT area_name IF NOT EXISTS FOR (a:Area) REQUIRE a.name IS UNIQUE",
                "CREATE CONSTRAINT extraction_date IF NOT EXISTS FOR (d:Date) REQUIRE d.extraction_date IS UNIQUE"
            ]
            
            for constraint in constraints:
                try:
                    session.run(constraint)
                except:
                    pass
            
            # Save devices
            saved_count = 0
            for device in devices:
                try:
                    # Unique ID per device variant
                    device_variant_id = device['variant_key']
                    carrier = device['carrier']
                    
                    # Save device with enhanced data
                    session.run("""
                        MERGE (dv:Device {id: $device_variant_id})
                        SET dv.category = $category,
                            dv.brand = $brand,
                            dv.model = $model,
                            dv.family = $family,
                            dv.storage = $storage,
                            dv.color = $color,
                            dv.price = $price,
                            dv.monthly_price = $monthly_price,
                            dv.tradein = $tradein,
                            dv.tradein_details = $tradein_details,
                            dv.available = $available     
                        
                        MERGE (c:Carrier {name: $carrier})
                        
                        MERGE (l:Location {zip_code: $zip_code})
                        SET l.city = $city,
                            l.state = $state,
                            l.area_code = $area_code
                        
                        MERGE (a:Area {name: $area_name})
                        
                        MERGE (d:Date {extracted_at: $extracted_at})
                        
                        MERGE (dv)-[:OFFERED_BY]->(c)
                        MERGE (dv)-[:EXTRACTED_AT]->(d)
                        MERGE (dv)-[:AVAILABLE_IN]->(l)
                        MERGE (l)-[:PART_OF]->(a)
                    """,
                        device_variant_id=device_variant_id,
                        category=device['category'],
                        brand=device['brand'],
                        model=device['model'],
                        family=device['family'],
                        storage=device['storage'],
                        color=device['color'],
                        price=device['price'],
                        monthly_price=device.get('monthly_price', ''),
                        tradein=device.get('tradein', ''),
                        tradein_details=device.get('tradein_details', ''),
                        available=device['availability'],
                        carrier=carrier,
                        zip_code=location['zip_code'],
                        city=location['city'],
                        state=location['state'],
                        area_code=location.get('area_code', ''),
                        area_name=location.get('area_name', f"{location['city']}, {location['state']}"),
                        extracted_at=datetime.now().date().isoformat()
                    )
                    saved_count += 1
                except Exception as e:
                    logger.info(f"Error saving device variant {device_variant_id}: {e}")
            
            logger.info(f"Successfully saved {saved_count} devices to Neo4j")
            
    def save_deals_to_neo4j(self, deals: List[Dict], location: Dict):
        """Save extracted deals to Neo4j database with enhanced data model."""
        if is_bypass_db_ops():
            return
        with self.driver.session() as session:
            # Create constraints
            constraints = [
                "CREATE CONSTRAINT deal_id IF NOT EXISTS FOR (dl:Deal) REQUIRE dl.id IS UNIQUE",
                "CREATE CONSTRAINT carrier_name IF NOT EXISTS FOR (c:Carrier) REQUIRE c.name IS UNIQUE",
                "CREATE CONSTRAINT location_zip IF NOT EXISTS FOR (l:Location) REQUIRE l.zip_code IS UNIQUE",
                "CREATE CONSTRAINT area_name IF NOT EXISTS FOR (a:Area) REQUIRE a.name IS UNIQUE",
                "CREATE CONSTRAINT extraction_date IF NOT EXISTS FOR (d:Date) REQUIRE d.extraction_date IS UNIQUE"
            ]
            
            for constraint in constraints:
                try:
                    session.run(constraint)
                except:
                    pass
            
            # Save plans
            saved_count = 0
            for deal in deals:
                try:
                    # Unique ID per deal
                    deal_id = deal['deal_key']
                    carrier = deal['carrier']
                    
                    # Save deal with enhanced data
                    session.run("""
                        MERGE (dl:Deal {id: $deal_id})
                        SET dl.name = $name,
                            dl.brand = $brand    
                        
                        MERGE (c:Carrier {name: $carrier})
                        
                        MERGE (l:Location {zip_code: $zip_code})
                        SET l.city = $city,
                            l.state = $state,
                            l.area_code = $area_code
                        
                        MERGE (a:Area {name: $area_name})
                        
                        MERGE (d:Date {extracted_at: $extracted_at})
                        
                        MERGE (dl)-[:OFFERED_BY]->(c)
                        MERGE (dl)-[:EXTRACTED_AT]->(d)
                        MERGE (dl)-[:AVAILABLE_IN]->(l)
                        MERGE (l)-[:PART_OF]->(a)
                    """,
                        deal_id=deal_id,
                        name=deal['name'],
                        brand=deal['brand'],
                        carrier=carrier,
                        zip_code=location['zip_code'],
                        city=location['city'],
                        state=location['state'],
                        area_code=location.get('area_code', ''),
                        area_name=location.get('area_name', f"{location['city']}, {location['state']}"),
                        extracted_at=datetime.now().date().isoformat()
                    )
                    saved_count += 1
                except Exception as e:
                    logger.info(f"Error saving deal {deal_id}: {e}")
            
            logger.info(f"Successfully saved {saved_count} deals to Neo4j")
      
    class CombinedRetriever(BaseRetriever):
        
        model_config = ConfigDict(arbitrary_types_allowed=True)
        
        retriever: Any = Field(...)
        device_retriever: Any = Field(...)
        deal_retriever: Any = Field(...)
        
        def _get_relevant_documents(self, query):
            """Query all 3 retrievers and merge results."""
            results_a = self.retriever.get_relevant_documents(query)
            results_b = self.device_retriever.get_relevant_documents(query)
            results_c = self.deal_retriever.get_relevant_documents(query)

            combined = results_a + results_b + results_c

            # Deduplicate based on page content (optional)
            seen = set()
            deduped = []
            for doc in combined:
                if doc.page_content not in seen:
                    seen.add(doc.page_content)
                    deduped.append(doc)

            # Sort by score (metadata['score'] is populated by Neo4jVector)
            deduped.sort(key=lambda d: d.metadata.get("score", 0), reverse=True)
            
            # Return top N to stay within token limits
            return deduped

    def _execute_query(self, query: str, since:date|str) -> list:
        """Executes a Cypher query and returns the list of records."""
        with self.driver.session() as session:
            result = session.run(query, parameters={"since": since.isoformat() if isinstance(since, date) else since})
            return [record for record in result]

    def _createPlanDoc(self, record):
        multi_prices = json.loads(record['multi_line_prices']) if record.get('multi_line_prices') else {}
        features_text = "\n".join([f"- {feat}" for feat in (record.get('features') or [])])
        multi_price_text = ""
        if multi_prices:
            multi_price_text = "\n\nMulti-line pricing:"
        # Ensure lines are sorted numerically
            for lines, price in sorted(multi_prices.items(), key=lambda x:int(x[0])):
                multi_price_text += f"\n- {lines} line{'s' if int(lines) > 1 else ''}: ${price}/month"
        
        content = f"""
    Carrier: {record['carrier']}
    Plan Name: {record['plan_name']}
    Pricing:
    - Single line: ${record['price']}/month
    {multi_price_text}
    Data: {record['data']}
    Location: {record['city']}, {record['state']} (ZIP: {record['zip_code']})
    Metro Area: {record['area_name']}
    Key Features:
    {features_text}
    This is a {record['carrier']} service plan available in {record['area_name']}.
    
    This plan is on day/date {record['extracted_at']}
    """
        metadata = {
            'plan_id':record['plan_id'],
            'carrier':record['carrier'],
            'plan_name':record['plan_name'],
            'price':record['price'],
            'data':record['data'],
            'zip_code':record['zip_code'],
            'city':record['city'],
            'state':record['state'],
            'area_name':record['area_name'],
            'extracted_at':record['extracted_at']}
        return content, metadata

    def _createDeviceDoc(self, record):
        content = f"""
    Device Details:
    Carrier: {record['carrier']}
    Category: {record['category']}
    Brand: {record['brand']}
    Model: {record['model']}
    Storage: {record['storage']}
    Color: {record['color']}
    FullPrice: {record['price']}
    MonthlyPrice: {record['monthly_price']}
    TradeIn: {record['tradein']}
    TradeInDetails: {record['tradein_details']}
    Available: {record['available']}
    Location: {record['city']}, {record['state']} (ZIP: {record['zip_code']})
    Metro Area: {record['area_name']}
    This data is for day/date {record['extracted_at']}
    """
        metadata = {
            'device_id':record['device_id'],
            'carrier':record['carrier'],
            'category':record['category'],
            'brand':record['brand'],
            'model':record['model'],
            'storage':record['storage'],
            'color':record['color'],
            'full_price':record['price'],            
            'monthly_price':record['monthly_price'],
            'tradein':record['tradein'],
            'tradein_details':record['tradein_details'],
            'available':record['available'],
            'zip_code':record['zip_code'],
            'city':record['city'],
            'state':record['state'],
            'area_name':record['area_name'],
            'extracted_at':record['extracted_at']}
        return content, metadata

    def _createDealDoc(self, record):
        content = f"""
    This is a deal, offer, promotion, or discount for a {record['brand']} product from {record['carrier']}.

    Deal/Promotion Details:
    Carrier: {record['carrier']}
    Brand: {record['brand']}
    Model: {record.get('model', '')}
    Name: {record['name']}
    Location: {record['city']}, {record['state']} (ZIP: {record['zip_code']})
    Metro Area: {record['area_name']}
    This data is for day/date {record['extracted_at']}
    """
        metadata = {
            'deal_id':record['deal_id'],
            'carrier':record['carrier'],
            'brand':record['brand'],
            'model':record.get('model', ''),
            'name':record['name'],
            'zip_code':record['zip_code'],
            'city':record['city'],
            'state':record['state'],
            'area_name':record['area_name'],
            'extracted_at':record['extracted_at']}
        return content, metadata

    def _createDocuments(self, records: list, category: str) -> list:
        """
        Processes database records and creates a list of Document objects.

        :param records: List of records returned from the Neo4j query.
        :param category: 'plan', 'device', or 'deal' to specify document structure.
        :return: List of Document objects.
        """
        documents = []
        for record in records:
            content, metadata = getattr(self, _CATEGORY_MAP[category][METHOD_KEY])(record)
            if content:
                documents.append(Document(
                    page_content=content,
                    metadata=metadata
                ))
        return documents
    
    def create_enhanced_vector_index(self, since:date|str):
        # embeddings = get_embeddings(provider=ModelProvider.OPENAI, 
        #                             model="text-embedding-ada-002")
        if is_bypass_db_ops():
            return

        m, embeddings, vdimension = get_embeddings_provider()
        config = [
            ("PlanEmbeddingEnhanced", f"telecom_vectors_enhanced", vdimension),
            ("DeviceEmbeddingEnhanced", f"telecom_device_vectors_enhanced", vdimension),
            ("DealEmbeddingEnhanced", f"telecom_deal_vectors_enhanced", vdimension),
        ]
        since = since.isoformat() if isinstance(since, date) else since    
        try:
            with self.driver.session() as session:
                for nodeName, _, _ in config:
                    session.run(f"MATCH (n:{nodeName}) where n.extracted_at >= $since DETACH DELETE n", since=since)
        except Exception as e:
            logger.info(f"Warning: could not clean old embeddings: {e}")

        logger.info(f"Generating enhanced vector embeddings using {m}")
        with self.driver.session() as session:
            for nodeName, indexName, dim in config:
                query = re.sub(r"\s+", " ", f"""
                    CREATE VECTOR INDEX {indexName} IF NOT EXISTS
                    FOR (n:{nodeName}) ON (n.embedding)
                    OPTIONS {{ indexConfig: {{ `vector.dimensions`: {dim}, `vector.similarity_function`: 'cosine' }} }}
                """)
                session.run(query)

        for category in (CATEGORY_DEALS, CATEGORY_DEVICES, CATEGORY_PLANS):
            idField = _CATEGORY_MAP[category]["idField"]
            logger.info(f"Creating vector embeddings for {category}, since: {since}, {_CATEGORY_MAP[category][QUERY_KEY]}")
            recs = self._execute_query(_CATEGORY_MAP[category][QUERY_KEY], since=since)
            logger.info(f"========= {category} {len(recs)}")
            docs = self._createDocuments(recs, category)
            vecs = embeddings.embed_documents([doc.page_content for doc in docs])
            payload = [
                {
                    "id": doc.metadata.get(idField) or str(uuid.uuid4()),
                    "text": doc.page_content,
                    "metadata": doc.metadata,
                    "embedding": vec
                }
                for doc, vec in zip(docs, vecs)
            ]
            mergeStmt = _CATEGORY_MAP[category][MERGE_KEY].strip().replace('\\n', ' ')
            with self.driver.session() as session:
                session.run(mergeStmt, data=payload)
        
        logger.info("Enhanced Vector Index created successfully")

    def createRAG(self):
        
        m, aiembeddings, vdimension = get_embeddings_provider()
        
        # 1) Attach LangChain to the existing index
        self.neo4j_vector_store = Neo4jVector.from_existing_index(
            embedding=aiembeddings,
            url=self.neo4j_uri,
            username=self.neo4j_user,
            password=self.neo4j_password,
            database="neo4j",
            index_name="telecom_vectors_enhanced",
            node_label="PlanEmbeddingEnhanced",
            text_node_property="content",
            embedding_node_property="embedding",
        )
        self.neo4j_device_vector_store = Neo4jVector.from_existing_index(
            embedding=aiembeddings,
            url=self.neo4j_uri,
            username=self.neo4j_user,
            password=self.neo4j_password,
            database="neo4j",
            index_name="telecom_device_vectors_enhanced",  # NEW index
            node_label="DeviceEmbeddingEnhanced",
            text_node_property="content",
            embedding_node_property="embedding",
        )
        self.neo4j_deal_vector_store = Neo4jVector.from_existing_index(
            embedding=aiembeddings,
            url=self.neo4j_uri,
            username=self.neo4j_user,
            password=self.neo4j_password,
            database="neo4j",
            index_name="telecom_deal_vectors_enhanced",  # NEW index
            node_label="DealEmbeddingEnhanced",
            text_node_property="content",
            embedding_node_property="embedding",
        )

        topk = 5
        try:
            topk = int(os.getenv("CI_RAG_SEARCH_TOPK", "5"))
        except:
            pass

        # 2) Create enhanced RAG chain
        self.retriever = self.neo4j_vector_store.as_retriever(
            search_type="similarity",
            search_kwargs={"k": topk}  # Reduced from 5 to 3
        )
        self.device_retriever = self.neo4j_device_vector_store.as_retriever(
            search_type="similarity",
            search_kwargs={"k": topk}  # Reduced from 5 to 3
        )
        self.deal_retriever = self.neo4j_deal_vector_store.as_retriever(
            search_type="similarity",
            search_kwargs={"k": topk}  # Reduced from 5 to 3
        )

        qa_prompt = PromptTemplate(
            template=UNSTRUCTURED_PROMPT_TEMPLATE,
            input_variables=["context", "chat_history", "question"]
        )
        qa_prompt_structured = PromptTemplate(
            template=STRUCTURED_PROMPT_TEMPLATE,
            input_variables=["context", "chat_history", "question"]
        )
            
        combined_retriever = self.CombinedRetriever(retriever=self.retriever,
                                                    device_retriever=self.device_retriever,
                                                    deal_retriever=self.deal_retriever)
        
        chat_llm = get_chat_model()
        
        self.rag_chain = ConversationalRetrievalChain.from_llm(
            llm=chat_llm,
            retriever=combined_retriever,
            return_source_documents=True,
            combine_docs_chain_kwargs={
                "prompt": qa_prompt
            }
        )

        self.rag_chain_structured = ConversationalRetrievalChain.from_llm(
            llm=chat_llm,
            retriever=combined_retriever,
            return_source_documents=True,
            combine_docs_chain_kwargs={
                "prompt": qa_prompt_structured
            }
        )
        logger.info("RAG system created successfully")

    def ask_question_with_verification(self, question: str, chat_history: Optional[List[Dict[str, str]]] = None) -> str:
        """Ask a question and verify the response against actual data."""
        if not self.rag_chain:
            return "Please extract plan data first before asking questions."
        
        try:
            # Initialize empty chat history if None
            if chat_history is None:
                chat_history = []
            
            # Convert chat history to the format expected by the RAG chain
            formatted_history = []
            current_user_msg = None
            
            for msg in chat_history:
                if not isinstance(msg, dict) or 'role' not in msg or 'content' not in msg:
                    continue
                
                content = msg.get('content')
                if not content:  # Skip if content is None or empty
                    continue
                    
                if msg['role'] == 'user':
                    current_user_msg = content
                    formatted_history.append((current_user_msg, ''))  # Use empty string instead of None
                elif msg['role'] == 'assistant' and current_user_msg:
                    # Replace the last entry with the complete pair
                    formatted_history[-1] = (current_user_msg, content)
                    current_user_msg = None
            
            # Get response from RAG chain
            result = self.rag_chain({
                "question": question,
                "chat_history": formatted_history or []  # Ensure we never pass None
            })
            return result["answer"]
        except Exception as e:
            logger.error(f"Error in ask_question_with_verification: {str(e)}", exc_info=True)
            return f"Error processing question: {str(e)}"

    def ask_question_with_verification_structured(self, question: str, chat_history: Optional[List[Dict[str, str]]] = None) -> dict:
        """Ask a question and verify the response against actual data."""
        if not self.rag_chain_structured:
            return {
                "narration": "System not ready",
                "data": ["Please extract plan data first before asking questions."],
                "details": []
            }
        
        def _as_dict(answer) -> dict:
            if not answer:
                raise Exception("Empty answer received")
            toReturn = {}
            if isinstance(answer, dict):
                toReturn = answer
            elif isinstance(answer, str):
                val = re.sub(r'\s+', ' ', answer).strip()
                logger.debug(f"Raw answer: {val}")
                if val.startswith("```json"):
                    val = val.replace("```json", "").replace("```", "").strip()
                    logger.debug(f"Extracted JSON: {val}")
                try:
                    toReturn = json.loads(val)
                except json.JSONDecodeError as e:
                    logger.error(f"JSON decode error: {e}")
                    toReturn = {
                        "narration": "Refer to data below",
                        "data": [x.strip() for x in val.split(".") if x.strip()]
                    }
            else:
                raise ValueError(f"Unexpected answer type: {type(answer)}")
            return toReturn
        
        try:
            # Initialize empty chat history if None
            if chat_history is None:
                chat_history = []
            
            # Convert chat history to the format expected by the RAG chain
            formatted_history = []
            current_user_msg = None
            
            for msg in chat_history:
                if not isinstance(msg, dict) or 'role' not in msg or 'content' not in msg:
                    continue
                    
                content = msg.get('content')
                if not content:  # Skip if content is None or empty
                    continue
                    
                if msg['role'] == 'user':
                    current_user_msg = content
                    formatted_history.append((current_user_msg, ''))  # Use empty string instead of None
                elif msg['role'] == 'assistant' and current_user_msg:
                    # Replace the last entry with the complete pair
                    formatted_history[-1] = (current_user_msg, content)
                    current_user_msg = None
            
            # Get response from RAG chain
            response = self.rag_chain_structured({
                "question": question,
                "chat_history": formatted_history or []  # Ensure we never pass None
            })
            
            # Parse the response
            toReturn = _as_dict(response["answer"])
            
            # Ensure all required keys exist
            for (k, v) in [("narration", "Please try after sometime"), ("data", []), ("details", [])]:
                if k not in toReturn:
                    toReturn[k] = v
            
            return toReturn
            
        except Exception as e:
            logger.error("Error in structured verification", exc_info=True)
            return {
                "narration": "Error processing query",
                "data": [str(e)],
                "details": []
            }

    # COMMENTED OUT SK ON 3/OCT
    # THIS SHOULD BE DONE OUTSIDE THE CODE
    # WHY WOULD ANYONE CLEAN_DATABASE WIHTIN THE CODE UNLESS IT IS AN
    # ONETIME NECESSITY?
    # def clean_database(self):
    #     """Clean the database before new extraction."""
    #     with self.driver.session() as session:
    #         session.run("MATCH (n) DETACH DELETE n")
    #         logger.info("Database cleaned")
    
    def get_todays_phone_deals_rag(self) -> List[Dict]:
        """
        Get today's deals for iPhone, Samsung, and Google Pixel phones 
        using the initialized RAG retriever.
        
        Returns a list of deals with detailed information.
        """
        if not hasattr(self, 'rag_chain') or not hasattr(self.rag_chain, 'retriever'):
            # Check for the RAG chain and its retriever component
            raise ValueError("RAG Chain or its retriever not initialized. Call createRAG() first.")

        # Access the underlying retriever from the RAG chain
        retriever = self.rag_chain.retriever 

        # Get current date for filtering
        today = datetime.now().date().isoformat()
        
        # Define search queries for each brand
        # These queries will now be used by the combined retriever
        brand_queries = [
            "iPhone deals offers promotions discounts Apple",
            "Samsung Galaxy phone deals offers promotions discounts",
            "Google Pixel phone deals offers promotions discounts"
        ]
        
        all_results = []
        seen_deals = set()  # To track unique deals

        try:
            for query in brand_queries:
                # Use the combined retriever from the RAG chain
                # The retriever will find documents relevant to the query
                relevant_docs = retriever.get_relevant_documents(query)
                
                # Process results
                for doc in relevant_docs:
                    metadata = doc.metadata
                    
                    # Skip if we've seen this deal (Requires 'deal_id' in metadata)
                    deal_id = metadata.get('deal_id')
                    # A unique identifier is crucial for deduplication. Use a composite key if 'deal_id' is not guaranteed.
                    if not deal_id:
                        # Fallback unique key: using a combination of content hash, brand, and name
                        deal_id = hash(doc.page_content + metadata.get('brand', '') + metadata.get('name', ''))
                    
                    if deal_id in seen_deals:
                        continue
                    
                    # Check if this is a relevant phone deal (redundant if queries are good, but good for robustness)
                    content_lower = doc.page_content.lower()
                    if not any(brand in content_lower for brand in ['iphone', 'samsung', 'pixel', 'galaxy']):
                        continue
                    
                    # Extract deal information
                    deal_info = {
                        'id': deal_id,
                        'brand': metadata.get('brand', 'Unknown'),
                        'name': metadata.get('name', 'Unknown'),
                        'carrier': metadata.get('carrier', 'Unknown'),
                        'location': {
                            'city': metadata.get('city', 'Unknown'),
                            'state': metadata.get('state', 'Unknown'),
                            'zip_code': metadata.get('zip_code', 'Unknown'),
                            'area_name': metadata.get('area_name', 'Unknown'),
                        },
                        'extracted_at': metadata.get('extracted_at', today),
                        'raw_content': doc.page_content
                    }
                    
                    # Add price information if available
                    if 'price' in metadata:
                        deal_info['price'] = metadata['price']
                    
                    # Add device-specific information if available
                    if 'model' in metadata:
                        deal_info['device'] = {
                            'model': metadata.get('model', ''),
                            'storage': metadata.get('storage', ''),
                            'color': metadata.get('color', ''),
                            'availability': metadata.get('available', '')
                        }
                    
                    # Only add if it's a recent deal
                    if deal_info['extracted_at'] == today:
                        seen_deals.add(deal_id)
                        all_results.append(deal_info)

            # Sort results by brand preference and completeness (as in original logic)
            all_results.sort(key=lambda x: (
                # Sort by brand preference (iPhone > Samsung > Pixel > Others)
                'iphone' in x['brand'].lower(), 
                'samsung' in x['brand'].lower(), 
                'pixel' in x['brand'].lower(),
                # Then by completeness of information (more info = better)
                len([v for v in x.values() if v and v != 'Unknown']),
                # Then by extracted date (though filtered to 'today', this is kept)
                x['extracted_at']
            ), reverse=True)

            return all_results

        except Exception as e:
            logger.error(f"Error fetching phone deals: {str(e)}")
            return []

    def get_qa_prompt(self) -> str:
        """Get the current QA prompt template."""
        if hasattr(self, 'rag_chain') and self.rag_chain:
            return self.rag_chain.combine_docs_chain.llm_chain.prompt.template
        return ""

    def _store_default_system_prompt(self) -> bool:
        """Store the default system prompt in the database, ensuring both baseline and updated fields exist."""
        if not hasattr(self, 'rag_chain') or not self.rag_chain:
            return False

        try:
            # Get the initial prompt from the chain
            full_template = self.rag_chain.combine_docs_chain.llm_chain.prompt.template
            default_prompt = full_template.split("Answer:")[0].rstrip()

            with self.driver.session() as session:
                # First check if we already have a baseline
                result = session.run(
                    """
                    MATCH (dp:DefaultPrompt {id: 'default'}) 
                    RETURN dp.baseline as baseline, dp.updated as updated
                    """
                ).single()

                if not result or not result.get("baseline"):
                    # No baseline exists, create it
                    session.run(
                        """
                        MERGE (dp:DefaultPrompt {id: 'default'})
                        SET dp.baseline = $prompt
                        """,
                        prompt=default_prompt
                    )
                    
                # If we have an updated prompt, use that for the chain
                if result and result.get("updated"):
                    updated_prompt = result.get("updated")
                    # Update chain with the updated prompt
                    if "{context}" in updated_prompt and "{chat_history}" in updated_prompt and "{question}" in updated_prompt:
                        final_template = updated_prompt
                    else:
                        final_template = f"{updated_prompt.strip()}\n\nContext from database:\n{{context}}\n\nPrevious conversation:\n{{chat_history}}\n\nUser Question: {{question}}\n\nAnswer:"
                    
                    try:
                        new_prompt_template = PromptTemplate(template=final_template, input_variables=["context", "chat_history", "question"])
                        self.rag_chain.combine_docs_chain.llm_chain.prompt = new_prompt_template
                    except Exception:
                        logger.error("Error updating chain with stored prompt")

                # If there is an updated prompt stored, prefer applying it to the active chain
                rec = session.run(
                    "MATCH (dp:DefaultPrompt {id: 'default'}) RETURN dp.baseline as baseline, dp.updated as updated"
                ).single()
                if rec:
                    baseline = rec.get("baseline")
                    updated = rec.get("updated")
                    chosen = updated or baseline or default_prompt

                    # Build full template if needed (wrap with variables if user provided only system part)
                    if "{context}" in chosen and "{chat_history}" in chosen and "{question}" in chosen:
                        final_template = chosen
                    else:
                        final_template = f"{chosen.strip()}\n\nContext from database:\n{{context}}\n\nPrevious conversation:\n{{chat_history}}\n\nUser Question: {{question}}\n\nAnswer:"

                    try:
                        new_prompt_template = PromptTemplate(template=final_template, input_variables=["context", "chat_history", "question"])
                        # Apply to chain so runtime uses stored updated/default prompt
                        try:
                            self.rag_chain.combine_docs_chain.llm_chain.prompt = new_prompt_template
                        except Exception:
                            # If chain doesn't expose that attribute, ignore silently
                            pass
                    except Exception:
                        # If template construction fails, ignore DB-driven override
                        pass
            return True
        except Exception as e:
            logger.error(f"Error storing default prompt: {str(e)}")
            return False

    def get_system_prompt(self, session_id: Optional[str] = None, reset: bool = False) -> str:
        """
        Get the system prompt - either session-specific or default.
        
        Args:
            session_id: Optional session ID to get session-specific prompt
            reset: If True, resets to default prompt for the session
        """
        if not hasattr(self, 'rag_chain') or not self.rag_chain:
            return ""

        # Store default prompt if not already stored
        self._store_default_system_prompt()

        if not session_id:
            # Return default/updated prompt from database
            try:
                with self.driver.session() as session:
                    result = session.run(
                        "MATCH (dp:DefaultPrompt {id: 'default'}) RETURN dp.baseline as baseline, dp.updated as updated"
                    ).single()
                    if result:
                        if reset:
                            # On reset, return baseline only and clear updated prompt
                            baseline = result.get("baseline", "")
                            if baseline:
                                # Clear the updated prompt when resetting
                                session.run(
                                    """
                                    MATCH (dp:DefaultPrompt {id: 'default'})
                                    SET dp.updated = NULL
                                    RETURN dp.baseline as baseline
                                    """
                                )
                                # Update chain to use baseline
                                full_template = f"{baseline.strip()}\n\nContext from database:\n{{context}}\n\nPrevious conversation:\n{{chat_history}}\n\nUser Question: {{question}}\n\nAnswer:"
                                try:
                                    new_prompt_template = PromptTemplate(template=full_template, input_variables=["context", "chat_history", "question"])
                                    self.rag_chain.combine_docs_chain.llm_chain.prompt = new_prompt_template
                                except Exception:
                                    logger.error("Error updating chain prompt on reset")
                                return baseline
                            else:
                                logger.error("No baseline prompt found for reset")
                                
                        # For normal get, prefer updated over baseline
                        chosen = result.get("updated") or result.get("baseline")
                        if chosen:
                            return chosen
            except Exception as e:
                logger.error(f"Error retrieving default prompt: {str(e)}")

            # Fallback to prompt from chain if database retrieval fails
            full_template = self.rag_chain.combine_docs_chain.llm_chain.prompt.template
            return full_template.split("Answer:")[0].rstrip()

        try:
            with self.driver.session() as session:
                if reset:
                    # Get baseline prompt
                    default_result = session.run(
                        "MATCH (dp:DefaultPrompt {id: 'default'}) RETURN dp.baseline as baseline"
                    ).single()

                    if default_result and default_result.get("baseline"):
                        # Update session with baseline prompt
                        session.run(
                            """
                            MATCH (s:Session {id: $id})
                            SET s.system_prompt = $prompt
                            """,
                            id=session_id,
                            prompt=default_result.get("baseline")
                        )
                        return default_result.get("baseline")
                
                # Get session-specific prompt
                result = session.run(
                    "MATCH (s:Session {id: $id}) RETURN s.system_prompt as prompt",
                    id=session_id
                ).single()
                
                if result and result["prompt"]:
                    return result["prompt"]
                
                # If no session prompt exists, get and set baseline or updated prompt
                default_result = session.run(
                    "MATCH (dp:DefaultPrompt {id: 'default'}) RETURN dp.baseline as baseline, dp.updated as updated"
                ).single()

                if default_result:
                    chosen = default_result.get("updated") or default_result.get("baseline")
                    if chosen:
                        # Set session prompt to chosen (prefer updated)
                        session.run(
                            """
                            MATCH (s:Session {id: $id})
                            SET s.system_prompt = $prompt
                            """,
                            id=session_id,
                            prompt=chosen
                        )
                        return chosen
                
        except Exception as e:
            logger.error(f"Error retrieving session prompt: {str(e)}")

        # Final fallback to chain prompt
        full_template = self.rag_chain.combine_docs_chain.llm_chain.prompt.template
        return full_template.split("Answer:")[0].rstrip()
        
    def update_qa_prompt(self, new_prompt: str, session_id: Optional[str] = None) -> bool:
        try:
            if not new_prompt or not new_prompt.strip():
                raise ValueError("Prompt cannot be empty")

            # Determine the full template
            if "{context}" in new_prompt and "{chat_history}" in new_prompt and "{question}" in new_prompt:
                full_template = new_prompt
            else:
                full_template = f"{new_prompt.strip()}\n\nContext from database:\n{{context}}\n\nPrevious conversation:\n{{chat_history}}\n\nUser Question: {{question}}\n\nAnswer:"

            # Validate the template format
            try:
                new_prompt_template = PromptTemplate(template=full_template, input_variables=["context", "chat_history", "question"])
            except Exception as e:
                raise ValueError(f"Invalid prompt format: {str(e)}")

            # Update the chain with the new prompt
            if not hasattr(self, 'rag_chain') or not self.rag_chain:
                logger.error("RAG chain not initialized. Call createRAG() first.")
                return False

            # Store the prompt
            try:
                with self.driver.session() as session:
                    if session_id:
                        # Update session-specific prompt
                        session.run(
                            """
                            MATCH (s:Session {id: $id})
                            SET s.system_prompt = $prompt
                            """,
                            id=session_id,
                            prompt=new_prompt
                        )
                    else:
                        # Store the updated prompt while preserving baseline
                        result = session.run(
                            """
                            MERGE (dp:DefaultPrompt {id: 'default'})
                            ON CREATE SET dp.baseline = $baseline
                            SET dp.updated = $prompt
                            RETURN dp.baseline as baseline, dp.updated as updated
                            """,
                            prompt=new_prompt,
                            baseline=self.rag_chain.combine_docs_chain.llm_chain.prompt.template.split("Answer:")[0].rstrip()
                        ).single()
                        
                        if result:
                            logger.info(f"Stored prompts - Baseline: {bool(result.get('baseline'))}, Updated: {bool(result.get('updated'))}")
                        
                        # Update the live chain to use the new prompt immediately
                        self.rag_chain.combine_docs_chain.llm_chain.prompt = new_prompt_template
                        
            except Exception as e:
                logger.error(f"Error storing prompt: {str(e)}")
                return False
            
            logger.info(f"QA prompt successfully updated for {'session ' + session_id if session_id else 'default'}")
            return True
            
        except ValueError as e:
            # Re-raise ValueError to be handled by the API layer
            raise e
        except Exception as e:
            logger.error(f"Error updating QA prompt: {str(e)}")
            return False

    def close(self):
        """Clean up resources."""
        if self.driver:
            self.driver.close()
