from datetime import date, datetime
from logging import getLogger
from logging.config import dictConfig
import os

from dotenv import find_dotenv, load_dotenv

from cicore.v1.commons import Category, Carrier, getCrawler, \
    getCarrierConfig, getLocations
from cicore.v1.crawlerapi import AbstractCrawler


def _parse_arguments():
    from argparse import ArgumentParser
    import sys
    parser = ArgumentParser(
        description="A script that runs a server with specified configurations."
    )

    def categories(argument):
        if not argument or not (argument := argument.strip()):
            raise ValueError(argument)
        values = set()
        invalids = set()
        for v in argument.split(","):
            if not v or not v.strip():
                continue
            try:
                values.add(Category[v.strip().upper()])
            except:
                invalids.add(v)
        if invalids:
            print(f"Ignoring invalid values for categories: {invalids}")
        if not values:
            raise ValueError(invalids)
        return values
    
    parser.add_argument(
        "categories",
        type=categories,
        # required=True,
        help=f"The values for which data is to be collected, a csv or one value of {[c.name.lower() for c in Category]}"
    )

    def carriers(argument):
        if not argument or not (argument := argument.strip()):
            raise ValueError(argument)
        values = set()
        invalids = set()
        for v in argument.split(","):
            if not v or not v.strip():
                continue
            try:
                values.add(Carrier[v.strip().upper()])
            except:
                invalids.add(v)
        if invalids:
            print(f"Ignoring invalid values for carriers: {invalids}")
        if not values:
            raise ValueError(invalids)
        return values

    parser.add_argument(
        "carriers",
        type=carriers,
        # required=True,
        help=f"The values for which data is to be collected, a csv or one value of {[c.name.lower() for c in Carrier]}"
    )

    def parsedevicefilter(argument):
        filters = set()
        if not argument or not argument.strip():
            return filters
        for f in argument.strip().split("|"):
            filters.add(tuple([part.strip().lower() for part in f.split(",") if part and part.strip()]))
        return frozenset(filters)
    
    parser.add_argument(
        "--devicefilters",
        type=parsedevicefilter,
        help="A | separated string of , separated strings used to f device URLs.  iphone,17|galaxy,s25 for example "\
            "will f device URLs to those that contain iphone/17 and galaxy/s25.  all else will be not processed, "\
            "all comparisons will be case insensitive.  empty strings will be ignored"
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

    parser.add_argument(
        '--limitlocations',
        type=int,
        default=-1,
        help="Limit the number of locations to the given value; <= 0 means no limit"
    )

    def useproxy(argument):
        os.environ["CI_USE_PROXY"] = str(argument.strip().lower() == "true" if argument else False).lower()
        return os.getenv("CI_USE_PROXY")

    parser.add_argument(
        '--useproxy',
        type=useproxy,
        default=False,
        help="Is a proxy to be used?  If set to true, the proxy parameters should have been specified in the environment"
    )

    # parser.add_argument(
    #     '--limitvariants',
    #     type=int,
    #     default=-1,
    #    help="Limit the number of device variants to the given value; <= 0 means no limit"
    # )
    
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


def _main(args):
    logger.info(f"Starting execution of {__name__} at {datetime.now()} for {args}")
    locations = getLocations(args.limitlocations)
    for carrier in args.carriers:
        crawler:AbstractCrawler = getCrawler(carrier)(args.categories, getCarrierConfig(carrier), "neo4j")
        kwargs = {
            "devicefilters": args.devicefilters or set()
        }
        crawler.crawl(locations, **kwargs)


def _asLoggingConfig(rootLevel, *, consoleLevel=None, fileLevel=None, disable=False):
    CI_LOG_DIR = os.getenv("CI_LOG_DIR", "./logs")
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


if __name__ == '__main__':
    env = find_dotenv(os.getenv("CI_ENV_WINDOWS_FILE", ".env"))
    load_dotenv(env, verbose=True, override=True)
    args = _parse_arguments()
    dictConfig(_asLoggingConfig(args.loglevel.upper()))
    logger = getLogger(__name__)
    _main(args)
