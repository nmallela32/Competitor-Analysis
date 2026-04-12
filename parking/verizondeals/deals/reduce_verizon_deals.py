#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse, json, re, sys, html, hashlib
from pathlib import Path
from collections import defaultdict

# --------- helpers ---------

MONEY_RE = re.compile(r"\$\s?([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)")
PERCENT_RE = re.compile(r"(\d{1,3})\s?%")
DATE_RE = re.compile(r"\b(?:\d{1,2}[./-]){2}\d{2,4}\b")  # e.g., 9.23.25 / 09-23-2025
UP_TO_RE = re.compile(r"\bup to\b", re.I)

PLAN_NAMES = [
    "Unlimited Ultimate",
    "Unlimited Plus",
    "Unlimited Welcome",
    "myPlan",
    "Unlimited tablet",
    "Unlimited Plus for Apple and Android Watches",
    "Unlimited for Apple and Android Watches",
]

PROMO_KEYWORDS = {
    "phone": ["iPhone", "Galaxy", "Pixel", "smartphone", "phone"],
    "watch": ["Watch", "smartwatch", "Gizmo"],
    "tablet": ["iPad", "Tab", "tablet"],
    "internet": ["Home Internet", "Fios", "5G Home", "LTE Home", "NFL Sunday Ticket", "Xbox"],
    "accessories": ["Accessory", "Accessories", "cases", "screen protectors", "chargers", "Disney accessories"],
    "perk": ["Sunday Ticket", "Disney+", "Hulu", "ESPN+"],
    "gift_card": ["Gift Card"],
}

def clean(x):
    """Coerce any value to a plain string, unescape HTML, collapse whitespace."""
    if x is None:
        s = ""
    elif isinstance(x, (dict, list, tuple)):
        # stringify complex types defensively
        s = json.dumps(x, ensure_ascii=False)
    else:
        s = str(x)
    try:
        s = html.unescape(s)
    except Exception:
        pass
    s = re.sub(r"\s+", " ", s).strip()
    return s

def is_faq(rec):
    sec = clean(rec.get("section_header")).lower()
    title = clean(rec.get("tile_title")).lower()
    html_snip = clean(rec.get("tile_html_snippet")).lower()
    return (
        "have questions" in sec
        or "faq" in sec
        or "accordion" in html_snip
        or title.startswith("what kinds of discounts")
        or title.startswith("does verizon")
    )

def extract_tooltip_text(rec):
    html_snip = clean(rec.get("tile_html_snippet"))
    out = []
    for m in re.finditer(r'data-tooltip-content="([^"]+)"', html_snip):
        out.append(html.unescape(m.group(1)))
    return " ".join(out).strip()

def extract_numbers(txt):
    dollars = [float(a.replace(",", "")) for a in MONEY_RE.findall(txt)]
    percents = [int(p) for p in PERCENT_RE.findall(txt)]
    dates = DATE_RE.findall(txt)
    return dollars, percents, dates

def detect_flags(text):
    t = text.lower()
    return {
        "on_us": "on us" in t,
        "trade_in": "trade-in" in t or "trade in" in t,
        "any_condition": "any condition" in t,
        "new_line": "new line" in t or "port-in" in t or "port in" in t,
        "no_trade_in": "no trade-in" in t or "no trade in" in t,
        "gift_card": "gift card" in t,
        "save": "save" in t or "% off" in t or " off " in f" {t} ",
        "up_to": bool(UP_TO_RE.search(text)),
        "switch_required": ("when you switch" in t) or ("switch" in t and "to verizon" in t),
    }

