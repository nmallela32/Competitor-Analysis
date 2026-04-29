#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
validate_tmobile_device_links.py  (CPO-inclusive, auto-input)

- Canonicalizes + dedupes candidate URLs (drops query/fragment)
- Keeps *all* PDPs (new + CPO/used)
- Tags each with `condition` and `is_cpo`
- Writes:
    outputs/devices_valid_<TS>.txt            (all valid PDPs)
    outputs/devices_valid_<TS>.json           (per-URL status + tags)
    outputs/devices_valid_new_<TS>.txt        (new-only queue)
    outputs/devices_valid_cpo_<TS>.txt        (CPO/used-only queue)  [only if >0 rows]
    outputs/manifest_<TS>.json                (summary)

Usage:
  # explicit file
  python validate_tmobile_device_links.py --in tmobile_smartphones_urls.txt --out outputs --sleep 0.6

  # auto-discover input (links_raw.txt / tmobile_links_raw.txt / newest outputs/*.txt)
  python validate_tmobile_device_links.py --out outputs
"""

import argparse
import json
import os
import re
import time
import glob
from datetime import datetime
from urllib.parse import urlparse, urlunparse
import requests
from bs4 import BeautifulSoup

DEFAULT_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
REQUEST_TIMEOUT = 15
SLEEP_BETWEEN = 0.5  # polite

# We exclude obvious list/compare/shop buckets but DO NOT exclude CPO terms
BLACKLIST_PATH_KEYWORDS = [
    "/cell-phones",          # listing hub + pagination
    "/compare", "/shop", "/deals", "/plans", "/trade", "tradein",
    "/accessories", "/tablets", "/wearables", "/watches", "/smartwatch",
    "/sim-card?", "/sim-card/"  # SIM card PDP isn't a phone; keep if you want by removing these
]

# heuristics to detect Certified-Pre-Owned or refurbished through URL or content
CPO_URL_HINTS = [
    "certified-pre-owned", "pre-owned", "renewed", "refurbished", "cpo"
]

SCHEMA_CONDITION_MAP = {
    "http://schema.org/NewCondition": "new",
    "https://schema.org/NewCondition": "new",
    "NewCondition": "new",
    "http://schema.org/UsedCondition": "used",
    "https://schema.org/UsedCondition": "used",
    "UsedCondition": "used",
    "http://schema.org/RefurbishedCondition": "refurbished",
    "https://schema.org/RefurbishedCondition": "refurbished",
    "RefurbishedCondition": "refurbished",
}

def canonicalize_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    p = urlparse(u)
    scheme = p.scheme or "https"
    path = p.path.rstrip("/")
    netloc = p.netloc.lower()
    return urlunparse((scheme, netloc, path, "", "", ""))

def is_blacklisted(path: str) -> (bool, str):
    low = (path or "").lower()
    for kw in BLACKLIST_PATH_KEYWORDS:
        if kw in low:
            return True, kw
    return False, ""

def fetch_page(url, ua=DEFAULT_USER_AGENT, timeout=REQUEST_TIMEOUT):
    try:
        return requests.get(url, headers={"User-Agent": ua}, timeout=timeout)
    except Exception:
        return None

def parse_jsonld_conditions(soup: BeautifulSoup):
    """Return ('new'|'used'|'refurbished'|'unknown', notes) from JSON-LD if possible."""
    ld_blocks = soup.find_all("script", type="application/ld+json")
    for s in ld_blocks:
        raw = s.string or ""
        if not raw.strip():
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            txt = raw.replace(" ", "")
            if '"@type":"Product"' in txt:
                for key, val in SCHEMA_CONDITION_MAP.items():
                    if key.replace(" ", "") in txt:
                        return val, "jsonld-sniff"
                return "unknown", "jsonld-product-no-condition"
            continue

        def inspect(obj):
            if not isinstance(obj, dict):
                return None
            ic = obj.get("itemCondition")
            if ic:
                if isinstance(ic, str):
                    return SCHEMA_CONDITION_MAP.get(ic, "unknown")
                if isinstance(ic, list):
                    for it in ic:
                        if isinstance(it, str) and it in SCHEMA_CONDITION_MAP:
                            return SCHEMA_CONDITION_MAP[it]
            t = obj.get("@type") or obj.get("type")
            if (t == "Product") or (isinstance(t, list) and any("Product" in str(x) for x in t)):
                return None
            return None

        if isinstance(payload, dict):
            graph = payload.get("@graph")
            if isinstance(graph, list):
                for node in graph:
                    res = inspect(node)
                    if res:
                        return res, "jsonld-graph"
            res = inspect(payload)
            if res:
                return res, "jsonld-root"
        elif isinstance(payload, list):
            for node in payload:
                if isinstance(node, dict):
                    res = inspect(node)
                    if res:
                        return res, "jsonld-list"
    return "unknown", "no-jsonld"

def looks_like_product(soup: BeautifulSoup):
    """Loose PDP heuristics for T-Mobile device pages."""
    ld = soup.find("script", type="application/ld+json")
    if ld and ("\"@type\":\"Product\"" in (ld.string or ld.text) or "Product" in (ld.string or ld.text)):
        return True, "jsonld-product"

    txt = (soup.get_text(" ", strip=True) or "").lower()
    if any(k in txt for k in [
        "full retail price", "key features", "specifications", "buy now", "add to cart", "trade-in"
    ]):
        return True, "text-markers"

    bc = soup.select("nav.breadcrumbs, ol.breadcrumb, nav[aria-label='breadcrumb']")
    if bc:
        return True, "breadcrumbs"

    if soup.find(string=re.compile(r"\$\d{2,4}")):
        return True, "price-regex"

    return False, "not-pdp"

def tag_condition(url: str, soup: BeautifulSoup):
    """Derive condition and is_cpo from JSON-LD + URL/text hints."""
    cond, note = parse_jsonld_conditions(soup)  # new/used/refurbished/unknown
    low_url = url.lower()
    is_cpo = any(h in low_url for h in CPO_URL_HINTS)

    txt = (soup.get_text(" ", strip=True) or "").lower()
    if "certified pre-owned" in txt or "pre-owned" in txt:
        is_cpo = True
        if cond == "unknown":
            cond = "used"
    if "refurbished" in txt or "renewed" in txt:
        is_cpo = True
        if cond == "unknown":
            cond = "refurbished"

    return cond, bool(is_cpo), note

def load_candidates(path: str):
    if path.lower().endswith(".json"):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "urls" in data:
            return data["urls"]
        elif isinstance(data, list):
            urls = []
            for item in data:
                if isinstance(item, str):
                    urls.append(item)
                elif isinstance(item, dict) and "url" in item:
                    urls.append(item["url"])
                elif isinstance(item, dict) and "link" in item:
                    urls.append(item["link"])
            return urls
        else:
            return []
    else:
        with open(path, "r", encoding="utf-8") as f:
            return [l.strip() for l in f if l.strip()]

def dedupe_candidates(urls):
    ordered = []
    seen = set()
    duplicate_count = 0
    for url in urls:
        canonical = canonicalize_url(url)
        if not canonical:
            continue
        if canonical in seen:
            duplicate_count += 1
            continue
        seen.add(canonical)
        ordered.append(canonical)
    return ordered, duplicate_count

def find_default_input() -> str:
    """
    Auto-discover a links file when --in is not provided.
    Priority:
      1) ./links_raw.txt
      2) ./tmobile_links_raw.txt
      3) newest *.txt under ./outputs/
    """
    candidates = [
        os.path.abspath("links_raw.txt"),
        os.path.abspath("tmobile_links_raw.txt"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            print(f"[auto] Using input file: {c}")
            return c

    newest = None
    try:
        txts = glob.glob(os.path.join("outputs", "*.txt"))
        if txts:
            newest = max(txts, key=os.path.getmtime)
    except Exception:
        newest = None

    if newest and os.path.isfile(newest):
        print(f"[auto] Using newest outputs/*.txt: {newest}")
        return newest

    raise FileNotFoundError(
        "No input provided and no default links file found.\n"
        "Looked for: ./links_raw.txt, ./tmobile_links_raw.txt, and newest ./outputs/*.txt\n"
        "Pass --in <file> to specify explicitly."
    )

def run(input_file, out_dir, user_agent, sleep_between, max_check=None):
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%SZ")
    os.makedirs(out_dir, exist_ok=True)

    raw = load_candidates(input_file)
    candidates, duplicate_count = dedupe_candidates(raw)

    validated = []
    start = time.time()
    total = len(candidates)

    for i, url in enumerate(candidates, 1):
        p = urlparse(url)
        blk, where = is_blacklisted(p.path)
        if blk:
            validated.append({
                "url": url, "valid": False, "status": "filtered", "notes": f"blacklist:{where}",
                "condition": "unknown", "is_cpo": False
            })
            print(f"[{i}/{total}] SKIP (blacklist) {url} ({where})")
            continue

        print(f"[{i}/{total}] GET {url}")
        r = fetch_page(url, ua=user_agent)
        if r is None:
            validated.append({"url": url, "valid": False, "status": "error", "notes": "fetch-exception",
                              "condition": "unknown", "is_cpo": False})
            time.sleep(sleep_between); continue
        if r.status_code >= 500 or r.status_code == 404:
            validated.append({"url": url, "valid": False, "status": r.status_code, "notes": "http-error",
                              "condition": "unknown", "is_cpo": False})
            time.sleep(sleep_between); continue

        soup = BeautifulSoup(r.text, "html.parser")
        is_prod, reason = looks_like_product(soup)
        if not is_prod:
            validated.append({"url": url, "valid": False, "status": r.status_code, "notes": reason,
                              "condition": "unknown", "is_cpo": False})
            time.sleep(sleep_between); continue

        cond, is_cpo, cond_note = tag_condition(url, soup)
        validated.append({
            "url": url,
            "valid": True,
            "status": r.status_code,
            "notes": f"{reason}; {cond_note}",
            "condition": cond,
            "is_cpo": bool(is_cpo)
        })

        time.sleep(sleep_between)
        if max_check and i >= max_check:
            break

    dur = time.time() - start

    # outputs
    ts_suffix = ts
    all_txt = os.path.join(out_dir, f"devices_valid_{ts_suffix}.txt")
    json_path = os.path.join(out_dir, f"devices_valid_{ts_suffix}.json")
    new_txt = os.path.join(out_dir, f"devices_valid_new_{ts_suffix}.txt")
    cpo_txt = os.path.join(out_dir, f"devices_valid_cpo_{ts_suffix}.txt")
    manifest_path = os.path.join(out_dir, f"manifest_{ts_suffix}.json")

    valid_all = [v for v in validated if v.get("valid")]
    valid_all_urls = [v["url"] for v in valid_all]

    # split queues
    valid_cpo_urls = [v["url"] for v in valid_all if v.get("is_cpo") or v.get("condition") in ("used", "refurbished")]
    valid_new_urls = [v["url"] for v in valid_all if v["url"] not in set(valid_cpo_urls)]

    with open(all_txt, "w", encoding="utf-8") as f:
        for u in valid_all_urls:
            f.write(u + "\n")
    with open(new_txt, "w", encoding="utf-8") as f:
        for u in valid_new_urls:
            f.write(u + "\n")
    # --- CHANGE: only write CPO file if it has rows (>0) ---
    cpo_written = False
    if len(valid_cpo_urls) > 0:
        with open(cpo_txt, "w", encoding="utf-8") as f:
            for u in valid_cpo_urls:
                f.write(u + "\n")
        cpo_written = True
    # -------------------------------------------------------
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(validated, f, indent=2)

    manifest = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "timestamp": ts_suffix,
        "input_file": os.path.basename(input_file),
        "input_rows": len(raw),
        "pages_checked": len(candidates),
        "duplicate_urls_removed": duplicate_count,
        "valid_all": len(valid_all_urls),
        "valid_new": len(valid_new_urls),
        "valid_cpo": len(valid_cpo_urls),
        "invalid": len(candidates) - len(valid_all_urls),
        "duration_seconds": round(dur, 2),
        "user_agent": user_agent,
        "blacklist_keywords": BLACKLIST_PATH_KEYWORDS,
        "cpo_url_hints": CPO_URL_HINTS
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print("\n--- SUMMARY ---")
    print(f"Input rows: {len(raw)}")
    print(f"Duplicate URLs removed: {duplicate_count}")
    print(f"Checked: {len(candidates)}")
    print(f"Valid (all): {len(valid_all_urls)}")
    print(f"  ↳ New:     {len(valid_new_urls)}")
    print(f"  ↳ CPO/Used:{len(valid_cpo_urls)}")
    print(f"TXT (all):  {all_txt}")
    print(f"TXT (new):  {new_txt}")
    if cpo_written:
        print(f"TXT (cpo):  {cpo_txt}")
    else:
        print(f"TXT (cpo):  (not created; 0 rows)")
    print(f"JSON:       {json_path}")
    print(f"MANIFEST:   {manifest_path}")

    return all_txt, json_path, manifest_path

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="input_file", required=False,
                   help="Input candidates (.txt/.json). If omitted, auto-discovers links_raw.txt / tmobile_links_raw.txt / newest outputs/*.txt")
    p.add_argument("--out", dest="out_dir", default="outputs", help="Output directory")
    p.add_argument("--user-agent", dest="user_agent", default=DEFAULT_USER_AGENT, help="User-Agent header")
    p.add_argument("--sleep", dest="sleep_between", default=SLEEP_BETWEEN, type=float, help="Sleep between requests")
    p.add_argument("--max-check", dest="max_check", default=None, type=int, help="Optional cap for quick tests")
    args = p.parse_args()

    input_file = args.input_file or find_default_input()
    run(input_file, args.out_dir, args.user_agent, args.sleep_between, args.max_check)

if __name__ == "__main__":
    main()
