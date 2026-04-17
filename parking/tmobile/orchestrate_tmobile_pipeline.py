#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import subprocess
import sys
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

# ---------------- helpers ----------------

def run_stream(cmd: list[str], cwd: Optional[str] = None, env: Optional[dict] = None) -> Tuple[int, str, str]:
    """
    Run a subprocess, stream stdout/stderr live to this console,
    and also capture them for parsing. Returns (code, stdout_text, stderr_text).
    """
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env or os.environ.copy(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1  # line-buffered
    )

    out_buf, err_buf = [], []

    # Read both pipes without blocking by interleaving
    # (simple approach: iterate until both pipes are closed)
    from select import select
    streams = [proc.stdout, proc.stderr]

    while streams:
        readable, _, _ = select([s for s in streams if s and not s.closed], [], [])
        for s in readable:
            line = s.readline()
            if not line:
                # EOF on this stream
                try:
                    s.close()
                except Exception:
                    pass
                streams = [x for x in streams if x and not x.closed]
                continue
            if s is proc.stdout:
                out_buf.append(line)
                # pass-through to user console
                sys.stdout.write(line)
                sys.stdout.flush()
            else:
                err_buf.append(line)
                sys.stderr.write(line)
                sys.stderr.flush()

    code = proc.wait()
    return code, "".join(out_buf), "".join(err_buf)

def newest_file(glob_pattern: str) -> Optional[str]:
    paths = list(Path(".").glob(glob_pattern))
    if not paths:
        return None
    return str(max(paths, key=lambda p: p.stat().st_mtime))

def ensure_dir(p: str) -> None:
    Path(p).mkdir(parents=True, exist_ok=True)

def now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

def parse_collector_txt(stdout: str) -> Optional[str]:
    """
    Collector prints a line like:
      TXT : /path/to/tmobile_smartphones_urls_....txt
    """
    m = re.search(r"^\s*TXT\s*:\s*(\S+)\s*$", stdout, flags=re.M)
    return m.group(1) if m else None

def parse_validator_txt(stdout: str) -> Optional[str]:
    """
    Prefer 'TXT (new): ...' else fallback to 'TXT (all): ...'
    """
    m_new = re.search(r"^\s*TXT\s*\(new\)\s*:\s*(\S+)\s*$", stdout, flags=re.M)
    if m_new:
        return m_new.group(1)
    m_all = re.search(r"^\s*TXT\s*\(all\)\s*:\s*(\S+)\s*$", stdout, flags=re.M)
    if m_all:
        return m_all.group(1)
    return None

def read_lines(path: str) -> list[str]:
    with open(path, "r", encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip()]

# ---------------- main ----------------

