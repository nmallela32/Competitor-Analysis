from datetime import date
import hashlib
import json
from logging import getLogger, Logger, config as logging_config
import os
from pathlib import Path
import sys, subprocess, glob
from typing import Dict, List

from dotenv import load_dotenv, find_dotenv

from cicore.v1 import getOutPath, CATEGORY_FILE_MAP, CATEGORY_DEALS, \
    CATEGORY_DEVICES, CATEGORY_PLANS, CATEGORY_DEVICES_PROMOS, set_image_based, is_image_based,\
    setDeviceFilters

from .agent import Agent
from .att import CARRIER as ATT
from .att import device_promo_scraper as attDevicesPromoScraper
from .tmobile import CARRIER as TMOBILE
from .tmobile import device_promo_scraper as tmobileDevicesPromoScraper
from .verizon import CARRIER as VERIZON
from .verizon import device_promo_scraper as verizonDevicesPromoScraper
from sys import exc_info

locations:List[Dict] | None = None

logger:Logger = getLogger(__name__)


class Loader:

    def load_locations(self, excel_file_path="/app/topsites.xslx") -> List[Dict]:
        """Load location data from Excel file"""
        try:
            import pandas as pd
            df = pd.read_excel(excel_file_path)
            
            locations = []
            for _, row in df.iterrows():
                # Use the separate City and State columns from updated Excel
                city = str(row.get('City', '')).strip()
                state = str(row.get('State', '')).strip()
                zip_code = str(row.get('ZIP Code', '')).strip()
                full_address = str(row.get('Addresses', '')).strip()
                
                # Extract area code from zip code (first 3 digits) as approximation
                area_code = zip_code[:3] if len(zip_code) >= 3 else ""
                
                try:
                    lat, long = float(row.get("Latitude", None)), float(row.get("Longitude", None))
                except:
                    # even if one of the value is improper/not available, treat both as improper/not available
                    lat, long = 42.0000, -93.5000  # latitude, longitude of somehwere in iowa, treat it as center of US

                location = {
                    "area_code": area_code,
                    "city": city,
                    "state": state,
                    "zip_code": zip_code,
                    "latitude": lat,
                    "longitude": long,
                    "area_name": f"{city}, {state}" if city and state else "",
                    "address": full_address if full_address and full_address != 'nan' else f"{city}, {state} {zip_code}".strip()
                }
                
                # Only add locations with valid city/state data
                if city and state and city != 'nan' and state != 'nan':
                    locations.append(location)
            
            logger.info(f"Loaded {len(locations)} locations from excel file")
            return locations
        
        except Exception as e:
            logger.error(f"Error loading Excel file: {excel_file_path}", e)
            # Fallback to default locations if Excel loading fails
            # return self.get_default_locations()
            raise
    
    def get_default_locations(self):
        """Fallback default locations if Excel loading fails"""
        from .locations import default_locations
        return default_locations
    
    def run(self, cmd, working_dir, log_path: Path) -> int:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as log:
            log.write(f"$ {' '.join(cmd)}\n\n"); log.flush()
            proc = subprocess.Popen(cmd, cwd=str(working_dir),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in proc.stdout:
                sys.stdout.write(line); log.write(line)
            proc.wait()
            return proc.returncode
    
    def sha1(self, s: str) -> str:
        return hashlib.sha1(s.encode("utf-8")).hexdigest()
        
    def latest(self, pattern: str) -> str | None:
        files = sorted(glob.glob(str(pattern)), key=lambda p: os.path.getmtime(p), reverse=True)
        return files[0] if files else None
    
    def latestDir(self, dir: str) -> str | None:
        outputs_dir = Path(dir)
        subdirs = [d for d in outputs_dir.iterdir() if d.is_dir()]
        if not subdirs:
            raise FileNotFoundError(f"No directories found inside {outputs_dir}")
        latest_dir = max(subdirs, key=lambda d: d.stat().st_mtime)
        return latest_dir

    def _getLocations(self):
        locations = self.load_locations(os.getenv("CI_TOPSITES_XLSX", "/app/topsites.xlsx"))
        if not locations:
            raise SystemError("locations not loaded")
        return locations

    def _extractPlans(self, locations:List[Dict], agent:Agent, runDate:date, excludedCarriers:List[str]=[]):
        logger.info(f"Extracting plans from all carriers except {excludedCarriers} across {len(locations)} locations... {runDate}")
        all_plans, using_sample_data = agent.extract_all_plans(locations, runDate, excludedCarriers)
        logger.info(f"Extraction complete. {runDate} {using_sample_data}")
        logger.info("Saving plans to database...")
        agent.save_plans_to_neo4j(all_plans)
        logger.info(f"Total Plans Extracted, {len(all_plans)}")
        logger.info(f"Locations Analyzed {len(locations)}")  # type: ignore
        service_plans = [p for p in all_plans if p.get('plan_type') == 'service']
        avg_price = sum(p['price'] for p in service_plans) / len(service_plans)
        logger.info(f"Avg Service Plan: ${avg_price:.2f}/mo")

    # method to extract devices and linked promos for carrier with the given scrapper
    def extractPromosDevices(self, cities, locations, category, agent: Agent, carrier):
        scrapers = {
            ATT: (attDevicesPromoScraper, "https://www.att.com/buy/phones/"),
            TMOBILE: (tmobileDevicesPromoScraper, "https://www.t-mobile.com/cell-phones"),
            VERIZON: (verizonDevicesPromoScraper, "https://www.verizon.com/smartphones/"),
        }
        if is_image_based():
            from .att import r_device_promo_scraper_img as adps
            from .tmobile import r_device_promo_scraper_img as tdps
            from .verizon import r_device_promo_scraper_img as vdps
            scrapers = {
                ATT: (adps, "https://www.att.com/buy/phones/"),
                TMOBILE: (tdps, "https://www.t-mobile.com/cell-phones"),
                VERIZON: (vdps, "https://www.verizon.com/smartphones/"),
            }
        scraper, url = scrapers.get(carrier, (None, None))
        if not scraper:
            logger.warning(f"Scraper not implemented for {carrier}, skipping")
            return
        logger.info(f"{carrier} {category} scrapping with {scraper}")
        logger.info(f"Scraping {carrier} {category}... starting")
        useProxy = os.getenv("CI_USE_PROXY", "false").lower() == "true"
        deviceVariants, devicePromotions = None, None
        for city in cities:
            try:
                location = next((loc for loc in locations if loc.get("city") == city), None)
                if not location:
                    logger.warning(f"Location not found for city {city}, skipping")
                    continue
                plans, deviceVariants, devicePromotions = scraper.scrape(url, city, location)
                for deviceVariant in deviceVariants:
                    self._generateIdForDevice(deviceVariant)
                for devicePromotion in devicePromotions:
                    self._generateIdForDeal(devicePromotion)
                # if plans:
                #     agent.save_plans_to_neo4j(plans)
                agent.save_deals_to_neo4j(devicePromotions, location)
                agent.save_devices_to_neo4j(deviceVariants, location)
                if not useProxy:
                    # same data will come across cities since we aren't use any residential proxy
                    # so break and just reuse the same data to save across multiple cities
                    for otherCity in cities:
                        if otherCity != city:
                            otherLocation = next((loc for loc in locations if loc.get("city") == otherCity), None)
                            if not otherLocation:
                                logger.warning(f"Location not found for city {otherCity}, skipping")
                                continue
                            if plans:
                                agent.save_plans_to_neo4j(plans)
                            agent.save_deals_to_neo4j(devicePromotions, otherLocation)
                            agent.save_devices_to_neo4j(deviceVariants, otherLocation)
                    break
            except Exception as e:
                logger.error(f"Error scraping {carrier} {category} for {city} {repr(e)}", e)
            finally:
                logger.info(f"Scraping {carrier} {category} {city}... finished")
        if not useProxy:
            # if not using proxy, copy the same data over to every city
            # ignore the first city as it is already done
            for city in cities[1:]:
                location = next((loc for loc in locations if loc.get("city") == city), None)
                if not location:
                    logger.warning(f"Location not found for city {city}, skipping")
                    continue
                if devicePromotions:
                    agent.save_deals_to_neo4j(devicePromotions, location)
                if deviceVariants:
                    agent.save_devices_to_neo4j(deviceVariants, location)

    def extractData(self, category:str, agent: Agent, runDate:date):
        locations = self._getLocations()

        def _limitLocations(locations) -> List[Dict]:
            limit = int(os.getenv("CI_LIMIT_LOCATION", "-1").strip())
            if limit > 0 and len(locations) > limit:
                d = {}
                for l in locations:
                    c = l['city'].strip().lower()
                    if not d.get(c, None):
                        d[c] = l
                cities = sorted(d.keys())[:limit]
                locations = [d[c] for c in cities]  # d.values()
                logger.info(f"Loaded locations {cities} from excel file")
                logger.info(f"Pruned to {len(locations)} locations from excel file")
            return locations

        locations = _limitLocations(locations)
        try:
            logger.info(f"Processing for {[v['city'] for v in locations]} cities")
            if CATEGORY_PLANS == category:
                # sk changed on 14/Oct/2025 excluded carrier as att_scraper 
                # scraps plan details for att too
                # so here only do for tmobile & verizon
                self._extractPlans(locations, agent, runDate, [])
            elif CATEGORY_DEVICES_PROMOS == category:
                # introduced a new category dp this collects devices and deals together
                cities = set([l['city'] for l in locations])
                cities = sorted(list(cities))
                logger.info(f"Data extraction for {category} for {cities}")
                self.extractPromosDevices(cities, locations, category, agent, ATT)
                self.extractPromosDevices(cities, locations, category, agent, TMOBILE)
                self.extractPromosDevices(cities, locations, category, agent, VERIZON)
            elif category in ("devices", "deals"):
                # the old approach which collected deals and devices separately
                # it wasn't collecting all the information and so code is now moving to
                # dp approach (refer above category)
                cities = set([l['city'] for l in locations])
                cities = sorted(list(cities))
                logger.warning(f"Data extraction for {category} for {cities} not run. superseded")
                # self._extractDealsDevices(cities, locations, category, agent, tmobileScraper, TMOBILE)
                # self._extractDealsDevices(cities, locations, category, agent, attScraper, ATT)
                # self._extractDealsDevices(cities, locations, category, agent, verizonScraper, VERIZON)
            else:
                raise ValueError(f"{category} not recognized")
            
        except Exception as e:
            logger.error(f"An error occurred in extractData {e}")
            raise

    def _generateIdForDeal(self, deal):
        deal_id_input = "|".join([deal.get('carrier', ""),
                deal.get('name', ""), deal.get('brand', ""), deal.get('model', "")])
        deal['deal_key'] = self.sha1(deal_id_input)
        return deal

    def _generateIdForDevice(self, phone):
        phone_id_input = "|".join([phone.get('carrier', ""),
                phone.get('category', ""),
                phone.get('brand', ""),
                phone.get('model', ""),
                phone.get('storage', ""),
                phone.get('color', "")])
        phone['variant_key'] = self.sha1(phone_id_input)
        return phone
    
    def _extractDealsDevices(self, cities, locations, category, agent, scrapper, carrier, output_files=CATEGORY_FILE_MAP):
        logger.info(f"Scraping {carrier} {category}... starting")
        scrapper.scrapeForCategory(cities, category)
        logger.info(f"Scraping {carrier} {category}... complete")
        for city in cities:
            location = next((loc for loc in locations if loc.get("city") == city), None)
            rootPath = getOutPath(carrier, category, city)
            filePath = os.path.join(rootPath, output_files[category])
            if os.path.exists(filePath):
                with open(filePath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if category == CATEGORY_DEALS:
                    for deal in data:
                        self._generateIdForDeal(deal)
                    agent.save_deals_to_neo4j(data, location)
                if category == CATEGORY_DEVICES:
                    for phone in data:
                        self._generateIdForDevice(phone)
                    agent.save_devices_to_neo4j(data, location)
        logger.info(f"Saving {carrier} {category}... complete")


def _parse_arguments():
    from argparse import ArgumentParser
    import sys
    parser = ArgumentParser(
        description="A script that runs a server with specified configurations."
    )

    choices = ['debug', 'info', 'warning', 'error', 'critical']
    choices.extend([s.upper() for s in choices])

    parser.add_argument(
        '--loglevel',
        type=str,
        default='info',
        choices=choices,
        help="The logging level for the server."
    )

    _valid_categories = frozenset([CATEGORY_DEALS, CATEGORY_DEVICES, CATEGORY_PLANS, CATEGORY_DEVICES_PROMOS])

    def categories(argument):
        if not argument or not (argument := argument.strip()):
            raise ValueError(argument)
        values = [v.strip().lower() for v in argument.split(",") if v and v.strip().lower() in _valid_categories]
        if not values:
            raise ValueError(argument)
        return values
    
    parser.add_argument(
        "--categories",
        type=categories,
        help=f"The values for which data is to be collected, a csv or one value of {_valid_categories}"
    )

    parser.add_argument(
        "--imagebased",
        action="store_true",
        help="Should the approach to scrap be image based rather than simulating user actions (experimental). " \
            "Overrides CI_IMAGE_BASED flag value set at OS environment level with true if this flag is present"
    )

    parser.add_argument(
        "--devicefilters",
        type=setDeviceFilters,
        help="A | separated string of , separated strings used to filter device URLs.  iphone,17|galaxy,s25 for example "\
            "will filter device URLs to those that contain iphone/17 and galaxy/s25.  all else will be not processed, "\
            "all comparisons will be case insensitive.  empty strings will be ignored"
    )
    # Parse the arguments from the command line
    args = parser.parse_args(sys.argv[1:])
    return args


STATUS_IN_PROCESS = "in process"
STATUS_DONE = "done"
STATUS_ERRORED = "errored"
CI_RERUN_EXTRACT = "CI_RERUN_EXTRACT"
ENCODING_UTF8 = "utf-8"


def _check_prerequisites():
    from ciutils.v1.utils import check_neo4j_availability
    check_neo4j_availability(os.getenv("NEO4J_HTTP_URL", "http://127.0.0.1:7474"))


def _check_status(agent:Agent, rerun, category, key):
    statuses = agent.get_scraper_status(category)
    if rerun:
        logger.warning(f"{CI_RERUN_EXTRACT} is set to true. Extract will rerun except for status {STATUS_IN_PROCESS}")
    status = statuses.get(key, None)
    # if status is not set (means not run at all)
    # or if rerun is set to true and status is not STATUS_IN_PROCESS, i.e errored/done
    must_run = status is None or (rerun and status not in (STATUS_IN_PROCESS))
    return must_run, statuses, status


def _main(args):
    rerun = os.getenv(CI_RERUN_EXTRACT, "").lower() == "true"
    _check_prerequisites()
    agent = Agent(os.getenv("NEO4J_URI", "bolt://neo4j:7687"),
                os.getenv("NEO4J_USERNAME", "neo4j"),
                os.getenv("NEO4J_PASSWORD", "neo4jpwd"))
    statuses = {}
    # args.categories = []
    runDate:date = date.today()
    statusKey:str = runDate.isoformat()
    for category in args.categories:
        logger.info(f"Processing {category} of {args.categories}, rerun={rerun}, statusKey={statusKey}")
        must_run, statuses, status = _check_status(agent, rerun, category, statusKey)
        logger.info(f"{must_run}, {status}, {statuses}")
        # now save status 
        if must_run:
            try:
                status = statuses[statusKey] = STATUS_IN_PROCESS
                logger.info(f"/{category}/ on /{statusKey}/ is /{status}/, CI_RERUN_EXTRACT is /{rerun}/")
                agent.upsert_scraper_status(category, statuses)
                loader = Loader()
                
                loader.extractData(category, agent, runDate)
                
                status = statuses[statusKey] = STATUS_DONE
                logger.info(f"/{category}/ on /{statusKey}/ is /{status}/, CI_RERUN_EXTRACT is /{rerun}/")
            except Exception as e:
                status = statuses[statusKey] = STATUS_ERRORED
                logger.error(f"errored /{category}/ on /{statusKey}/ is /{status}/, CI_RERUN_EXTRACT is /{rerun}/", exc_info=True)
            finally:
                logger.info(f"{must_run}, {status}, {statuses}")
                agent.upsert_scraper_status(category, statuses)
        else:
            logger.warning(f"/{category}/ on /{statusKey}/ is /{status}/, CI_RERUN_EXTRACT is /{rerun}/")
    agent.create_enhanced_vector_index(date.fromisoformat(max((k for k, v in statuses.items() if v == "done"), default=statusKey)))


def _asLoggingConfig(rootLevel, *, consoleLevel=None, fileLevel=None, disable=False):
    CI_LOG_DIR = os.getenv("CI_LOG_DIR", "./logs")
    CI_LOG_DIR = f"{CI_LOG_DIR}/{date.today().isoformat()}"
    os.makedirs(CI_LOG_DIR, exist_ok=True)
    return {
        "version": 1,
        "disable_existing_loggers": disable,
        "formatters": {
            "console": {
                "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            },
            "file": {
                "format": "%(asctime)s|%(name)s|%(levelname)s|%(message)s"
            }
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "level": consoleLevel or rootLevel,
                "formatter": "console",
                "stream": "ext://sys.stdout"
            },
            "file": {
                "class": "logging.handlers.RotatingFileHandler",
                "level": fileLevel or rootLevel,
                "formatter": "file",
                "filename": f"{CI_LOG_DIR}/ciapp.log",
                "maxBytes": 32 * 1024 * 1024,
                "backupCount": 12,
                "encoding": "utf8",
                "mode": "a"
            }
        },
        "root": {
            "level": rootLevel,
            "handlers": ["console", "file"]
        }
    }


if __name__ == "__main__":
    env = find_dotenv(os.getenv("CI_ENV_WINDOWS_FILE", ".env"))
    load_dotenv(env, verbose=True, override=True)
    args = _parse_arguments()
    
    if args.imagebased:
        # set the environment value to true
        # if the user wants to directly control with os level
        # environment, leave the value undisturbed
        # basically this overrides the os level environment value
        logger.info(f"CI_IMAGE_BASED is being overriden to true from {os.getenv('CI_IMAGE_BASED', None)}")
        set_image_based(True)
    else:
        logger.info(f"CI_IMAGE_BASED is {os.getenv('CI_IMAGE_BASED', None)}")

    logging_config.dictConfig(_asLoggingConfig(args.loglevel.upper()))
    logger = getLogger(__name__)
    logger.info(f"Using {args}, {os.getenv('NEO4J_HTTP_URL', None)} and {os.getenv('NEO4J_URI', None)}")
    _main(args)
