#!/usr/bin/env python3
import argparse, os, sys, json, math, re
from datetime import datetime
from typing import Optional, List, Dict, Any, Tuple
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from dotenv import load_dotenv
import os

load_dotenv() 
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL   = os.getenv("OPENAI_MODEL", "gpt-4o-mini")  # override via env if needed

# ---------- SDK-agnostic JSON chat ----------
def _extract_best_json(text: str) -> Optional[dict]:
    try:
        return json.loads(text)
    except Exception:
        start = text.find("{")
        while start != -1:
            depth = 0
            for i in range(start, len(text)):
                ch = text[i]
                if ch == "{": depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        chunk = text[start:i+1]
                        try: return json.loads(chunk)
                        except Exception: break
            start = text.find("{", start+1)
    return None

def openai_chat_json(system: str, user: str) -> Optional[dict]:
    if not OPENAI_API_KEY:
        return None
    # New 1.x SDK
    try:
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY)
        try:
            resp = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[{"role":"system","content":system},{"role":"user","content":user}],
                response_format={"type":"json_object"},
                temperature=0,
            )
            content = resp.choices[0].message.content
        except TypeError:
            resp = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[
                    {"role":"system","content":system + " Respond with ONLY minified JSON (no markdown)."},
                    {"role":"user","content":user}
                ],
                temperature=0,
            )
            content = resp.choices[0].message.content
        return _extract_best_json(content)
    except Exception:
        # Legacy 0.x
        try:
            import openai
            openai.api_key = OPENAI_API_KEY
            resp = openai.ChatCompletion.create(
                model=OPENAI_MODEL,
                messages=[
                    {"role":"system","content":system + " Respond with ONLY minified JSON (no markdown)."},
                    {"role":"user","content":user}
                ],
                temperature=0,
            )
            content = resp["choices"][0]["message"]["content"]
            return _extract_best_json(content)
        except Exception:
            return None

# ---------- Fetch PDP text (no JS injection) ----------
COOKIE_SELECTORS = [
    "button:has-text('Accept')","button:has-text('Agree')",
    "button[aria-label*='Accept']","[data-test*='accept']"
]

def fetch_pdp_text(url: str) -> Dict[str,str]:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width":1280,"height":1600},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        )
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded")
        for sel in COOKIE_SELECTORS:
            try:
                page.locator(sel).first.click(timeout=800)
                page.wait_for_timeout(300)
                break
            except:
                pass
        try: page.wait_for_selector("h1", timeout=8000)
        except: pass

        h1 = ""
        try: h1 = page.locator("h1").first.inner_text(timeout=1500)
        except: pass

        main_txt = ""
        try: main_txt = page.locator("main").first.inner_text(timeout=1500)
        except: pass

        html = page.content()
        page.close(); ctx.close(); browser.close()

    full_txt = BeautifulSoup(html, "html.parser").get_text("\n", strip=True)
    return {"h1": h1, "main_text": main_txt, "full_text": full_txt}

# ---------- Prompt with explicit variant/price evidence ----------
SCHEMA_DESC = """
Return ONLY minified JSON (no markdown) with this structure:

{
  "url": string,
  "category_hint": "smartphones" | "tablets" | "watches" | "hotspots" | "unknown",
  "title": string | null,
  "subtitle": string | null,
  "brand_guess": string | null,
  "model_guess": string | null,

  "price_scope": "per-variant" | "global",

  "price": {
    "monthly_display": string | null,
    "monthly_value_usd": number | null,
    "term_months": number | null,
    "full_display": string | null,
    "full_value_usd": number | null,
    "as_low_as": boolean,
    "promo_snippets": string[]
  },

  "availability": {
    "in_stock_flag": true | false | null,
    "in_stock_text": string | null,
    "shipping": string | null,
    "pickup": string | null
  },

  "storage": {
    "current": string | null,
    "options": string[]
  },

  "colors": {
    "current": string | null,
    "options": string[]
  },

  "variant_grid": [
    {
      "storage": string | null,
      "color": string | null,
      "price": {
        "monthly_display": string | null,
        "monthly_value_usd": number | null,
        "term_months": number | null,
        "full_display": string | null,
        "full_value_usd": number | null,
        "as_low_as": boolean
      },
      "in_stock_flag": true | false | null,
      "promo_snippets": string[],
      "price_source": "per-variant" | "global",
      "grid_method": "observed" | "cross-product",
      "evidence": string,
      "evidence_price_lines": string[]
    }
  ],

  "specs_excerpt": string | null,
  "breadcrumbs": string[],

  "raw_blocks": {
    "price_block": string,
    "availability_block": string,
    "storage_block": string,
    "colors_block": string,
    "specs_block": string
  },

  "captured_at": string
}
"""

