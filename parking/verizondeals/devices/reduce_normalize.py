#!/usr/bin/env python3
"""
Reduce LLM PDP digests → variant rows + device docs.

Inputs:
  --in <dir>           Folder containing one JSON digest per PDP (from llm_pdp_extractor.py)
  --out <dir>          Output directory (will be created)
  --carrier verizon    Carrier label (default: verizon)
  --category smartphones  Default category if digest.category_hint missing
  --validator-json <file> Optional: devices_valid_<TS>.json from validator (to join condition/is_cpo)
  --[no-]infer-as-low-as  Infer as_low_as when $0/mo & full>0 or promo says "saving $.../mo" (default: on)
  --[no-]infer-in-stock   Infer in_stock=false when availability text contains "out of stock" (default: on)

Outputs (timestamped):
  devices_normalized_<TS>.jsonl  # one row per variant (schema below)
  devices_normalized_<TS>.csv
  devices_docs_<TS>.jsonl        # compact device-level docs (optional audit)
  manifest_<TS>.json
"""

import argparse, os, json, csv, hashlib, re
from datetime import datetime
from typing import Dict, Any, List, Optional

NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")
TB_RE  = re.compile(r"\b(\d+(?:\.\d+)?)\s*tb\b", re.I)
GB_RE  = re.compile(r"\b(\d+(?:\.\d+)?)\s*gb\b", re.I)

def sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()

def norm_color(label: Optional[str]) -> Optional[str]:
    if not label: return None
    s = " ".join(label.strip().split())
    # Title-case but keep ALL-CAPS fragments like "UW", "5G"
    parts = []
    for w in s.split(" "):
        parts.append(w if w.isupper() else w.capitalize())
    return " ".join(parts)

def parse_storage_gb(label: Optional[str]) -> Optional[int]:
    if not label: return None
    t = label.strip()
    m = TB_RE.search(t)
    if m:
        try: return int(round(float(m.group(1)) * 1024))
        except: pass
    m = GB_RE.search(t)
    if m:
        try: return int(round(float(m.group(1))))
        except: pass
    # fallback: any number → assume GB
    m = NUM_RE.search(t)
    if m:
        try: return int(round(float(m.group(1))))
        except: pass
    return None

def pick_family(brand: Optional[str], model: Optional[str]) -> Optional[str]:
    if not model: return None
    # simple heuristic: first token of model if it starts with well-known family names
    fams = ["iPhone","Pixel","Galaxy","Moto","Edge","Razr","Nokia","TCL","OnePlus","Kyocera","HMD","Schok","NUU"]
    first = model.split()[0]
    return first if first in fams else None

def load_validator_tags(path: Optional[str]) -> Dict[str, Dict[str, Any]]:
    """
    devices_valid_<TS>.json from the validator has items like:
      {"url": "...", "valid": true, "condition": "new|used|refurbished|unknown", "is_cpo": true|false, ...}
    Map url → {condition, is_cpo}
    """
    if not path: return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            arr = json.load(f)
        m = {}
        for it in arr:
            if it.get("valid"):
                m[it["url"].rstrip("/")] = {
                    "condition": it.get("condition") or "unknown",
                    "is_cpo": bool(it.get("is_cpo", False))
                }
        return m
    except Exception:
        return {}

def coalesce_price_source(row: Dict[str, Any], parent_scope: str) -> str:
    # prefer explicit variant price_source if present; else derive from parent_scope
    ps = (row.get("price_source") or "").strip()
    if ps: return ps
    return "per-variant" if parent_scope == "per-variant" else "global"