def classify_promo_type(rec):
    # safely join only strings after cleaning
    parts = [
        rec.get("category"),
        rec.get("section_header"),
        rec.get("tile_title"),
        rec.get("tile_teaser"),
        rec.get("tile_text_full"),
        rec.get("disclaimer_text"),
        rec.get("legal_tooltip_text"),
    ]
    hay = " ".join(clean(p) for p in parts if p is not None)
    hay_l = hay.lower()

    scores = defaultdict(int)
    for ptype, kws in PROMO_KEYWORDS.items():
        for kw in kws:
            if kw.lower() in hay_l:
                scores[ptype] += 1

    if not scores:
        if "watch" in hay_l: return "watch"
        if "tablet" in hay_l or "ipad" in hay_l: return "tablet"
        if "internet" in hay_l or "fios" in hay_l: return "internet"
        if "accessor" in hay_l: return "accessories"
        return "phone"
    return max(scores.items(), key=lambda kv: kv[1])[0]

def extract_plans(text):
    found = []
    for p in PLAN_NAMES:
        if p.lower() in text.lower():
            found.append(p)
    return sorted(set(found))

def extract_brand_model(text):
    brand = None
    model = None
    if re.search(r"\biphone\b", text, re.I):
        brand = "Apple"
        m = re.search(r"\biPhone\s+([A-Za-z0-9+ ]+)", text, re.I)
        model = f"iPhone {m.group(1).strip()}" if m else "iPhone"
    elif re.search(r"\bpixel\b", text, re.I):
        brand = "Google"
        m = re.search(r"\bPixel\s+([A-Za-z0-9+ ]+)", text, re.I)
        model = f"Pixel {m.group(1).strip()}" if m else "Pixel"
    elif re.search(r"\bgalaxy\b", text, re.I) or re.search(r"\bs25\b", text, re.I):
        brand = "Samsung"
        m = re.search(r"\bGalaxy\s+([A-Za-z0-9+ ]+)", text, re.I)
        model = f"Galaxy {m.group(1).strip()}" if m else "Galaxy"
    elif "gizmo" in text.lower():
        brand, model = "Verizon", "Gizmo"
    elif "ipad" in text.lower():
        brand, model = "Apple", "iPad"
    return brand, model

def mk_key(rec):
    s = clean(rec.get("section_header")).lower()
    t = clean(rec.get("tile_title")).lower()
    z = clean(rec.get("tile_teaser")).lower()
    if not (s or t):
        s = clean(rec.get("category")).lower()
    digest = hashlib.md5((s+"||"+t+"||"+z).encode("utf-8")).hexdigest()
    return digest

def merge_records(a, b):
    def pick(x, y):
        x, y = clean(x), clean(y)
        if len(y) > len(x): return y
        return x
    out = dict(a)
    for k, v in b.items():
        if k in ("evidence_lines", "cta_links", "images"):
            arr = []
            if isinstance(out.get(k), list): arr += out[k]
            if isinstance(v, list): arr += v
            seen = set(); deduped = []
            for item in arr:
                key = json.dumps(item, sort_keys=True, ensure_ascii=False) if isinstance(item, dict) else clean(item)
                if key not in seen:
                    seen.add(key)
                    deduped.append(item)
            out[k] = deduped
        elif k in ("tile_html_snippet", "disclaimer_modal_html"):
            out[k] = pick(out.get(k), v)
        else:
            if not clean(out.get(k)):
                out[k] = v
            else:
                out[k] = pick(out.get(k), v)
    return out

# --------- main pipeline ---------

