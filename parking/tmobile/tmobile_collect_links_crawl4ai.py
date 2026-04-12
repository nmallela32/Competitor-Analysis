#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import asyncio
import json
import os
import re
import time
import hashlib
import random
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse, urlunparse, parse_qs

from crawl4ai import AsyncWebCrawler, CrawlerRunConfig, BrowserConfig
from crawl4ai.async_crawler_strategy import AsyncPlaywrightCrawlerStrategy

# ------------------ Config ------------------

START_URL = "https://www.t-mobile.com/cell-phones"

# Match PDP pages like: https://www.t-mobile.com/cell-phone/<slug>
RE_PDP_ABS = re.compile(
    r"^https://www\.t-mobile\.com/cell-phone/[a-z0-9\-]+(?:\?.*)?$",
    re.IGNORECASE,
)

# Obvious non-PDP listing/hub paths to ignore
HUB_PATHS = {
    "/cell-phones", "/cell-phones/", "/cell-phones/brand/", "/cell-phones/deals",
    "/cell-phones/5g-phones", "/cell-phones/iphone", "/cell-phones/samsung",
    "/cell-phones/google", "/shop/phones",
}

# DEFAULT OUT DIR (now dynamic & overridable via --out)
DEFAULT_OUT_DIR = "outputs"

# Fallback PDP seeds in case listing is blocked
SEED_PDPS = [
    "https://www.t-mobile.com/cell-phone/apple-iphone-16-pro",
    "https://www.t-mobile.com/cell-phone/samsung-galaxy-s24-ultra",
    "https://www.t-mobile.com/cell-phone/google-pixel-9-pro",
]

# Realistic desktop UA
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# ------------------ Filename helpers ------------------

def unique_name(prefix: str, seed: str, ext: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    h6 = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:6]
    return f"{prefix}_{ts}_{h6}.{ext}"

# ------------------ Tracker ------------------

class Tracker:
    """Logs JSON lines to a file AND prints compact status to console."""
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(self.path, "w", encoding="utf-8").close()  # truncate each run

    def log(self, stage: str, **data):
        rec = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "stage": stage,
            **data,
        }
        line = json.dumps(rec, ensure_ascii=False)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        print(f"[{stage}] {json.dumps(data, ensure_ascii=False)}")  # console view

tracker = None  # set in run()

# ------------------ Helpers ------------------

def normalize_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    p = urlparse(u)
    if not p.scheme:
        u = urljoin(START_URL, u)
        p = urlparse(u)
    p = p._replace(scheme="https", fragment="")
    netloc = p.netloc.lower()
    if netloc.endswith(":80"):
        netloc = netloc[:-3]
    return urlunparse(p._replace(netloc=netloc))

def is_pdp(u: str) -> bool:
    u = normalize_url(u)
    if not u.startswith("https://www.t-mobile.com"):
        return False
    path = urlparse(u).path
    if path in HUB_PATHS:
        return False
    return bool(RE_PDP_ABS.match(u))

def extract_device_links(html: str) -> set[str]:
    out = set()
    if not html:
        return out

    # 1) anchors
    for href in re.findall(r"""href\s*=\s*["']([^"']+)["']""", html, flags=re.I):
        if "/cell-phone/" not in href:
            continue
        u = normalize_url(href)
        if is_pdp(u):
            out.add(u)

    # 2) absolute URLs anywhere (JSON/text)
    for m in re.finditer(
        r"https://www\.t-mobile\.com/cell-phone/[a-z0-9\-]+(?:\?[^\s'\"<>]*)?",
        html, flags=re.I
    ):
        u = normalize_url(m.group(0))
        if is_pdp(u):
            out.add(u)

    # 3) quoted JSON fields
    for m in re.finditer(
        r"""["']\s*(?:url|href)\s*["']\s*:\s*["'](\/cell-phone\/[a-z0-9\-]+[^"']*)["']""",
        html, flags=re.I
    ):
        u = normalize_url(m.group(1))
        if is_pdp(u):
            out.add(u)

    return out

def enumerate_pages_discovered(html: str) -> list[str]:
    pages = set()
    if html:
        # Querystring ?page= links
        for href in re.findall(r"""href\s*=\s*["']([^"']+)["']""", html, flags=re.I):
            if "/cell-phones" not in href:
                continue
            u = normalize_url(href)
            if not u.startswith(START_URL):
                continue
            q = parse_qs(urlparse(u).query)
            if "page" in q:
                try:
                    n = int(q["page"][0])
                    if 1 <= n <= 999:
                        pages.add(f"{START_URL}?page={n}")
                except:
                    pass
        # Numeric pagination text
        for n in re.findall(r">\s*(\d{1,3})\s*<", html):
            try:
                v = int(n)
                if 1 <= v <= 999:
                    pages.add(f"{START_URL}?page={v}")
            except:
                pass

    pages.add(START_URL)

    def pnum(u: str) -> int:
        return int(parse_qs(urlparse(u).query).get("page", ["1"])[0])

    return sorted(pages, key=pnum)

