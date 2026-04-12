#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
T-Mobile PDP extractor (Playwright-only)
- Safely scopes chips to "Device storage sizes" and "Device colors"
- Excludes capacity chips from color list
- Accurate monthly parsing (dollar tied to '/month')
- Click-verification for variant chips to avoid stale reads
- Optionally clicks "Pay in full" to stabilize MSRP capture, then back to monthly
- Promo-aware pricing: marks as_low_as when bill credits apply and avoids false mismatches
- Emits per-variant rows similar to Verizon digests
- Auto-names output when --out points to a directory (slug + UTC timestamp + short hash)
- Per-variant in-stock detection (true/false/None) + availability snippet
- NEW (minimal tweak): if neither --url nor --in is provided, auto-detect newest validated links
  from outputs/devices_valid_new_*.txt or outputs/devices_valid_*.txt
"""

import argparse, json, os, re, hashlib, time, glob
from urllib.parse import urlparse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

VERBOSE = False
def vlog(msg: str):
    if VERBOSE:
        from time import strftime, localtime
        print(f"[{strftime('%H:%M:%S', localtime())}] {msg}", flush=True)

# ---------- regex helpers ----------
MONEY = re.compile(r"\$ ?(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)", re.I)
MONTHY_NEAR = re.compile(r"(\$[\d,]+\.\d{2})\s*(?:/|\bper\b)\s*month", re.I)
TERM_LINE = re.compile(r"(\d{2,3})\s*(?:mo|months?)", re.I)
FULL_LABEL = re.compile(r"full price", re.I)
CAPACITY_TOKEN = re.compile(r"^\s*(\d+(?:\.\d+)?)(TB|GB)\s*$", re.I)

# Availability cues (order matters: negatives first)
AVAIL_NEG = re.compile(
    r"\b(out[-\s]?of[-\s]?stock|sold\s*out|temporarily\s*unavailable|back[-\s]?order(?:ed)?|on\s*back\s*order|back\s*ordered|currently\s*on\s*back\s*order|delayed\s*shipping|estimated\s*ship\s*date)\b",
    re.I,
)
AVAIL_POS = re.compile(
    r"\b(in\s*stock|available(?:\s*now)?|ready\s*to\s*ship|ships\s*(?:today|now)|available\s*for\s*pickup)\b",
    re.I,
)
AVAIL_PRE = re.compile(
    r"\b(pre[-\s]?order|pre[-\s]?sale|coming\s*soon)\b",
    re.I,
)

def to_float(dollar: str) -> Optional[float]:
    try:
        return float(dollar.replace("$","").replace(",","").strip())
    except Exception:
        return None

def guard_full_price(v: Optional[float]) -> Optional[float]:
    if v is None: return None
    if v < 200.0 or v > 3000.0:  # filter fees/garbage
        return None
    return round(v, 2)

def guard_monthly(v: Optional[float]) -> Optional[float]:
    if v is None: return None
    if v < 0.0 or v > 200.0:
        return None
    return round(v, 2)

def short(s: str, n=420) -> str:
    s = (s or "").strip().replace("\n"," ")
    return s if len(s) <= n else s[:n-1] + "…"

# ---------- promo helper ----------
def is_promo_monthly(mv: Optional[float], term: Optional[int], fv: Optional[float]) -> bool:
    try:
        if mv is None or term is None or fv is None or fv <= 0:
            return False
        total = mv * term
        return total < 0.7 * fv
    except Exception:
        return False

# ---------- output auto-naming ----------
def slugify(s: str) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[^\w\-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s or "device"

def guess_slug_from_url(url: str) -> str:
    try:
        p = urlparse(url)
        base = os.path.basename(p.path.rstrip("/")) or p.netloc
        return slugify(base)
    except Exception:
        return "device"

def build_auto_outpath(out_arg: str, url: str, title: Optional[str]) -> str:
    if out_arg.lower().endswith(".json"):
        return out_arg
    out_dir = out_arg.rstrip("/")
    slug = slugify(title or "") or guess_slug_from_url(url)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    h6 = hashlib.md5(url.encode("utf-8")).hexdigest()[:6]
    fname = f"{slug}_{ts}_{h6}.json"
    return os.path.join(out_dir, fname)

# ---------- browser ----------
COOKIE_CANDIDATES = [
    "button:has-text('Accept')",
    "button:has-text('Agree')",
    "[aria-label*='Accept']",
    "[data-test*='accept']",
    "button:has-text('Got it')",
]

def open_pdp(url: str, timeout_ms: int = 35000):
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context(
        viewport={"width": 1320, "height": 1800},
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"),
        java_script_enabled=True,
        accept_downloads=False,
    )
    page = ctx.new_page()
    vlog(f"OPEN {url}")
    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

    for sel in COOKIE_CANDIDATES:
        try:
            page.locator(sel).first.click(timeout=700)
            page.wait_for_timeout(150)
            break
        except Exception:
            pass

    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass

    return pw, browser, ctx, page

# ---------- PDP text/sections ----------
def get_title_and_breadcrumbs(page):
    title, crumbs = None, []
    try:
        title = page.locator("h1").first.inner_text(timeout=3500).strip()
    except Exception:
        pass
    try:
        main_txt = page.locator("main").first.inner_text(timeout=3500)
        m = re.search(r"(Phones?\s*/\s*[^\n]+)", main_txt)
        if m:
            crumbs = [c.strip() for c in m.group(1).split("/") if c.strip()]
    except Exception:
        pass
    vlog(f"TITLE: {title or '(none)'}")
    if crumbs: vlog("BREADCRUMBS: " + " > ".join(crumbs))
    return title, crumbs

def get_price_snapshot(page) -> Dict[str, Optional[str]]:
    txt = ""
    try:
        txt = page.locator("main").first.inner_text(timeout=2500)
    except Exception:
        try:
            txt = page.content()
        except Exception:
            txt = ""
    monthly_line, full_line = None, None
    for line in txt.splitlines():
        s = line.strip()
        if not monthly_line and ("/month" in s.lower() or "per month" in s.lower()):
            if MONEY.search(s):
                monthly_line = s
        if not full_line and FULL_LABEL.search(s) and MONEY.search(s):
            full_line = s
        if monthly_line and full_line:
            break
    return {"monthly_line": monthly_line, "full_line": full_line}

def parse_prices(lines: Dict[str, Optional[str]]) -> Tuple[Optional[float], Optional[str], Optional[int], Optional[float], Optional[str]]:
    mv = None; md = None; term = None
    ml = lines.get("monthly_line") or ""
    mnear = MONTHY_NEAR.search(ml)
    if mnear:
        mv = guard_monthly(to_float(mnear.group(1)))
        md = ml.strip()
        t = TERM_LINE.search(ml)
        if t:
            try:
                term = int(t.group(1))
                if not (12 <= term <= 36): term = None
            except Exception:
                term = None
    else:
        dollars = re.findall(r"\$[\d,]+\.\d{2}", ml)
        if dollars:
            mv = guard_monthly(to_float(dollars[-1]))
            md = ml.strip()
            t = TERM_LINE.search(ml)
            if t:
                try:
                    term = int(t.group(1))
                    if not (12 <= term <= 36): term = None
                except Exception:
                    term = None

    fv = None; fd = None
    fl = lines.get("full_line") or ""
    m2 = MONEY.search(fl)
    if m2:
        fv = guard_full_price(to_float(m2.group(0)))
        if fv is not None:
            fd = fl.strip()

    return mv, md, term, fv, fd

# ---------- sections + chips ----------
def locate_section(page, heading_substr: str):
    heading = page.get_by_text(heading_substr, exact=False)
    el = heading.first
    try:
        container = el.locator("xpath=ancestor::*[self::section or self::div][1]")
        if container.count() == 0:
            container = el.locator("xpath=ancestor::*[self::section or self::div][2]")
        return container
    except Exception:
        return None

def read_chip_options(container, exclude_capacity_for_colors=False) -> List[Tuple[str, Any]]:
    if container is None:
        return []
    options: List[Tuple[str, Any]] = []
    candidates = [
        "[role='radio']",
        "button[role='radio']",
        "button[aria-pressed]",
        "[aria-checked]",
        "label:has(input[type='radio'])",
        "button",
    ]
    banned = {"Menu","My account","Login","Search","Plans","Deals","Coverage","Join Us","Cart"}
    seen = set()

    for sel in candidates:
        try:
            locs = container.locator(sel)
            cnt = locs.count()
        except Exception:
            continue

        cnt = min(cnt, 60) if cnt > 0 else 0
        for i in range(cnt):
            node = locs.nth(i)
            try:
                if node.is_hidden():
                    continue
                txt = (node.inner_text() or "").strip()
                if not txt:
                    continue
                if txt in banned:
                    continue
                if len(txt) > 40:
                    continue
                if exclude_capacity_for_colors and CAPACITY_TOKEN.match(txt):
                    continue
                key = txt.lower()
                if key in seen:
                    continue
                seen.add(key)
                options.append((txt, node))
            except Exception:
                continue
    return options

def safe_click(locator) -> bool:
    try:
        locator.scroll_into_view_if_needed(timeout=1000)
    except Exception:
        pass
    try:
        locator.click(timeout=1800, force=False)
        return True
    except Exception:
        try:
            locator.click(timeout=1800, force=True)
            return True
        except Exception:
            return False

def _is_selected_chip(node) -> bool:
    try:
        aria_checked = (node.get_attribute("aria-checked") or "").lower()
        aria_pressed = (node.get_attribute("aria-pressed") or "").lower()
        class_name = (node.get_attribute("class") or "").lower()
        return (
            aria_checked == "true"
            or aria_pressed == "true"
            or "selected" in class_name
            or "is-selected" in class_name
        )
    except Exception:
        return False

def click_and_verify(node, page, wait_ms: int = 600, retries: int = 3) -> bool:
    for _ in range(retries):
        if safe_click(node):
            page.wait_for_timeout(wait_ms)
            if _is_selected_chip(node):
                return True
        try:
            node.scroll_into_view_if_needed(timeout=800)
        except Exception:
            pass
    return False

def wait_price_change(page, prev: Dict[str, Optional[str]], timeout_ms: int = 4500):
    end = page.context._impl_obj._loop.time() + (timeout_ms / 1000.0)  # type: ignore
    while page.context._impl_obj._loop.time() < end:  # type: ignore
        page.wait_for_timeout(120)
        cur = get_price_snapshot(page)
        if (cur.get("monthly_line") != prev.get("monthly_line")) or (cur.get("full_line") != prev.get("full_line")):
            return cur
    return get_price_snapshot(page)

# ---------- availability detection ----------
def get_availability_snapshot(page) -> Tuple[Optional[bool], Optional[str], Optional[str]]:
    quick_checks = [
        "Back Ordered", "on back order", "estimated ship date",
        "Out of stock", "Sold out", "Temporarily unavailable",
        "In stock", "Available now", "Ready to ship", "Ships today", "Available for pickup",
        "Pre-order", "Pre order", "Coming soon",
    ]
    try:
        for phrase in quick_checks:
            loc = page.get_by_text(phrase, exact=False)
            if loc and loc.count() > 0 and loc.first.is_visible():
                sample = (loc.first.inner_text(timeout=800) or phrase).strip()
                if AVAIL_NEG.search(sample):
                    snippet = short(sample, 260)
                    return False, sample, snippet
                if AVAIL_PRE.search(sample):
                    snippet = short(sample, 260)
                    return None, sample, snippet
                if AVAIL_POS.search(sample):
                    snippet = short(sample, 260)
                    return True, sample, snippet
    except Exception:
        pass

    txt = ""
    for sel in ["main", "body", "html"]:
        try:
            txt = page.locator(sel).first.inner_text(timeout=2500)
            if txt and txt.strip():
                break
        except Exception:
            continue
    if not txt:
        try:
            txt = page.content()
        except Exception:
            txt = ""

    norm = (txt or "").replace("\u00a0", " ")
    norm = re.sub(r"[ \t]+", " ", norm)
    lines = [ln.strip() for ln in norm.splitlines() if ln.strip()]

    flag: Optional[bool] = None
    best_line: Optional[str] = None

    for s in lines:
        if AVAIL_NEG.search(s):
            best_line = s
            flag = False
            break
    if flag is None:
        for s in lines:
            if AVAIL_PRE.search(s):
                best_line = s
                flag = None
                break
    if flag is None:
        for s in lines:
            if AVAIL_POS.search(s):
                best_line = s
                flag = True
                break

    snippet = short(norm, 260) if norm else None
    return flag, best_line, snippet

# ---------- payment mode toggles ----------
def click_payment_tab(page, label_contains: str) -> bool:
    selectors = [
        f"button:has-text('{label_contains}')",
        f"[role='tab']:has-text('{label_contains}')",
        f"[aria-controls][aria-selected]:has-text('{label_contains}')",
    ]
    for sel in selectors:
        try:
            el = page.locator(sel).first
            if el.count() > 0 and el.is_visible():
                if safe_click(el):
                    page.wait_for_timeout(200)
                    return True
        except Exception:
            continue
    return False

# ---------- core extraction for one URL ----------
def extract_one(url: str, category: str, out: str) -> str:
    global VERBOSE
    pw, browser, ctx, page = open_pdp(url)
    try:
        title, breadcrumbs = get_title_and_breadcrumbs(page)
        avail_flag, avail_text, avail_snippet = get_availability_snapshot(page)

        stor_container = locate_section(page, "Device storage sizes") or locate_section(page, "Storage sizes") or locate_section(page, "Storage")
        color_container = locate_section(page, "Device colors") or locate_section(page, "Color") or locate_section(page, "Colors")

        stor_opts = read_chip_options(stor_container, exclude_capacity_for_colors=False)
        color_opts = read_chip_options(color_container, exclude_capacity_for_colors=True)

        vlog(f"STORAGE OPTIONS: {[s for s,_ in stor_opts] or 'NONE'}")
        vlog(f"COLOR OPTIONS: {[c for c,_ in color_opts] or 'NONE'}")

        digest: Dict[str, Any] = {
            "url": url,
            "category_hint": category,
            "title": title or None,
            "subtitle": None,
            "brand_guess": None,
            "model_guess": title or None,
            "price_scope": "per-variant",
            "price": {
                "monthly_display": None,
                "monthly_value_usd": None,
                "term_months": None,
                "full_display": None,
                "full_value_usd": None,
                "as_low_as": False,
                "promo_snippets": []
            },
            "availability": {
                "in_stock_flag": None,
                "in_stock_text": avail_text,
                "shipping": None,
                "pickup": None
            },
            "storage": {"current": None, "options": [s for s,_ in stor_opts]},
            "colors": {"current": None, "options": [c for c,_ in color_opts]},
            "variant_grid": [],
            "specs_excerpt": None,
            "breadcrumbs": breadcrumbs,
            "raw_blocks": {
                "price_block": None,
                "availability_block": avail_snippet,
                "storage_block": " | ".join([s for s,_ in stor_opts]),
                "colors_block": " | ".join([c for c,_ in color_opts]),
                "specs_block": ""
            },
            "captured_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z",
            "price_mismatch_flag": False,
            "price_mismatch_pct": None,
            "missing": []
        }

        def capture_variant(storage_name: Optional[str], color_name: Optional[str]) -> Optional[Dict[str, Any]]:
            prev = get_price_snapshot(page)
            clicked_full = click_payment_tab(page, "Pay in full")
            if clicked_full:
                page.wait_for_timeout(250)
            snap_full = get_price_snapshot(page)

            clicked_month = click_payment_tab(page, "Pay monthly")
            if clicked_month:
                page.wait_for_timeout(250)
            snap_month = get_price_snapshot(page)

            lines = {
                "monthly_line": snap_month.get("monthly_line") or prev.get("monthly_line"),
                "full_line": snap_full.get("full_line") or prev.get("full_line")
            }
            mv, md, term, fv, fd = parse_prices(lines)

            in_stock_flag, stock_line, stock_snippet = get_availability_snapshot(page)

            if mv is None and (prev.get("monthly_line") or prev.get("full_line")):
                mv2, md2, term2, _, _ = parse_prices(prev)
                mv = mv or mv2; md = md or md2; term = term or term2

            if fv is None and snap_month.get("full_line"):
                _, _, _, fv2, fd2 = parse_prices({"monthly_line": None, "full_line": snap_month.get("full_line")})
                fv = fv or fv2; fd = fd or fd2

            if mv is None and fv is None:
                return None

            row = {
                "storage": storage_name,
                "color": color_name,
                "price": {
                    "monthly_display": md,
                    "monthly_value_usd": mv,
                    "term_months": term,
                    "full_display": fd,
                    "full_value_usd": fv,
                    "as_low_as": False
                },
                "in_stock_flag": in_stock_flag,
                "promo_snippets": [],
                "price_source": "per-variant",
                "grid_method": "observed",
                "evidence": "",
                "evidence_price_lines": [x for x in [md, fd] if x][:3],
                "price_mismatch_flag": None,
                "price_mismatch_pct": None
            }

            if md:
                low = md.lower()
                if ("promotion" in low) or ("bill credit" in low) or ("credits" in low):
                    row["promo_snippets"].append("Monthly includes promo bill credits")
                if "due today" in low:
                    row["promo_snippets"].append("Due today reflects promo")

            if mv and term and fv and fv > 0:
                approx = mv * term
                pct = abs(approx - fv) / fv
                if is_promo_monthly(mv, term, fv):
                    row["price"]["as_low_as"] = True
                    row["price_mismatch_flag"] = False
                    row["price_mismatch_pct"] = 0.0
                else:
                    row["price_mismatch_flag"] = pct > 0.05
                    row["price_mismatch_pct"] = round(pct, 4)

            if digest["availability"]["in_stock_text"] is None and stock_line:
                digest["availability"]["in_stock_text"] = stock_line
            if digest["raw_blocks"]["availability_block"] is None and stock_snippet:
                digest["raw_blocks"]["availability_block"] = stock_snippet

            return row

        rows: List[Dict[str, Any]] = []
        seen = set()

        if stor_opts and color_opts:
            for si, (slabel, sloc) in enumerate(stor_opts, 1):
                vlog(f"-- Storage [{si}/{len(stor_opts)}]: {slabel}")
                before_s = get_price_snapshot(page)
                click_and_verify(sloc, page)
                wait_price_change(page, before_s, timeout_ms=4500)

                for ci, (clabel, cloc) in enumerate(color_opts, 1):
                    vlog(f"   Color [{ci}/{len(color_opts)}]: {clabel}")
                    before_c = get_price_snapshot(page)
                    click_and_verify(cloc, page)
                    wait_price_change(page, before_c, timeout_ms=4500)

                    key = (slabel or "", clabel or "")
                    if key in seen:
                        continue
                    seen.add(key)

                    row = capture_variant(slabel, clabel)
                    if row:
                        rows.append(row)
        elif stor_opts:
            for si, (slabel, sloc) in enumerate(stor_opts, 1):
                vlog(f"-- Storage [{si}/{len(stor_opts)}]: {slabel} (no colors)")
                before_s = get_price_snapshot(page)
                click_and_verify(sloc, page)
                wait_price_change(page, before_s, 4500)
                row = capture_variant(slabel, None)
                if row: rows.append(row)
        elif color_opts:
            for ci, (clabel, cloc) in enumerate(color_opts, 1):
                vlog(f"-- Color [{ci}/{len(color_opts)}]: {clabel} (no storage)")
                before_c = get_price_snapshot(page)
                click_and_verify(cloc, page)
                wait_price_change(page, before_c, 4500)
                row = capture_variant(None, clabel)
                if row: rows.append(row)
        else:
            vlog("-- No variant chips; capturing default")
            row = capture_variant(None, None)
            if row: rows.append(row)

        uniq = {}
        for r in rows:
            k = (r.get("storage"), r.get("color"))
            if k not in uniq:
                uniq[k] = r
        rows = list(uniq.values())

        digest["variant_grid"] = rows

        snap = get_price_snapshot(page)
        digest["raw_blocks"]["price_block"] = short((snap.get("monthly_line") or "") + " | " + (snap.get("full_line") or ""))

        digest["price"]["as_low_as"] = any(
            is_promo_monthly(
                r.get("price", {}).get("monthly_value_usd"),
                r.get("price", {}).get("term_months"),
                r.get("price", {}).get("full_value_usd"),
            ) for r in rows
        )

        flags = {r.get("in_stock_flag") for r in rows if r.get("in_stock_flag") is not None}
        if len(flags) == 1:
            digest["availability"]["in_stock_flag"] = list(flags)[0]

        out_path = build_auto_outpath(out, url, title)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(digest, f, ensure_ascii=False, indent=2)

        print(json.dumps(digest, ensure_ascii=False, indent=2))
        vlog(f"WROTE: {out_path}")
        return out_path

    finally:
        try: page.close()
        except Exception: pass
        try: ctx.close()
        except Exception: pass
        try: browser.close()
        except Exception: pass
        try: pw.stop()
        except Exception: pass

# ---------- helpers ----------
def newest_file(patterns: List[str]) -> Optional[str]:
    candidates: List[str] = []
    for pat in patterns:
        candidates.extend(glob.glob(pat))
    if not candidates:
        return None
    candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return candidates[0]

# ---------- main ----------
def main():
    global VERBOSE
    ap = argparse.ArgumentParser()

    mx = ap.add_mutually_exclusive_group(required=False)
    mx.add_argument("--url", help="Single PDP URL to extract")
    mx.add_argument("--in", dest="input_txt", help="Text file with one PDP URL per line (batch mode)")

    ap.add_argument("--category", default="smartphones")
    ap.add_argument("--out", required=True, help="Output .json path (single) OR directory (batch)")
    ap.add_argument("--limit", type=int, default=0, help="Batch: limit number of URLs to process (0 = all)")
    ap.add_argument("--sleep", type=float, default=0.0, help="Batch: sleep seconds between URLs")
    ap.add_argument("--dump-json", default=None)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    VERBOSE = args.verbose

    if not args.url and not args.input_txt:
        auto = newest_file([
            "outputs/devices_valid_new_*.txt",
            "outputs/devices_valid_*.txt"
        ])
        if auto:
            print(f"[auto] Using newest validated links: {auto}")
            args.input_txt = auto
        else:
            ap.error("No --url or --in provided, and no validated links found in outputs/. Run the validator or pass --url/--in.")

    if args.url:
        extract_one(args.url, args.category, args.out)
        return

    in_path = args.input_txt
    if not os.path.exists(in_path):
        raise FileNotFoundError(f"--in file not found: {in_path}")

    out_dir = args.out
    if out_dir.lower().endswith(".json"):
        raise ValueError("--out must be a directory when using --in or auto-batch")

    os.makedirs(out_dir, exist_ok=True)

    with open(in_path, "r", encoding="utf-8") as f:
        urls = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]

    if args.limit and args.limit > 0:
        urls = urls[:args.limit]

    print(f"[batch] {len(urls)} URLs from {in_path}")
    outputs: List[str] = []
    for i, url in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {url}")
        try:
            out_path = extract_one(url, args.category, out_dir)
            if out_path:
                outputs.append(out_path)
        except Exception as e:
            print(f"[WARN] Failed {url}: {e}")
        if args.sleep > 0:
            time.sleep(args.sleep)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest_path = os.path.join(out_dir, f"manifest_{ts}.json")
    with open(manifest_path, "w", encoding="utf-8") as mf:
        json.dump(
            {
                "source": "t-mobile",
                "input_file": os.path.abspath(in_path),
                "category": args.category,
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds") + "Z",
                "count": len(outputs),
                "outputs": outputs,
            },
            mf,
            ensure_ascii=False,
            indent=2,
        )
    print(f"[batch.done] wrote manifest: {manifest_path}")

if __name__ == "__main__":
    main()