def main():
    ap = argparse.ArgumentParser(description="One-button T-Mobile devices pipeline (with live logs)")
    ap.add_argument("--runs-root", default="runs_tmobile", help="Root folder for run outputs")
    ap.add_argument("--collect-max-pages", type=int, default=0, help="Limit listing pages (0 = auto)")
    ap.add_argument("--extract-limit", type=int, default=0, help="Limit number of devices to extract (0 = all)")
    ap.add_argument("--extract-sleep", type=float, default=0.5, help="Sleep between devices (seconds)")
    ap.add_argument("--verbose-extractor", action="store_true", help="Pass --verbose to extractor")

    # Command templates (minimal change: extractor gets --in {input_txt})
    ap.add_argument("--collector-cmd", default="python3 tmobile_collect_links_crawl4ai.py --max-pages {max_pages} --out {out}",
                    help="Template for collector command")
    ap.add_argument("--validator-cmd", default="python3 validate_tmobile_device_links.py --in {input_txt} --out {out_dir}",
                    help="Template for validator command")
    ap.add_argument("--extractor-cmd", default="python3 llm_pdp_extractor_tmobile.py --in {input_txt} --out {out_dir} --limit {limit} --sleep {sleep} {verbosity}",
                    help="Template for extractor command (batch from validator output)")
    ap.add_argument("--reducer-cmd", default="python3 tmobile_reduce_device.py --in-dir {in_dir} --out-dir {out_dir}",
                    help="Template for reducer command")

    args = ap.parse_args()

    ts = now_stamp()
    run_root = Path(args.runs_root) / ts
    tmp_dir = run_root / "tmp"
    raw_dir = run_root / "data" / "curated" / "devices" / "tmobile_raw"
    red_dir = run_root / "data" / "curated" / "devices" / "tmobile_reduced"

    # ensure dirs
    ensure_dir(tmp_dir)
    ensure_dir(raw_dir)
    ensure_dir(red_dir)

    # 1) Collect
    collector_out_dir = tmp_dir / "collector_out"
    ensure_dir(collector_out_dir)
    print(f"[🧲 Collect] writing to → {collector_out_dir}")
    collect_cmd = args.collector_cmd.format(
        max_pages=args.collect_max_pages,
        out=str(collector_out_dir),
    ).split()

    code, out, err = run_stream(collect_cmd)
    if code != 0:
        print("[ERROR] Collector failed.")
        sys.exit(1)

    collected_txt = parse_collector_txt(out)
    if not collected_txt:
        # fallback to newest *.txt in collector_out_dir
        collected_txt = newest_file(str(collector_out_dir / "*.txt"))

    if not collected_txt or not Path(collected_txt).exists():
        print("[ERROR] No collected link TXT found.")
        sys.exit(1)

    # 2) Validate
    validator_out_dir = tmp_dir / "validated_out"
    ensure_dir(validator_out_dir)
    print(f"[🔎 Validate] using → {collected_txt}")
    validate_cmd = args.validator_cmd.format(
        input_txt=str(collected_txt),
        out_dir=str(validator_out_dir),
    ).split()

    code, vout, verr = run_stream(validate_cmd)
    if code != 0:
        print("[ERROR] Validator failed.")
        sys.exit(1)

    validated_txt = parse_validator_txt(vout)
    if not validated_txt:
        validated_txt = newest_file(str(validator_out_dir / "devices_valid_*.txt"))
    if not validated_txt or not Path(validated_txt).exists():
        print("[ERROR] No validated TXT produced.")
        sys.exit(1)

    # 3) Extract (pass the exact validated list into extractor)
    print(f"[📦 Extract] → raw JSONs to {raw_dir}")
    verbosity = "--verbose" if args.verbose_extractor else ""
    extract_cmd = args.extractor_cmd.format(
        input_txt=str(validated_txt),
        out_dir=str(raw_dir),
        limit=args.extract_limit,
        sleep=args.extract_sleep,
        verbosity=verbosity,
    ).split()

    code, eout, eerr = run_stream(extract_cmd)
    if code != 0:
        print("[ERROR] Extractor failed.")
        sys.exit(1)

    raw_count = len(list(Path(raw_dir).glob("*.json")))
    print(f"[📄 Extract.done] JSONs: {raw_count}")
    if raw_count == 0:
        print("[WARN] No extractor JSONs found — continuing, but reducer will have nothing to process.")

    # 4) Reduce
    print(f"[🧰 Reduce] → reduced JSON + CSV to {red_dir}")
    reduce_cmd = args.reducer_cmd.format(
        in_dir=str(raw_dir),
        out_dir=str(red_dir),
    ).split()

    code, rout, rerr = run_stream(reduce_cmd)
    if code != 0:
        print("[ERROR] Reducer failed.")
        sys.exit(1)

    # wrap up
    print("\n✅ DONE")
    print(f"Run root: {run_root}")
    print(f"Collected TXT: {collected_txt}")
    print(f"Validated TXT: {validated_txt}")
    print(f"Raw JSON dir: {raw_dir} ({raw_count} files)")
    print(f"Reduced dir : {red_dir}")

if __name__ == "__main__":
    main()