def reduce_file(in_path: Path, out_path: Path, report_path: Path=None):
    rows = []
    with in_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line: continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                try:
                    rows.append(json.loads(line.rstrip(",")))
                except Exception:
                    continue

    if not rows:
        print("No rows found in input.", file=sys.stderr)
        return 1

    enriched = []
    for r in rows:
        text_blob = " ".join([clean(r.get(k)) for k in [
            "section_header","tile_title","tile_teaser","disclaimer_text","tile_text_full"
        ]])
        tooltip = extract_tooltip_text(r)
        fulltext = clean(" ".join([text_blob, tooltip]))

        faq = is_faq(r)
        has_money_or_percent = bool(MONEY_RE.search(fulltext) or PERCENT_RE.search(fulltext) or "on us" in fulltext.lower())
        if faq and not has_money_or_percent:
            continue

        rec = dict(r)
        rec["legal_tooltip_text"] = clean(tooltip)

        dollars, percents, dates = extract_numbers(fulltext)
        rec["amounts_usd"] = sorted(set(dollars), reverse=True)
        rec["percents"] = sorted(set(percents), reverse=True)
        rec["dates_found"] = sorted(set(dates))

        rec.update({f"flag_{k}": v for k,v in detect_flags(fulltext).items()})
        rec["plan_requirements"] = extract_plans(fulltext)

        brand, model = extract_brand_model(fulltext)
        if brand: rec["device_brand"] = brand
        if model: rec["device_model"] = model

        rec["promo_type"] = classify_promo_type(rec)

        cleaned_ctas = []
        for c in rec.get("cta_links") or []:
            if isinstance(c, dict):
                href = clean(c.get("abs_url") or c.get("href") or "")
                if href.startswith("#") or href.startswith("javascript:"):
                    continue
                cleaned_ctas.append({"text": clean(c.get("text")), "url": href})
            elif isinstance(c, str):
                c2 = clean(c)
                if c2.startswith("#") or c2.startswith("javascript:"):
                    continue
                cleaned_ctas.append({"text": "", "url": c2})
        rec["cta_links"] = cleaned_ctas

        enriched.append(rec)

    if not enriched:
        print("All rows filtered out; adjust filters.", file=sys.stderr)
        return 1

    bucket = {}
    for r in enriched:
        key = mk_key(r)
        if key in bucket:
            bucket[key] = merge_records(bucket[key], r)
        else:
            bucket[key] = r

    reduced = list(bucket.values())

    summary = {
        "input_rows": len(rows),
        "kept_rows": len(enriched),
        "deduped_rows": len(reduced),
        "by_promo_type": defaultdict(int),
        "with_tooltip_legal": 0,
        "with_plan_requirements": 0,
        "with_cta": 0,
        "with_money": 0,
        "with_percent": 0,
    }
    for r in reduced:
        summary["by_promo_type"][r.get("promo_type","unknown")] += 1
        if r.get("legal_tooltip_text"): summary["with_tooltip_legal"] += 1
        if r.get("plan_requirements"): summary["with_plan_requirements"] += 1
        if r.get("cta_links"): summary["with_cta"] += 1
        if r.get("amounts_usd"): summary["with_money"] += 1
        if r.get("percents"): summary["with_percent"] += 1
    summary["by_promo_type"] = dict(summary["by_promo_type"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as w:
        for r in reduced:
            w.write(json.dumps(r, ensure_ascii=False) + "\n")

    if report_path:
        with report_path.open("w", encoding="utf-8") as w:
            json.dump(summary, w, indent=2, ensure_ascii=False)

    print("[Reducer] Input:", len(rows),
          " | Kept:", len(enriched),
          " | Deduped:", len(reduced))
    print("[Reducer] By promo_type:", summary["by_promo_type"])
    print("[Reducer] with_tooltip_legal:", summary["with_tooltip_legal"],
          "| with_plan_requirements:", summary["with_plan_requirements"],
          "| with_cta:", summary["with_cta"],
          "| with_money:", summary["with_money"],
          "| with_percent:", summary["with_percent"])
    return 0

# --------- CLI ---------

def main():
    ap = argparse.ArgumentParser(description="Reduce Verizon deals JSONL into normalized promos")
    ap.add_argument("--in", dest="in_path", required=True, help="Path to verizon_deals_tiles.jsonl")
    ap.add_argument("--out", dest="out_path", required=True, help="Path to write reduced JSONL")
    ap.add_argument("--report", dest="report_path", default=None, help="Optional JSON summary report")
    args = ap.parse_args()

    in_p = Path(args.in_path)
    out_p = Path(args.out_path)
    rep_p = Path(args.report_path) if args.report_path else None

    sys.exit(reduce_file(in_p, out_p, rep_p))

if __name__ == "__main__":
    main()
