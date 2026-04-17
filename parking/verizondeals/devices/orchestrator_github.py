#!/usr/bin/env python3
# Orchestrate Verizon devices pipeline for the GitHub repo layout.
# Scripts expected in: repo_root/src/*.py
# Steps:
#   1) (optional) scrape links
#   2) validate links (dedupe/filter/tag)
#   3) extract PDPs with LLM (one JSON per URL)
#   4) reduce to normalized rows (CSV/JSONL) + device docs
# Use --use-links to skip scraping and pass a preexisting .txt of URLs.

import argparse, os, sys, time, glob, json, hashlib, subprocess
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent
SRC  = REPO
OUT  = REPO / "outputs"

def banner(msg: str):
    print("\n" + "=" * 80)
    print(f"[{datetime.utcnow().isoformat(timespec='seconds')}Z] {msg}")
    print("=" * 80)

def run(cmd, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"$ {' '.join(cmd)}\n\n"); log.flush()
        proc = subprocess.Popen(cmd, cwd=str(REPO),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in proc.stdout:
            sys.stdout.write(line); log.write(line)
        proc.wait()
        return proc.returncode

def latest(pattern: str) -> str | None:
    files = sorted(glob.glob(pattern), key=lambda p: os.path.getmtime(p), reverse=True)
    return files[0] if files else None

def sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()

def main():
    from dotenv import load_dotenv
    load_dotenv() 

    ap = argparse.ArgumentParser(description="Run the Verizon devices pipeline end-to-end (GitHub/src layout).")
    ap.add_argument("--pages", type=int, default=6, help="How many /smartphones/page-N/ pages to scan")
    ap.add_argument("--sleep", type=float, default=0.6, help="Delay (seconds) between PDP extractions")
    ap.add_argument("--category", default="smartphones",
                    choices=["smartphones","tablets","watches","hotspots","unknown"])
    ap.add_argument("--out", default=str(OUT), help="Outputs folder (default: ./outputs)")
    ap.add_argument("--use-links", default=None, help="Reuse existing links .txt (skips scrape)")
    ap.add_argument("--model", default=os.getenv("OPENAI_MODEL","gpt-4o-mini"),
                    help="OpenAI model for extractor")
    args = ap.parse_args()

    outputs_dir = Path(args.out); outputs_dir.mkdir(parents=True, exist_ok=True)
    ts_run = datetime.utcnow().strftime("%Y%m%d_%H%M%SZ")
    run_dir  = outputs_dir / "runs" / ts_run
    logs_dir = run_dir / "logs"
    run_dir.mkdir(parents=True, exist_ok=True); logs_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "started_at": datetime.utcnow().isoformat(timespec="seconds")+"Z",
        "pages": args.pages, "sleep": args.sleep, "category": args.category,
        "model": args.model, "paths": {}, "counts": {}
    }

    # 1) SCRAPE (optional)
    if args.use_links:
        banner(f"STEP 1 (SKIP SCRAPE): using links file → {args.use_links}")
        links_txt = Path(args.use_links)
        if not links_txt.exists():
            print(f"!! links file not found: {links_txt}"); sys.exit(2)
    else:
        banner(f"STEP 1: Scrape /smartphones/ pages (max={args.pages})")
        rc = run([sys.executable, str(SRC / "scrape_verizon_devices_links.py"),
                  "--max", str(args.pages), "--out", str(outputs_dir)],
                 logs_dir / "01_scrape.log")
        if rc != 0: print("!! Scrape step failed"); sys.exit(rc)
        p = latest(str(outputs_dir / "devices_*.txt"))
        if not p: print("!! devices_*.txt not found after scrape"); sys.exit(3)
        links_txt = Path(p)
    summary["paths"]["links_txt"] = str(links_txt)

    # 2) VALIDATE
    banner("STEP 2: Validate links (dedupe/filter/tag NEW/CPO)")
    rc = run([sys.executable, str(SRC / "validate_verizon_device_links.py"),
              "--in", str(links_txt), "--out", str(outputs_dir), "--sleep", str(args.sleep)],
             logs_dir / "02_validate.log")
    if rc != 0: print("!! Validate step failed"); sys.exit(rc)

    valid_all  = latest(str(outputs_dir / "devices_valid_[0-9]*.txt"))
    valid_json = latest(str(outputs_dir / "devices_valid_[0-9]*.json"))
    if not valid_all or not valid_json:
        print("!! validated ALL list/json not found"); sys.exit(4)
    summary["paths"]["validated_all_txt"]  = valid_all
    summary["paths"]["validated_all_json"] = valid_json

    # 3) EXTRACT (LLM)
    banner("STEP 3: Extract PDP digests with LLM")
    if not os.getenv("OPENAI_API_KEY"):
        print("!! OPENAI_API_KEY not set in environment"); sys.exit(5)

    ts_extr  = datetime.utcnow().strftime("%Y%m%d_%H%M%SZ")
    extr_dir = outputs_dir / "extractor" / f"full_{ts_extr}"
    extr_dir.mkdir(parents=True, exist_ok=True)
    summary["paths"]["extractor_dir"] = str(extr_dir)

    with open(valid_all, "r", encoding="utf-8") as f:
        urls = [u.strip() for u in f if u.strip()]
    total = len(urls); summary["counts"]["urls_total"] = total
    print(f"[extract] URLs: {total}")

    errors = []
    for idx, url in enumerate(urls, 1):
        slug = url.rstrip("/").split("/")[-1]
        h = sha1(url)[:8]
        out_path = extr_dir / f"{slug}_{h}.json"

        if out_path.exists() and out_path.stat().st_size > 0:
            print(f"[{idx}/{total}] skip (exists) {url}")
            continue

        print(f"[{idx}/{total}] extracting {out_path.name}")
        env = os.environ.copy(); env["OPENAI_MODEL"] = args.model
        proc = subprocess.run(
            [sys.executable, str(SRC / "llm_pdp_extractor.py"),
             "--url", url, "--category", args.category, "--out", str(out_path)],
            cwd=str(REPO), env=env, capture_output=True, text=True
        )
        with open(logs_dir / "03_extract.log", "a", encoding="utf-8") as elog:
            elog.write(f"$ python src/llm_pdp_extractor.py --url {url} --category {args.category} --out {out_path}\n")
            if proc.stdout: elog.write(proc.stdout)
            if proc.stderr: elog.write(proc.stderr)
        if proc.returncode != 0:
            errors.append(url)
            with open(extr_dir / "errors.log", "a", encoding="utf-8") as ef:
                ef.write(url + "\n")
        time.sleep(args.sleep)

    written = len(list(extr_dir.glob("*.json")))
    summary["counts"]["extract_written"] = written
    summary["counts"]["extract_errors"]  = len(errors)
    print(f"[extract] wrote {written} files (errors: {len(errors)}) - {extr_dir}")

    # 4) REDUCE
    banner("STEP 4: Reduce → normalized rows + device docs")
    ts_red = datetime.utcnow().strftime("%Y%m%d_%H%M%SZ")
    out_red = outputs_dir / "reduced" / ts_red
    out_red.mkdir(parents=True, exist_ok=True)

    rc = run([sys.executable, str(SRC / "reduce_normalize.py"),
              "--in", str(extr_dir), "--out", str(out_red), "--validator-json", str(valid_json)],
             logs_dir / "04_reduce.log")
    if rc != 0: print("!! Reduce step failed"); sys.exit(rc)

    rows_jsonl = latest(str(out_red / "devices_normalized_*.jsonl"))
    rows_csv   = latest(str(out_red / "devices_normalized_*.csv"))
    docs_jsonl = latest(str(out_red / "devices_docs_*.jsonl"))
    manifest   = latest(str(out_red / "manifest_*.json"))

    summary["paths"]["reduced_rows_jsonl"] = rows_jsonl
    summary["paths"]["reduced_rows_csv"]   = rows_csv
    summary["paths"]["reduced_device_docs_jsonl"] = docs_jsonl
    summary["paths"]["reduced_manifest"]   = manifest

    if manifest and os.path.exists(manifest):
        try:
            with open(manifest, "r", encoding="utf-8") as f:
                m = json.load(f)
            summary["counts"]["reduced_devices_seen"] = m.get("devices_seen")
            summary["counts"]["reduced_rows_emitted"] = m.get("rows_emitted")
        except Exception:
            pass

    summary["finished_at"] = datetime.utcnow().isoformat(timespec="seconds")+"Z"
    (run_dir / "run_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    banner("DONE")
    print(json.dumps(summary, indent=2))
    print("\nOutputs:")
    for k, v in summary["paths"].items():
        if v: print(f" - {k}: {v}")
        
    return rows_jsonl

if __name__ == "__main__":
    main()
