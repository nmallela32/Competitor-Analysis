#!/usr/bin/env python3
"""
scrape_verizon_devices_links.py

Usage:
    python scrape_verizon_devices_links.py            # runs default (max_pages=10)
    python scrape_verizon_devices_links.py --max 6    # limit to 6 pages
    python scrape_verizon_devices_links.py --out outputs --max 6

Saves timestamped:
 - outputs/devices_<TIMESTAMP>.txt
 - outputs/devices_<TIMESTAMP>.json
 - outputs/manifest_<TIMESTAMP>.json
"""
import argparse
import requests
from bs4 import BeautifulSoup
import time
import json
import os
from datetime import datetime
from urllib.parse import urljoin, urlparse

# ------------- Config -------------
BASE_URL = "https://www.verizon.com/smartphones/"
DEFAULT_MAX_PAGES = 10
USER_AGENT = "smart-crawl4ai-link-scraper/1.0 (+https://github.com/your-repo) Python-requests"
REQUEST_TIMEOUT = 15
SLEEP_BETWEEN = 1.0  # seconds (polite)
# -----------------------------------

def fetch_page(url):
    headers = {"User-Agent": USER_AGENT}
    try:
        r = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
        return r
    except Exception as e:
        print(f"[fetch_page] Exception for {url}: {e}")
        return None

def extract_links_from_listpage(html, base_url):
    """
    Extracts product links from the Verizon smartphones listing page.
    Strategy:
     - Find <a> tags that look like product PDP links (contain '/smartphones/' and not listing pages)
     - Filter duplicates and irrelevant anchors (e.g., anchors to sections)
    """
    soup = BeautifulSoup(html, "html.parser")
    anchors = soup.find_all("a", href=True)

    links = set()
    for a in anchors:
        href = a["href"].strip()
        if not href:
            continue
        # normalize relative links
        full = urljoin(base_url, href)
        parsed = urlparse(full)
        # keep only verizon domain and likely device pages under /smartphones/
        if parsed.netloc.endswith("verizon.com") and "/smartphones/" in parsed.path:
            # skip listing pages like /smartphones/ or /smartphones/page-2/
            # heuristic: product pages normally include a model slug and do not end with 'smartphones/' exactly
            if parsed.path.rstrip("/").lower().endswith("/smartphones"):
                continue
            # skip anchors and query-only links
            if parsed.fragment:
                # we still allow if the path looks like product page, ignore fragment
                pass
            # skip known pagination pattern
            if parsed.path.lower().startswith("/smartphones/page-"):
                continue
            links.add(full.split("?")[0].rstrip("/"))  # canonical-ish
    return links

def run(max_pages, out_dir):
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%SZ")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    collected = []
    seen = set()
    pages_scanned = []
    start_ts = time.time()

    for p in range(1, max_pages + 1):
        if p == 1:
            url = BASE_URL
        else:
            url = urljoin(BASE_URL, f"page-{p}/")
        print(f"[run] Fetching page {p}: {url}")
        r = fetch_page(url)
        pages_scanned.append(url)
        if r is None:
            print(f"[run] Failed to fetch {url}, stopping.")
            break
        if r.status_code == 404:
            print(f"[run] 404 for {url} — assuming no more pages. Stopping.")
            break
        if r.status_code >= 400:
            print(f"[run] HTTP {r.status_code} for {url} — stopping to avoid issues.")
            break

        links = extract_links_from_listpage(r.text, BASE_URL)
        new_links = 0
        for l in sorted(links):
            if l not in seen:
                seen.add(l)
                collected.append({"url": l, "scraped_at": datetime.utcnow().isoformat() + "Z"})
                new_links += 1
        print(f"[run] Found {len(links)} candidate links on page {p}, {new_links} new.")
        # small polite sleep
        time.sleep(SLEEP_BETWEEN)

        # heuristic stop: if page returned zero candidate links, might be end
        if len(links) == 0:
            print(f"[run] No candidate links found on page {p}, stopping.")
            break

    duration = time.time() - start_ts
    # outputs
    txt_path = os.path.join(out_dir, f"devices_{ts}.txt")
    json_path = os.path.join(out_dir, f"devices_{ts}.json")
    manifest_path = os.path.join(out_dir, f"manifest_{ts}.json")

    # write txt
    with open(txt_path, "w", encoding="utf-8") as f:
        for item in collected:
            f.write(item["url"] + "\n")

    # write json
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(collected, f, indent=2)

    # manifest
    manifest = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "timestamp": ts,
        "base_url": BASE_URL,
        "pages_scanned": pages_scanned,
        "total_links_found": len(collected),
        "output_txt": os.path.basename(txt_path),
        "output_json": os.path.basename(json_path),
        "duration_seconds": round(duration, 2),
        "user_agent": USER_AGENT,
        "notes": "Non-JS scraping. If counts look low, consider server-side rendering or verifying site structure. Respect robots.txt and TOS."
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print("\n--- SUMMARY ---")
    print(f"Saved {len(collected)} unique links")
    print(f"TXT -> {txt_path}")
    print(f"JSON -> {json_path}")
    print(f"MANIFEST -> {manifest_path}")
    return txt_path, json_path, manifest_path

def main():
    parser = argparse.ArgumentParser(description="Scrape Verizon smartphones product links (non-JS).")
    parser.add_argument("--max", "-m", type=int, default=DEFAULT_MAX_PAGES,
                        help=f"Max pages to try (default {DEFAULT_MAX_PAGES}). Set to 6 to match current site.")
    parser.add_argument("--out", "-o", type=str, default="outputs",
                        help="Output directory (default ./outputs)")
    args = parser.parse_args()
    run(args.max, args.out)

if __name__ == "__main__":
    main()
