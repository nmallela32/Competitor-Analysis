from logging import getLogger, Logger
from httpx import Client, ConnectTimeout

from time import sleep as time_sleep

from cicore.v1 import is_bypass_db_ops

def check_neo4j_availability(neo4j_http_url):
    if is_bypass_db_ops():
        return
    logger = getLogger(__name__)
    done = False
    with Client() as client:
        for count in range(10, 0, -1):
            try:
                response = client.get(neo4j_http_url, timeout=5.0)
                done = response.status_code == 200
            except:
                print(f"retry count {10-count} for {neo4j_http_url}")
                pass
            if done:
                break
            time_sleep(3.0)
    if not done:
        raise SystemError(f"neo4j {neo4j_http_url} not available")
    