def make_variant_rows(
    d: Dict[str,Any],
    carrier: str,
    default_category: str,
    cond_map: Dict[str,Dict[str,Any]],
    args
) -> List[Dict[str,Any]]:
    url = (d.get("url") or "").rstrip("/")
    category = d.get("category_hint") or default_category
    brand = d.get("brand_guess")
    model = d.get("model_guess")
    family = pick_family(brand, model)
    breadcrumbs = d.get("breadcrumbs") or []
    rb = d.get("raw_blocks") or {}
    captured_at = d.get("captured_at") or datetime.utcnow().isoformat(timespec="seconds")+"Z"
    price_scope = (d.get("price_scope") or "global").strip()

    # validator join (optional)
    cond = cond_map.get(url, {}).get("condition", "unknown")
    is_cpo = cond_map.get(url, {}).get("is_cpo", False)

    rows = []
    grid: List[Dict[str,Any]] = d.get("variant_grid") or []

    # If grid is empty, cross-product from storage/colors (fallback)
    if not grid:
        stor = (d.get("storage") or {}).get("options") or [ (d.get("storage") or {}).get("current") ]
        cols = (d.get("colors")  or {}).get("options")  or [ (d.get("colors")  or {}).get("current")  ]
        stor = [s for s in (stor or []) if s]
        cols = [c for c in (cols or []) if c]
        if not stor and not cols:
            grid = [{"storage": None, "color": None, "price": d.get("price") or {}, "price_source": "global", "grid_method": "fallback-single"}]
        else:
            for s in (stor or [None]):
                for c in (cols or [None]):
                    grid.append({"storage": s, "color": c, "price": d.get("price") or {}, "price_source": "global-fallback", "grid_method": "fallback-cross"})

    for v in grid:
        storage_lbl = v.get("storage")
        color_lbl   = v.get("color")
        storage_gb  = parse_storage_gb(storage_lbl)
        color_norm  = norm_color(color_lbl)
        pr          = v.get("price") or {}
        in_stock    = v.get("in_stock_flag")
        avail_text  = (d.get("availability") or {}).get("in_stock_text")

        # price mismatch flags (pass-through when available)
        pm_flag = bool(v.get("price_mismatch_flag", False))
        pm_pct  = v.get("price_mismatch_pct")

        variant_key = sha1("|".join([
            carrier or "",
            category or "",
            brand or "",
            model or "",
            str(storage_gb or storage_lbl or ""),
            str(color_norm or ""),
        ]))

        row = {
            "carrier": carrier,
            "category": category,
            "brand": brand,
            "model": model,
            "family": family,
            "url": url,
            "variant_key": variant_key,

            "storage_gb": storage_gb,
            "color": color_norm,

            "price_full_usd": pr.get("full_value_usd"),
            "price_monthly_usd": pr.get("monthly_value_usd"),
            "term_months": pr.get("term_months"),
            "as_low_as": bool(pr.get("as_low_as", False)),

            "in_stock": (None if in_stock is None else bool(in_stock)),
            "availability_text": avail_text,

            "promo_snippets": v.get("promo_snippets") or (d.get("price",{}) or {}).get("promo_snippets") or [],

            "price_scope": price_scope,
            "grid_method": (v.get("grid_method") or "observed"),
            "price_source": coalesce_price_source(v, price_scope),

            "price_mismatch_flag": pm_flag,
            "price_mismatch_pct": pm_pct,

            "breadcrumbs": breadcrumbs,
            "raw_price_block": rb.get("price_block") or "",
            "raw_availability_block": rb.get("availability_block") or "",
            "raw_storage_block": rb.get("storage_block") or "",
            "raw_colors_block": rb.get("colors_block") or "",

            "captured_at": captured_at,

            # carry validator tags so Neo4j can model Offer condition
            "condition": cond,       # new|used|refurbished|unknown
            "is_cpo": bool(is_cpo),
        }

        # --- Optional inferences (configurable) ---
        if getattr(args, "infer_as_low_as", True):
            promo_text = " ".join(row.get("promo_snippets") or []).lower()
            if (row.get("price_monthly_usd") == 0 and (row.get("price_full_usd") or 0) > 0) or ("saving $" in promo_text):
                row["as_low_as"] = True

        if getattr(args, "infer_in_stock", True) and row.get("in_stock") is None:
            avail = (row.get("availability_text") or "").lower()
            if "out of stock" in avail:
                row["in_stock"] = False
        # --- end inferences ---

        rows.append(row)

    return rows

