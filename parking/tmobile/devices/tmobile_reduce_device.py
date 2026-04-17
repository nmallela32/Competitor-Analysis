#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
T-Mobile device reducer

- Consumes one extractor JSON (the "pre-reducer" output).
- Produces:
  1) a normalized reduced JSON (Verizon-style structure),
  2) a CSV row per variant.

New inferences added:
- family / series derived from brand + model
- sku_condition / is_cpo derived from title | url | breadcrumbs | badges

Usage:
  python3 -u tmobile_reduce_device.py \
    --in "/path/to/tmobile_raw/iphone-17-pro_20250926T221055Z_26a4a6.json" \
    --out-dir "/path/to/tmobile_reduced"

(Optionally supports --in-dir to bulk reduce all *.json)
"""

import argparse, json, os, csv, re, glob
from typing import Any, Dict, List, Optional, Tuple

import sys
import io
# Force stdout to UTF-8 (works on Windows, avoids cp1252 errors)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ---------------- I/O helpers ----------------

def read_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def write_json(obj: Dict[str, Any], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def append_csv(rows: List[Dict[str, Any]], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    header = [
        "source","category","brand","model","url","captured_at",
        "storage","color","msrp","monthly","term_months","effective_total",
        "as_low_as","discount_pct","in_stock","sku_condition","is_cpo",
        "family","series"
    ]
    file_exists = os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        if not file_exists:
            w.writeheader()
        for r in rows:
            # ensure all keys present
            for k in header:
                r.setdefault(k, "")
            w.writerow(r)

# ---------------- Inference helpers ----------------

def _clean(s: Optional[str]) -> str:
    return (s or "").strip()

def infer_condition_from_text(*texts: str) -> Tuple[Optional[str], Optional[bool]]:
    """
    Returns (sku_condition, is_cpo)
      sku_condition in {"certified_pre_owned","pre_owned","refurbished","open_box"}
      is_cpo True only for "Certified Pre-Owned" / "CPO"
    """
    blob = " ".join([t for t in texts if t]).lower()

    # strong signals
    if "certified pre-owned" in blob or re.search(r"\bcpo\b", blob):
        return "certified_pre_owned", True
    if "pre-owned" in blob or "preowned" in blob:
        return "pre_owned", False
    if "refurbished" in blob or "renewed" in blob:
        return "refurbished", False
    if "open box" in blob or "open-box" in blob:
        return "open_box", False

    return None, None

def infer_family_series(brand: str, model: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Heuristics similar to Verizon reducer.
    family: broad product line (e.g., "iPhone", "Galaxy S")
    series: more specific (e.g., "iPhone 17 Pro", "Galaxy S25 Ultra")
    """
    b = (brand or "").strip().lower()
    m = (model or "").strip()

    if not m:
        return None, None

    # Apple iPhone
    if b == "apple":
        # family = "iPhone"
        fam = "iPhone"
        # series = keep model as-is
        return fam, m

    # Samsung Galaxy
    if b == "samsung":
        # Detect Galaxy sub-lines
        ml = m.lower()
        if ml.startswith("galaxy s"):
            return "Galaxy S", m
        if ml.startswith("galaxy z fold"):
            return "Galaxy Z Fold", m
        if ml.startswith("galaxy z flip"):
            return "Galaxy Z Flip", m
        if ml.startswith("galaxy a"):
            return "Galaxy A", m
        if ml.startswith("galaxy note"):
            return "Galaxy Note", m
        return "Galaxy", m

    # Google Pixel
    if b == "google":
        if re.match(r"pixel\s+\d", m.lower()):
            return "Pixel", m
        return "Pixel", m

    # Motorola etc. – fallback: family = first token capitalized
    first = m.split()[0] if m else None
    fam = first if first else None
    return fam, m

def to_float(x) -> Optional[float]:
    try:
        if x is None: return None
        return float(x)
    except Exception:
        return None

def safe_round(v: Optional[float], nd=4) -> Optional[float]:
    if v is None: return None
    try:
        return round(v, nd)
    except Exception:
        return None

def compute_effective_and_discount(monthly: Optional[float], term: Optional[int], msrp: Optional[float]) -> Tuple[Optional[float], Optional[float]]:
    eff = None
    disc = None
    if monthly is not None and term is not None:
        eff = monthly * term
        if msrp and msrp > 0:
            disc = 1.0 - (eff / msrp)
    return (safe_round(eff, 2), safe_round(disc, 4) if disc is not None else None)

# ---------------- Core reducer ----------------