async def fetch_html(crawler: AsyncWebCrawler, url: str, verbose: bool,
                     retries: int = 3, base_wait_ms: int = 500) -> str:
    for attempt in range(1, retries + 1):
        try:
            bust = str(int(time.time() * 1000))
            target = url + ("&" if "?" in url else "?") + f"_={bust}"

            cfg = CrawlerRunConfig(
                wait_for="body",
                page_timeout=90000,  # a bit higher; T-Mobile can be slow
            )
            t0 = time.time()
            res = await crawler.arun(target, config=cfg)
            html = (
                getattr(res, "html", None)
                or getattr(res, "cleaned_html", None)
                or getattr(res, "raw_html", None)
                or getattr(res, "content", None)
                or ""
            )
            dt_ms = int((time.time() - t0) * 1000)
            sig = hashlib.sha1(html[:60000].encode("utf-8", "ignore")).hexdigest() if html else "EMPTY"
            if verbose:
                tracker.log("fetch.ok", url=url, ms=dt_ms, bytes=len(html), sig=sig, attempt=attempt)
            return html
        except Exception as e:
            tracker.log("fetch.err", url=url, attempt=attempt, error=str(e))
            if attempt == retries:
                raise
            await asyncio.sleep((base_wait_ms / 1000.0) * attempt + random.uniform(0.05, 0.25))
    return ""

# ------------------ Main runner ------------------

async def run(max_pages: int, verbose: bool, out_dir: str):
    # compute unique filenames per run inside out_dir
    seed = f"{START_URL}|{time.time()}"
    out_dir = out_dir.rstrip("/")

    out_txt  = os.path.join(out_dir, unique_name("tmobile_smartphones_urls", seed, "txt"))
    out_json = os.path.join(out_dir, unique_name("tmobile_smartphones_urls", seed, "json"))
    prog_log = os.path.join(out_dir, unique_name("tmobile_links_progress", seed, "jsonl"))

    os.makedirs(out_dir, exist_ok=True)

    global tracker
    tracker = Tracker(prog_log)
    tracker.log("init", start_url=START_URL, max_pages=max_pages, out_dir=out_dir)

    device_urls: set[str] = set()
    visited: list[str] = []

    browser = BrowserConfig(
        headless=True,
        user_agent=CHROME_UA,
    )
    strategy = AsyncPlaywrightCrawlerStrategy(browser_config=browser)

    async with AsyncWebCrawler(crawler_strategy=strategy) as crawler:
        tracker.log("listing.fetch", url=START_URL)
        try:
            html1 = await fetch_html(crawler, START_URL, verbose=verbose)
        except Exception as e:
            tracker.log("listing.fail", url=START_URL, error=str(e))
            html1 = ""

        page_urls = enumerate_pages_discovered(html1)

        if max_pages and len(page_urls) == 1:
            page_urls = [START_URL] + [f"{START_URL}?page={i}" for i in range(2, max_pages + 1)]

        if max_pages:
            def pnum(u: str) -> int:
                return int(parse_qs(urlparse(u).query).get("page", ["1"])[0])
            page_urls = sorted(set(page_urls), key=pnum)[:max_pages]

        tracker.log("listing.pages", count=len(page_urls), pages=page_urls)

        html_cache = {START_URL: html1}

        for idx, url in enumerate(page_urls, 1):
            tracker.log("page.begin", idx=idx, total=len(page_urls), url=url)
            html = html_cache.get(url)
            if html is None:
                try:
                    html = await fetch_html(crawler, url, verbose=verbose)
                except Exception as e:
                    tracker.log("page.fetch.fail", idx=idx, url=url, error=str(e))
                    html = ""
            visited.append(url)

            before = len(device_urls)
            found = extract_device_links(html)
            device_urls |= found
            tracker.log("page.end", idx=idx, added=len(device_urls) - before, total=len(device_urls))

        if not device_urls:
            tracker.log("fallback.seed.begin", seeds=len(SEED_PDPS))
            for u in SEED_PDPS:
                if is_pdp(u):
                    device_urls.add(u)
            tracker.log("fallback.seed.end", total=len(device_urls))

    # ------------------ Outputs ------------------

    with open(out_txt, "w", encoding="utf-8") as f:
        for u in sorted(device_urls):
            f.write(u + "\n")

    payload = {
        "urls": sorted(device_urls),
        "manifest": {
            "start_url": START_URL,
            "pages_visited": visited,
            "count": len(device_urls),
            "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    }
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    tracker.log(
        "done",
        devices=len(device_urls),
        pages=len(visited),
        txt=out_txt,
        json=out_json,
        progress_log=prog_log,
    )

    print(f"[OK] Devices: {len(device_urls)} | Pages visited: {len(visited)}")
    print(f"TXT : {out_txt}")
    print(f"JSON: {out_json}")
    print(f"LOG : {prog_log}")

# ------------------ CLI ------------------

def main():
    ap = argparse.ArgumentParser(description="Collect T-Mobile smartphone PDP links with Crawl4AI (robust)")
    ap.add_argument("--max-pages", type=int, default=0, help="Cap listing pages to probe (0 = auto)")
    ap.add_argument("--out", dest="out_dir", default=DEFAULT_OUT_DIR, help="Output directory (default: outputs)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    asyncio.run(run(args.max_pages, args.verbose, args.out_dir))

if __name__ == "__main__":
    main()