def write_jsonl(rows: List[Dict[str,Any]], path: str):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

def write_csv(rows: List[Dict[str,Any]], path: str):
    if not rows:
        open(path, "w").close(); return
    fields = list(rows[0].keys())
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

def build_device_doc(d: Dict[str,Any], carrier: str, default_category: str) -> Dict[str,Any]:
    url = (d.get("url") or "").rstrip("/")
    category = d.get("category_hint") or default_category
    return {
        "carrier": carrier,
        "category": category,
        "brand": d.get("brand_guess"),
        "model": d.get("model_guess"),
        "family": pick_family(d.get("brand_guess"), d.get("model_guess")),
        "url": url,
        "price_scope": d.get("price_scope") or "global",
        "global_price": d.get("price") or {},
        "storage_options": (d.get("storage") or {}).get("options") or [],
        "color_options": (d.get("colors")  or {}).get("options")  or [],
        "variant_count": len(d.get("variant_grid") or []),
        "breadcrumbs": d.get("breadcrumbs") or [],
        "raw_blocks": d.get("raw_blocks") or {},
        "captured_at": d.get("captured_at") or datetime.utcnow().isoformat(timespec="seconds")+"Z"
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="input_dir", required=True, help="Folder of extractor digests (.json)")
    ap.add_argument("--out", dest="out_dir", required=True, help="Output directory")
    ap.add_argument("--carrier", default="verizon")
    ap.add_argument("--category", default="smartphones")
    ap.add_argument("--validator-json", default=None, help="devices_valid_<TS>.json from validator (optional)")

    # Configurable inferences (defaults ON)
    ap.add_argument("--infer-as-low-as", dest="infer_as_low_as", action="store_true", default=True)
    ap.add_argument("--no-infer-as-low-as", dest="infer_as_low_as", action="store_false")
    ap.add_argument("--infer-in-stock", dest="infer_in_stock", action="store_true", default=True)
    ap.add_argument("--no-infer-in-stock", dest="infer_in_stock", action="store_false")

    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%SZ")

    cond_map = load_validator_tags(args.validator_json)

    rows: List[Dict[str,Any]] = []
    docs: List[Dict[str,Any]] = []

    total_files = 0
    for name in sorted(os.listdir(args.input_dir)):
        if not name.lower().endswith(".json"): continue
        p = os.path.join(args.input_dir, name)
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            total_files += 1
        except Exception:
            continue

        rows.extend(make_variant_rows(d, args.carrier, args.category, cond_map, args))
        docs.append(build_device_doc(d, args.carrier, args.category))

    jsonl_path = os.path.join(args.out_dir, f"devices_normalized_{ts}.jsonl")
    csv_path   = os.path.join(args.out_dir, f"devices_normalized_{ts}.csv")
    docs_path  = os.path.join(args.out_dir, f"devices_docs_{ts}.jsonl")
    write_jsonl(rows, jsonl_path)
    write_csv(rows, csv_path)
    write_jsonl(docs, docs_path)

    manifest = {
        "generated_at": datetime.utcnow().isoformat(timespec="seconds")+"Z",
        "timestamp": ts,
        "input_dir": os.path.abspath(args.input_dir),
        "validator_json": args.validator_json,
        "rows_emitted": len(rows),
        "devices_seen": total_files,
        "options": {
            "infer_as_low_as": args.infer_as_low_as,
            "infer_in_stock": args.infer_in_stock
        },
        "outputs": {
            "rows_jsonl": os.path.basename(jsonl_path),
            "rows_csv": os.path.basename(csv_path),
            "device_docs_jsonl": os.path.basename(docs_path)
        },
        "schema_version": "v1-variants-2025-09-17"
    }
    with open(os.path.join(args.out_dir, f"manifest_{ts}.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print(f"[reduce] devices: {total_files} | rows: {len(rows)}")
    print(f"[reduce] JSONL: {jsonl_path}")
    print(f"[reduce] CSV:   {csv_path}")
    print(f"[reduce] DOCS:  {docs_path}")

if __name__ == "__main__":
    main()
