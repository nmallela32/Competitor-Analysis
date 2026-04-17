import json
import logging
from logging import basicConfig, INFO, getLogger
import sys
import os

from argparse import ArgumentParser
from argparse import RawDescriptionHelpFormatter
from dotenv.main import load_dotenv
from cicore.v1.pwscrapper import getClass

logger = getLogger(__name__)

def csv_list(value): 
    return [v.strip() for v in value.split(',')]

def parse(program_license):
    # Setup argument parser
    parser = ArgumentParser(description=program_license, formatter_class=RawDescriptionHelpFormatter)
    parser.add_argument("-r", "--rerun", dest="rerun", action="store_true", help="to rerun even if already run.  default False")
    parser.add_argument("-c", "--carriers", dest="carriers", type=csv_list, help="Specifies carriers (att, tmobile, verizon, or all), comma-separated.")
    parser.add_argument("-t", "--categories", dest="categories", type=csv_list, help="Specifies data categories (devices, plans, deals, or all), comma-separated.")
    parser.add_argument("-o", "--output", dest="output", type=str, default="./output", help="Output folder path")
    parser.add_argument("-l", "--loglevel", dest="loglevel", type=str, default="INFO", help=f"Log level, defaults to INFO. valid values are INFO, DEBUG, WARNING, ERROR")
    args = parser.parse_args(sys.argv[1:])
    return args

def validate(argName:str, valid_values: tuple, values: list[str]) -> set[str]:
    if not values:
        raise ValueError(f"Invalid input for {argName}: {values}")
    selection_list = [item.strip().lower() for item in values if item]

    if len(selection_list) == 1 and selection_list[0] == 'all':
        return set(valid_values)
    try:
        selection_list.remove("all")
    except ValueError:
        pass

    for item in selection_list:
        if item not in valid_values:
            raise ValueError(f"Invalid selection for {argName}: '{item}'. Must be one of {valid_values} or 'all'.")

    return set(selection_list)


def main(): # IGNORE:C0111
    load_dotenv()
    try:
        args = parse("Carrier data scrappinng")
        carriers = validate("carriers", ("att", "tmobile", "verizon"), args.carriers)
        categories = validate("categories", ("deals", "devices", "plans"), args.categories)
        basicConfig(
            level=getattr(logging, args.loglevel.upper(), INFO),
            format='%(levelname)s: %(asctime)s - %(name)s - %(message)s',
            force=True
        )   
        logger.info(f"Processing for {carriers}")
        logger.info(f"Processing for {categories}")
        with open(os.getenv("CI_CITIES_CONFIG", "./cities.json")) as cif, \
            open(os.getenv("CI_CARRIERS_CONFIG", "./carriers.json")) as caf:
            ciconfig = json.loads(cif.read())
            caconfig = json.loads(caf.read())
        for carrier in carriers:
            config = caconfig.get(carrier, None)
            if not config:
                print(f"{carrier} not found in configs, skipping", file=sys.stderr)
                continue
            scrapperClass = getClass(config)
            for k, v in ciconfig.items():
                scrapper = scrapperClass(carrier, 
                        categories, 
                        config["pageConfigs"],
                        args.output,
                        config["headless"])
                scrapper.scrape(k, v)
        return 0
    except KeyboardInterrupt:
        ### handle keyboard interrupt ###
        return 0
    except Exception as e:
        print(f"{sys.argv[0]} : {repr(e)}", file=sys.stderr)
        import traceback 
        traceback.print_exc()
        return 2

if __name__ == "__main__":
    sys.exit(main())