def build_system_prompt() -> str:
    return (
        "You condense Verizon device PDPs into a faithful JSON digest.\n"
        "- Extract ALL storage and color labels that appear, even if disabled/greyed or out-of-stock.\n"
        "- If the page shows DIFFERENT prices per storage/color, set price_scope='per-variant' and enumerate those in variant_grid with evidence and evidence_price_lines.\n"
        "- If the page shows ONLY a single/global price, set price_scope='global' and you may leave variant_grid empty.\n"
        "- Prefer short, verbatim snippets for *_display, promo_snippets, in_stock_text, evidence, and evidence_price_lines.\n"
        "- Use numbers for *_value_usd and term_months. Do NOT invent values.\n"
        "- Prefer 'Full retail price $...' for price.full_display when present.\n"
        + SCHEMA_DESC
    )

def build_user_prompt(url: str, pieces: Dict[str,str], category_hint: str) -> str:
    text = (
        f"URL: {url}\nCATEGORY_HINT: {category_hint}\n\n"
        f"H1:\n{pieces.get('h1','')}\n\n"
        f"MAIN:\n{pieces.get('main_text','')}\n\n"
        f"FULL_PAGE_TEXT:\n{pieces.get('full_text','')[:140000]}"
    )
    return text

# ---------- Post-processing ----------
_MONEY = re.compile(r"\$ ?(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)")
_FULL_RETAIL_LINE = re.compile(r"(Full\s*retail\s*price)\s*\$ ?(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)", re.I)

def _num(x: Any) -> Optional[float]:
    try:
        if x is None: return None
        if isinstance(x, (int, float)) and not math.isnan(x): return float(x)
        return float(str(x).replace("$","").replace(",","").strip())
    except Exception:
        return None

def _int(x: Any) -> Optional[int]:
    try:
        if x is None: return None
        return int(float(str(x)))
    except Exception:
        return None

