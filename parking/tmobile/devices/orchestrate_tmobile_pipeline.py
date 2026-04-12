#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
T-Mobile devices end-to-end pipeline:
1) Collect PDP links
2) Validate/clean links
3) Extract each PDP to raw JSON (skips if output already exists)
4) Reduce each raw JSON to normalized JSON
5) Aggregate ALL reduced JSONs into combined CSV + JSON

This script is intentionally "glue only" and does not change your
collector/validator/extractor/reducer — it shells out to them.

Default command templates assume the following CLIs:
- tmobile_collect_links_crawl4ai.py:  --out <txt>
- validate_tmobile_device_links.py:   --in <txt> --out <txt>
- llm_pdp_extractor_tmobile.py:       --url <url> --category smartphones --out <dir-or-json> [--verbose]
- tmobile_reduce_device.py:           --in <raw.json> --out-dir <dir>

If your flags differ, override with --collect-cmd/--validate-cmd/--extract-cmd/--reduce-cmd.
Use {in}, {out}, {url} placeholders in those templates.
"""

import argparse, csv, hashlib, json, os, sys, time, subprocess, shlex, glob
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional

import sys
import io
# Force stdout to UTF-8 (works on Windows, avoids cp1252 errors)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ----------------- helpers -----------------

def ts_utc():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

def run(cmd: str, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n$ {cmd}\n")
        log.flush()
        p = subprocess.Popen(shlex.split(cmd), 
                            stdout=subprocess.PIPE, 
                            stderr=subprocess.STDOUT, 
                            text=True,
                            encoding="utf-8",       # 👈 force UTF-8 decode
                            errors="replace"
                            )
        for line in p.stdout:  # type: ignore
            sys.stdout.write(line)
            log.write(line)
        p.wait()
        return p.returncode

def read_lines(path: Path) -> List[str]:
    if not path.exists(): return []
    with open(path, "r", encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip()]

def write_lines(path: Path, lines: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for ln in lines:
            f.write(ln + "\n")

def sha8(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]

def slugify(s: str) -> str:
    s = (s or "").strip().lower()
    s = "".join(ch if ch.isalnum() or ch in "-_ ." else "-" for ch in s)
    s = "-".join(filter(None, s.replace(" ", "-").split("-")))
    return s or "item"

def find_most_recent(pattern: str) -> Optional[Path]:
    matches = sorted(glob.glob(pattern))
    return Path(matches[-1]) if matches else None

def load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

# ----------------- aggregation -----------------

CSV_HEADERS = [
    "source","category","brand","model","url","captured_at",
    "storage","color","msrp","monthly","term_months","effective_total",
    "as_low_as","discount_pct","in_stock","sku_condition","is_cpo","family","series"
]

def device_to_rows(device: Dict[str, Any]) -> List[List[Any]]:
    """Map reduced JSON to CSV rows (one row per variant)."""
    src  = device.get("source")
    url  = device.get("url")
    br   = device.get("brand")
    mdl  = device.get("model")
    cap  = device.get("captured_at")
    # Optional denormalized hints
    family = device.get("family")
    series = device.get("series")
    category = device.get("category", "smartphones")

    rows: List[List[Any]] = []
    for v in device.get("variants", []):
        rows.append([
            src, category, br, mdl, url, cap,
            v.get("storage"), v.get("color"),
            v.get("msrp"), v.get("monthly"), v.get("term_months"),
            v.get("effective_total"), v.get("as_low_as"),
            v.get("discount_pct"),
            v.get("in_stock"),
            v.get("sku_condition"), v.get("is_cpo"),
            family, series
        ])
    return rows

def write_aggregates(reduced_dir: Path, out_dir: Path, run_tag: str):
    """Aggregate all reduced JSONs into combined CSV + JSON."""
    all_devices: List[Dict[str, Any]] = []
    all_rows: List[List[Any]] = []

    for p in sorted(reduced_dir.glob("*.json")):
        try:
            d = load_json(p)
        except Exception:
            continue
        all_devices.append(d)
        all_rows.extend(device_to_rows(d))

    agg_json = out_dir / f"combined_reduced_{run_tag}.json"
    save_json(all_devices, agg_json)

    agg_csv = out_dir / f"combined_reduced_{run_tag}.csv"
    with open(agg_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADERS)
        w.writerows(all_rows)

    print(f"[OK] Wrote:\n  JSON: {agg_json}\n  CSV:  {agg_csv}")

# ----------------- pipeline -----------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-root", default="runs_tmobile", help="Where to create timestamped run folders.")
    ap.add_argument("--sleep", type=float, default=1.0, help="Seconds to sleep between extractions.")
    ap.add_argument("--resume", action="store_true", help="Skip extraction for URLs that already have a raw JSON in this run.")
    ap.add_argument("--category", default="smartphones")

    # Command templates (override if your flags differ)
    ap.add_argument("--collect-cmd", default="python -m cicore.v1.tmobile.devices.tmobile_collect_links_crawl4ai --out {out}",
                    help="Command to collect links; must use {out}.")
    ap.add_argument("--validate-cmd", default="python -m cicore.v1.tmobile.devices.validate_tmobile_device_links --in {infile} --out {out}",
                    help="Command to validate links; must use {infile} and {out}.")
    ap.add_argument("--extract-cmd", default="python -m cicore.v1.tmobile.devices.llm_pdp_extractor_tmobile --url {url} --category {cat} --out {out}",
                    help="Command to extract a single PDP; must use {url}, {cat}, {out}.")
    ap.add_argument("--reduce-cmd", default="python -m cicore.v1.tmobile.devices.tmobile_reduce_device --in {infile} --out-dir {out}",
                    help="Command to reduce one raw JSON; must use {infile}, {out}.")

    # Optional: provide your own list to skip collection/validation
    ap.add_argument("--use-links", default="", help="Path to a prebuilt links .txt to use instead of running collection/validation.")
    ap.add_argument("--verbose-extractor", action="store_true", help="Append --verbose to extractor command.")

    args = ap.parse_args()

    run_tag = ts_utc()
    runs_root = Path(args.runs_root)
    run_dir = runs_root / run_tag
    log_dir = run_dir / "logs"
    tmp_dir = run_dir / "tmp"
    raw_dir = run_dir / "raw"
    reduced_dir = run_dir / "reduced"
    out_dir = run_dir / "outputs"

    for p in (log_dir, tmp_dir, raw_dir, reduced_dir, out_dir):
        p.mkdir(parents=True, exist_ok=True)

    # ---------- 1) Collect ----------
    links_raw = tmp_dir / f"tmobile_links_raw_{run_tag}.txt"
    if args.use_links:
        # User provided list
        links_raw = Path(args.use_links)
        if not links_raw.exists():
            print(f"[ERR] --use-links path not found: {links_raw}")
            sys.exit(2)
        print(f"[SKIP] Collect: using provided {links_raw}")
    else:
        collect_cmd = args.collect_cmd.format(out=str(links_raw))
        print(f"[RUN] Collecting links → {links_raw}")
        rc = run(collect_cmd, log_dir / "01_collect.log")
        if rc != 0:
            sys.exit(rc)

    # ---------- 2) Validate ----------
    links_valid = tmp_dir / f"tmobile_links_valid_{run_tag}.txt"
    if args.use_links:
        # If user passed an already validated list, just copy
        write_lines(links_valid, read_lines(links_raw))
        print(f"[OK] Copied links to {links_valid}")
    else:
        validate_cmd = args.validate_cmd.format(infile=str(links_raw), out=str(links_valid))
        print(f"[RUN] Validating links {links_valid}")
        rc = run(validate_cmd, log_dir / "02_validate.log")
        if rc != 0:
            sys.exit(rc)

    urls = read_lines(links_valid)
    if not urls:
        print("[WARN] No URLs to process after validation.")
        sys.exit(0)

    # ---------- 3) Extract each PDP ----------
    print(f"[RUN] Extracting {len(urls)} PDP(s) → {raw_dir}")
    failures = []
    for i, url in enumerate(urls, 1):
        # Skip if resume & a raw file for this URL already exists in this run dir
        already = any( str(p).endswith(".json") and sha8(url) in p.name for p in raw_dir.glob("*.json") )
        if args.resume and already:
            print(f"[SKIP] [{i}/{len(urls)}] {url} (found raw json in this run)")
            continue

        # Let extractor auto-name inside raw_dir (it supports directory for --out)
        cmd = args.extract_cmd.format(url=url, cat=args.category, out=str(raw_dir))
        if args.verbose_extractor:
            cmd += " --verbose"
        print(f"[RUN] [{i}/{len(urls)}] {url}")
        rc = run(cmd, log_dir / "03_extract.log")
        if rc != 0:
            print(f"[ERR] extractor exit={rc} url={url}")
            failures.append(url)
        time.sleep(args.sleep)

    if failures:
        print(f"[WARN] {len(failures)} extraction failures (see 03_extract.log)")

    # ---------- 4) Reduce each raw JSON ----------
    raw_files = sorted(raw_dir.glob("*.json"))
    if not raw_files:
        print("[WARN] No raw JSONs produced; aborting reduce.")
        sys.exit(0)

    print(f"[RUN] Reducing {len(raw_files)} file(s) → {reduced_dir}")
    for i, raw_path in enumerate(raw_files, 1):
        cmd = args.reduce_cmd.format(infile=str(raw_path), out=str(reduced_dir))
        print(f"[RUN] [{i}/{len(raw_files)}] reduce {raw_path.name}")
        rc = run(cmd, log_dir / "04_reduce.log")
        if rc != 0:
            print(f"[ERR] reducer exit={rc} input={raw_path}")

    # ---------- 5) Aggregate (JSON + CSV) ----------
    write_aggregates(reduced_dir, out_dir, run_tag)
    print(f"\n[DONE] Run folder: {run_dir}")

if __name__ == "__main__":
    main()