def reduce_one(input_json: Dict[str, Any]) -> Dict[str, Any]:
    # basic fields
    source = "t-mobile"
    url = _clean(input_json.get("url"))
    brand = _clean(input_json.get("brand_guess") or "")
    model = _clean(input_json.get("model_guess") or input_json.get("title") or "")
    captured_at = _clean(input_json.get("captured_at"))
    category = _clean(input_json.get("category_hint") or "smartphones")

    # fallbacks for brand from title (Apple/Samsung/Google)
    if not brand and model:
        low = model.lower()
        if low.startswith("iphone"): brand = "Apple"
        elif low.startswith("galaxy"): brand = "Samsung"
        elif low.startswith("pixel"): brand = "Google"

    # infer condition (use any badges if extractor ever provides them)
    title = _clean(input_json.get("title"))
    breadcrumbs = " / ".join([_clean(x) for x in input_json.get("breadcrumbs", []) if x])
    badges = input_json.get("badges", []) or []
    badges_text = " | ".join([_clean(b) for b in badges])
    sku_condition, is_cpo = infer_condition_from_text(title, url, breadcrumbs, badges_text)

    # infer family / series
    family, series = infer_family_series(brand, model)

    # build variants
    variant_rows = []
    for row in input_json.get("variant_grid", []):
        storage = _clean(row.get("storage"))
        color = _clean(row.get("color"))

        price = row.get("price", {}) or {}
        msrp = to_float(price.get("full_value_usd"))
        monthly = to_float(price.get("monthly_value_usd"))
        term = row.get("price", {}).get("term_months")
        try:
            term = int(term) if term is not None else None
        except Exception:
            term = None

        effective_total, discount_pct = compute_effective_and_discount(monthly, term, msrp)

        as_low_as = bool(row.get("price", {}).get("as_low_as") or False)
        in_stock = row.get("in_stock_flag")
        promo_notes = row.get("promo_snippets", []) or []
        evidence = row.get("evidence_price_lines", []) or []

        variant_rows.append({
            "storage": storage or None,
            "color": color or None,
            "msrp": msrp,
            "monthly": monthly,
            "term_months": term,
            "effective_total": effective_total,
            "as_low_as": as_low_as,
            "discount_pct": discount_pct,
            "in_stock": in_stock,
            "promo_notes": promo_notes,
            "evidence": evidence
        })

    reduced = {
        "source": source,
        "url": url,
        "brand": brand or None,
        "model": model or None,
        "captured_at": captured_at or None,
        "variants": variant_rows
    }

    # Carry family/series/condition in reduced JSON for parity with Verizon normalized form
    reduced["_meta"] = {
        "category": category or None,
        "family": family,
        "series": series,
        "sku_condition": sku_condition,
        "is_cpo": is_cpo
    }

    return reduced

def to_csv_rows(reduced: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    src = reduced.get("source")
    url = reduced.get("url")
    brand = reduced.get("brand")
    model = reduced.get("model")
    captured_at = reduced.get("captured_at")

    meta = reduced.get("_meta", {}) or {}
    category = meta.get("category")
    family = meta.get("family")
    series = meta.get("series")
    sku_condition = meta.get("sku_condition")
    is_cpo = meta.get("is_cpo")

    for v in reduced.get("variants", []):
        rows.append({
            "source": src,
            "category": category,
            "brand": brand,
            "model": model,
            "url": url,
            "captured_at": captured_at,
            "storage": v.get("storage"),
            "color": v.get("color"),
            "msrp": v.get("msrp"),
            "monthly": v.get("monthly"),
            "term_months": v.get("term_months"),
            "effective_total": v.get("effective_total"),
            "as_low_as": v.get("as_low_as"),
            "discount_pct": v.get("discount_pct"),
            "in_stock": v.get("in_stock"),
            "sku_condition": sku_condition,
            "is_cpo": is_cpo,
            "family": family,
            "series": series
        })
    return rows

# ---------------- CLI ----------------

def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--in", dest="in_file", help="Path to a single extractor JSON")
    g.add_argument("--in-dir", dest="in_dir", help="Directory of *.json to reduce")
    ap.add_argument("--out-dir", required=True, help="Where to write reduced JSON + CSV")
    args = ap.parse_args()

    out_dir = args.out_dir
    csv_path = os.path.join(out_dir, "tmobile_devices.csv")

    inputs = []
    if args.in_file:
        inputs = [args.in_file]
    else:
        inputs = sorted(glob.glob(os.path.join(args.in_dir, "*.json")))

    for in_path in inputs:
        data = read_json(in_path)
        reduced = reduce_one(data)

        # file stem
        base = os.path.splitext(os.path.basename(in_path))[0]
        out_json = os.path.join(out_dir, f"{base}__reduced.json")

        write_json(reduced, out_json)
        append_csv(to_csv_rows(reduced), csv_path)
        print(f"[ok] Reduced -> {out_json}")

if __name__ == "__main__":
    main()