def deepmerge(base: dict, incoming: dict) -> dict:
    out = dict(base)
    for k,v in (incoming or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deepmerge(out[k], v)
        else:
            out[k] = v if v is not None else out.get(k)
    return out

def pick_price_lines(text: str, limit: int = 4) -> List[str]:
    lines = []
    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s: continue
        if "$" in s or "/mo" in s or "retail price" in s.lower():
            lines.append(s)
        if len(lines) >= limit: break
    if not lines:
        lines = [m.group(0) for m in _MONEY.finditer(text or "")][:limit]
    return lines

def coerce_and_fill(d: dict, url: str, category_hint: str, raw_blocks_hint: Dict[str,str]) -> dict:
    defaults = {
        "url": url,
        "category_hint": category_hint,
        "title": None, "subtitle": None,
        "brand_guess": None, "model_guess": None,
        "price_scope": "global",
        "price": {
            "monthly_display": None, "monthly_value_usd": None, "term_months": None,
            "full_display": None, "full_value_usd": None, "as_low_as": False,
            "promo_snippets": []
        },
        "availability": {"in_stock_flag": None, "in_stock_text": None, "shipping": None, "pickup": None},
        "storage": {"current": None, "options": []},
        "colors": {"current": None, "options": []},
        "variant_grid": [],
        "specs_excerpt": None,
        "breadcrumbs": [],
        "raw_blocks": {
            "price_block": raw_blocks_hint.get("price_block",""),
            "availability_block": raw_blocks_hint.get("availability_block",""),
            "storage_block": raw_blocks_hint.get("storage_block",""),
            "colors_block": raw_blocks_hint.get("colors_block",""),
            "specs_block": raw_blocks_hint.get("specs_block",""),
        },
        "captured_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "price_mismatch_flag": False,
        "price_mismatch_pct": None
    }
    d = deepmerge(defaults, d or {})

    # Prefer 'Full retail price $...' when present in price_block
    price_block = d.get("raw_blocks",{}).get("price_block","")
    m = _FULL_RETAIL_LINE.search(price_block or "")
    if m:
        d["price"]["full_display"] = f"{m.group(1)} ${m.group(2)}"
        d["price"]["full_value_usd"] = _num(m.group(2))

    # Coerce numbers
    p = d.get("price", {})
    p["monthly_value_usd"] = _num(p.get("monthly_value_usd"))
    p["full_value_usd"] = _num(p.get("full_value_usd"))
    p["term_months"] = _int(p.get("term_months"))
    d["price"] = p

    # Auto-fill in_stock_text from availability_block if missing
    if not (d.get("availability",{}).get("in_stock_text")):
        ab = d.get("raw_blocks",{}).get("availability_block","")
        if ab:
            d["availability"]["in_stock_text"] = ab.splitlines()[0].strip()

    # Build evidence_price_lines per variant (or from global price block)
    price_lines_global = pick_price_lines(price_block)
    grid = []
    for row in d.get("variant_grid", []) or []:
        pr = row.get("price", {}) if isinstance(row, dict) else {}
        row["price"] = {
            "monthly_display": pr.get("monthly_display"),
            "monthly_value_usd": _num(pr.get("monthly_value_usd")),
            "term_months": _int(pr.get("term_months")),
            "full_display": pr.get("full_display"),
            "full_value_usd": _num(pr.get("full_value_usd")),
            "as_low_as": bool(pr.get("as_low_as", d["price"].get("as_low_as", False))),
        }
        row["in_stock_flag"] = (None if row.get("in_stock_flag") is None else bool(row["in_stock_flag"]))
        row["price_source"] = row.get("price_source") or ("per-variant" if d.get("price_scope")=="per-variant" else "global")
        row["grid_method"] = row.get("grid_method") or "observed"
        row["evidence"] = (row.get("evidence") or "")[:600]
        epl = row.get("evidence_price_lines") or []
        if not epl:
            epl = price_lines_global
        row["evidence_price_lines"] = epl[:4]
        # per-variant mismatch diag
        mv = row["price"]["monthly_value_usd"]; tm = row["price"]["term_months"]; fv = row["price"]["full_value_usd"]
        mismatch_flag, mismatch_pct = False, None
        if mv and tm and fv and fv > 0:
            approx = mv * tm
            mismatch_pct = abs(approx - fv) / fv
            mismatch_flag = mismatch_pct > 0.05 and not row["price"]["as_low_as"]
        row["price_mismatch_flag"] = mismatch_flag
        row["price_mismatch_pct"] = round(mismatch_pct, 4) if mismatch_pct is not None else None
        grid.append(row)
    d["variant_grid"] = grid

    # Top-level mismatch diag (global)
    mv = d["price"]["monthly_value_usd"]; tm = d["price"]["term_months"]; fv = d["price"]["full_value_usd"]
    if mv and tm and fv and fv > 0:
        approx = mv * tm
        d["price_mismatch_pct"] = round(abs(approx - fv) / fv, 4)
        d["price_mismatch_flag"] = d["price_mismatch_pct"] > 0.05 and not d["price"].get("as_low_as", False)

    # Dedup + sort options
    d["storage"]["options"] = sorted(set([s.strip() for s in d["storage"]["options"] if s and isinstance(s,str)]))
    d["colors"]["options"]  = sorted(set([s.strip() for s in d["colors"]["options"]  if s and isinstance(s,str)]))
    return d

def expand_cross_product_if_needed(d: dict) -> dict:
    if d.get("price_scope") != "per-variant" and not d.get("variant_grid"):
        stor = d.get("storage",{}).get("options") or []
        cols = d.get("colors",{}).get("options") or []
        if stor and cols:
            price_lines_global = pick_price_lines(d.get("raw_blocks",{}).get("price_block",""))
            grid = []
            for s in stor:
                for c in cols:
                    grid.append({
                        "storage": s,
                        "color": c,
                        "price": {
                            "monthly_display": d["price"]["monthly_display"],
                            "monthly_value_usd": d["price"]["monthly_value_usd"],
                            "term_months": d["price"]["term_months"],
                            "full_display": d["price"]["full_display"],
                            "full_value_usd": d["price"]["full_value_usd"],
                            "as_low_as": bool(d["price"]["as_low_as"]),
                        },
                        "in_stock_flag": d.get("availability",{}).get("in_stock_flag"),
                        "promo_snippets": d["price"].get("promo_snippets") or [],
                        "price_source": "global",
                        "grid_method": "fallback-cross",
                        "evidence": (d.get("raw_blocks",{}).get("storage_block","") + " | " +
                                     d.get("raw_blocks",{}).get("colors_block",""))[:600],
                        "evidence_price_lines": price_lines_global[:4],
                        "price_mismatch_flag": False,
                        "price_mismatch_pct": None
                    })
            d["variant_grid"] = grid
    return d

def conservative_availability(d: dict) -> dict:
    txt = (d.get("availability", {}).get("in_stock_text") or "").lower()
    if "out of stock" in txt:
        d["availability"]["in_stock_flag"] = False
    elif any(k in txt for k in ["in stock", "available today", "express pickup", "pick up today", "free express pickup"]):
        d["availability"]["in_stock_flag"] = True
    else:
        d["availability"]["in_stock_flag"] = None
    return d

def collapse_to_global_if_identical(d: dict) -> dict:
    grid = d.get("variant_grid") or []
    if not grid:
        return d
    pairs = set()
    for v in grid:
        pr = v.get("price", {}) or {}
        triple = (pr.get("monthly_value_usd"), pr.get("full_value_usd"), pr.get("term_months"))
        if all(x is not None for x in triple):
            pairs.add(triple)
        else:
            pairs.add((None,None,None))
    nonnull = [t for t in pairs if t != (None,None,None)]
    if nonnull and len(nonnull) == 1 and (None,None,None) not in pairs:
        d["price_scope"] = "global"
        for v in d["variant_grid"]:
            v["price_source"] = "global"
            v.setdefault("grid_method","observed")
    return d

def backfill_variant_prices_from_global(d: dict) -> dict:
    if d.get("price_scope") != "per-variant":
        return d
    gp = d.get("price",{}) or {}
    g_monthly, g_full, g_term = gp.get("monthly_value_usd"), gp.get("full_value_usd"), gp.get("term_months")
    if g_monthly is None and g_full is None:
        return d
    for v in d.get("variant_grid") or []:
        pr = v.get("price",{}) or {}
        if pr.get("monthly_value_usd") is None and pr.get("full_value_usd") is None:
            pr["monthly_value_usd"] = g_monthly
            pr["full_value_usd"] = g_full
            pr["term_months"] = g_term
            pr["monthly_display"] = pr.get("monthly_display") or gp.get("monthly_display")
            pr["full_display"] = pr.get("full_display") or gp.get("full_display")
            pr["as_low_as"] = bool(pr.get("as_low_as") or gp.get("as_low_as"))
            v["price"] = pr
            if v.get("price_source") != "per-variant":
                v["price_source"] = "global-fallback"
    return d

# ---------- NEW: repair + dedupe the variant grid ----------
def _norm_label(x: Optional[str]) -> Optional[str]:
    if x is None: return None
    s = re.sub(r"\s+"," ", x.strip().lower())
    return s

def _row_price_score(pr: Dict[str,Any]) -> int:
    return sum(1 for k in ("monthly_value_usd","full_value_usd","term_months") if pr.get(k) is not None) + (1 if pr.get("as_low_as") else 0)

def repair_variant_grid(d: dict) -> dict:
    """
    Repairs the variant grid:
      - Backfills single-option storage/color onto rows missing them
      - Dedupe by (storage,color), keeping the row with richer price/evidence
      - Add any missing storage×color combos using global price (price_source='global-fallback')
      - Normalize variant-level in_stock_flag vs parent availability:
          * If parent is True/False -> inherit unless variant text explicitly says 'out of stock'
          * If parent is None     -> never assert True; set False only if variant text says 'out of stock', else None
    """
    stor_opts = d.get("storage",{}).get("options") or []
    color_opts = d.get("colors",{}).get("options") or []
    sole_stor = stor_opts[0] if len(stor_opts)==1 else None
    sole_color = color_opts[0] if len(color_opts)==1 else None
    price_lines_global = pick_price_lines(d.get("raw_blocks",{}).get("price_block",""))
    gp = d.get("price",{}) or {}

    # fill missing single-option values, dedupe by normalized (storage,color)
    chosen: Dict[Tuple[Optional[str],Optional[str]], Dict[str,Any]] = {}
    for row in d.get("variant_grid", []) or []:
        if row.get("color") is None and sole_color:
            row["color"] = sole_color
        if row.get("storage") is None and sole_stor:
            row["storage"] = sole_stor
        key = (_norm_label(row.get("storage")), _norm_label(row.get("color")))
        if key[0] is None or key[1] is None:
            # skip incomplete keys; they'll be added via repair-cross below
            continue
        cur = chosen.get(key)
        if not cur:
            chosen[key] = row
        else:
            # keep richer price/evidence
            cur_score = _row_price_score(cur.get("price",{}) or {})
            new_score = _row_price_score(row.get("price",{}) or {})
            if new_score > cur_score or (new_score == cur_score and len(row.get("evidence_price_lines") or []) > len(cur.get("evidence_price_lines") or [])):
                chosen[key] = row

    # ensure all combos from options exist
    exp_stor = stor_opts or sorted({k[0] for k in chosen.keys() if k[0]})
    exp_cols = color_opts or sorted({k[1] for k in chosen.keys() if k[1]})
    for s in exp_stor:
        for c in exp_cols:
            key = (_norm_label(s), _norm_label(c))
            if key not in chosen:
                chosen[key] = {
                    "storage": s,
                    "color": c,
                    "price": {
                        "monthly_display": gp.get("monthly_display"),
                        "monthly_value_usd": gp.get("monthly_value_usd"),
                        "term_months": gp.get("term_months"),
                        "full_display": gp.get("full_display"),
                        "full_value_usd": gp.get("full_value_usd"),
                        "as_low_as": bool(gp.get("as_low_as")),
                    },
                    "in_stock_flag": d.get("availability",{}).get("in_stock_flag"),
                    "promo_snippets": gp.get("promo_snippets") or [],
                    "price_source": "global-fallback",
                    "grid_method": "repair-cross",
                    "evidence": (d.get("raw_blocks",{}).get("storage_block","") + " | " + d.get("raw_blocks",{}).get("colors_block",""))[:600],
                    "evidence_price_lines": price_lines_global[:4],
                    "price_mismatch_flag": False,
                    "price_mismatch_pct": None
                }

    # --- Normalize variant-level availability against parent ---
    parent_flag = d.get("availability", {}).get("in_stock_flag")
    for v in chosen.values():
        t = " ".join(filter(None, [
            v.get("evidence",""),
            " ".join(v.get("evidence_price_lines") or [])
        ])).lower()
        if parent_flag is not None:
            # Parent definitive → inherit unless variant explicitly says OOS
            v["in_stock_flag"] = False if "out of stock" in t else bool(parent_flag)
        else:
            # Parent ambiguous → never assert True; only set False if explicit OOS
            v["in_stock_flag"] = False if "out of stock" in t else None

    # write back sorted list (by storage then color)
    def sort_key(item):
        s, c = item.get("storage") or "", item.get("color") or ""
        return (s, c)
    d["variant_grid"] = sorted(chosen.values(), key=sort_key)
    return d


def compute_missing(d: dict) -> List[str]:
    missing = []
    if not d.get("title"): missing.append("title")
    p = d.get("price",{})
    if not (p.get("monthly_value_usd") or p.get("full_value_usd") or p.get("monthly_display") or p.get("full_display")):
        missing.append("price.signal")
    if not d.get("storage",{}).get("options"): missing.append("storage.options")
    if not d.get("colors",{}).get("options"): missing.append("colors.options")
    if not d.get("variant_grid"): missing.append("variant_grid")
    return sorted(set(missing))

# ---------- Main ----------
def main():
    ap = argparse.ArgumentParser()
    load_dotenv()
    print(os.getenv("OPENAI_API_KEY"))
    ap.add_argument("--url", required=True)
    ap.add_argument("--category", default="smartphones",
                    choices=["smartphones","tablets","watches","hotspots","unknown"])
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    if not OPENAI_API_KEY:
        print("ERROR: OPENAI_API_KEY not set", file=sys.stderr)
        sys.exit(2)

    # Scrape (no injection)
    pieces = fetch_pdp_text(args.url)

    # Prompts -> LLM
    system = build_system_prompt()
    user   = build_user_prompt(args.url, pieces, args.category)
    raw = openai_chat_json(system, user) or {}

    # Seed raw_blocks hints
    raw_blocks_hint = {"price_block":"","availability_block":"","storage_block":"","colors_block":"","specs_block":""}
    if isinstance(raw.get("raw_blocks"), dict):
        for k in raw_blocks_hint.keys():
            raw_blocks_hint[k] = raw["raw_blocks"].get(k, "") or ""

    # Normalize + diagnostics
    digest = coerce_and_fill(raw, args.url, args.category, raw_blocks_hint)

    # Force current timestamp + conservative availability
    digest["captured_at"] = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    digest = conservative_availability(digest)

    # Cross-product if needed, backfill, collapse if identical, then REPAIR grid
    digest = expand_cross_product_if_needed(digest)
    digest = backfill_variant_prices_from_global(digest)
    digest = collapse_to_global_if_identical(digest)
    digest = repair_variant_grid(digest)

    # NEW: normalize variant-level availability vs parent
    parent_flag = digest.get("availability", {}).get("in_stock_flag")
    if parent_flag is not None:
        # Parent definitive → inherit unless variant explicitly says "Out of stock"
        for v in digest.get("variant_grid") or []:
            txt = " ".join((v.get("evidence",""), " ".join(v.get("evidence_price_lines") or []))).lower()
            if "out of stock" in txt:
                v["in_stock_flag"] = False
            else:
                v["in_stock_flag"] = bool(parent_flag)
    else:
        # Parent ambiguous → only set True/False if variant evidence is explicit
        for v in digest.get("variant_grid") or []:
            t = " ".join((v.get("evidence",""), " ".join(v.get("evidence_price_lines") or []))).lower()
            if any(k in t for k in ["in stock","available today","express pickup","pick up today","free express pickup"]):
                v["in_stock_flag"] = True
            elif "out of stock" in t:
                v["in_stock_flag"] = False
            else:
                v["in_stock_flag"] = None

    # Our own missing list
    digest["missing"] = compute_missing(digest)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, separators=(",",":"))
    print(json.dumps(digest, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
