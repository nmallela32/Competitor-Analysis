# T-Mobile Device Data Pipeline

## Overview

End-to-end T-Mobile device pipeline:

1. **Collect** device PDP links  
2. **Validate** links (filter non-devices, dedupe)  
3. **Extract** PDPs → raw JSON (one per device)  
4. **Reduce/Normalize** → CSVs + compact JSON  
5. **Orchestrate** (1→4 in one command)

All scripts auto-create their own output folders; no manual mkdirs required.

Tested from WSL inside:


Windows paths will mirror under `C:\Users\<you>\Downloads\smart-crawl4ai\...`.

---

## Quick start

```bash
# 1) Create virtualenv (recommended)
python3 -m venv .venv
source .venv/bin/activate   # (Windows PowerShell: .\.venv\Scripts\Activate.ps1)

# 2) Install Python deps
pip install -r requirements.txt

# 3) One-time Playwright browsers
python -m playwright install
# (Linux/WSL only, if missing system libs)
python -m playwright install-deps

runs_tmobile/<TS>/
  tmp/
    collector_out/            # collector outputs (txt/json/log)
    validated_out/            # validator outputs (txt/json/manifest)
  data/
    curated/
      devices/
        tmobile_raw/          # extractor device JSONs + manifest
        tmobile_reduced/      # reduced CSV/JSON


requirements
crawl4ai==0.7.4
playwright>=1.46.0
requests>=2.31.0
beautifulsoup4>=4.12.3
pandas>=2.2.2
tqdm>=4.66.5
python-dateutil>=2.9.0.post0


One-Command Full Pipeline (Recommended)

Runs Collector → Validator → Extractor → Reducer automatically with timestamped folders:

python orchestrate_tmobile_pipeline.py --extract-limit 5 --verbose-extractor

A) Collect PDP Links
python tmobile_collect_links_crawl4ai.py --max-pages 0 --verbose


Creates timestamped tmobile_smartphones_urls_*.txt/json in outputs/.

B) Validate Links
# Auto-pick newest collector TXT
python validate_tmobile_device_links.py --out outputs

# OR pick explicitly
python validate_tmobile_device_links.py \
  --in outputs/tmobile_smartphones_urls_YYYYMMDD_HHMMSSZ_<hash>.txt \
  --out outputs


Generates timestamped devices_valid_*.txt/json under outputs/.
Skips writing CPO file if 0 rows so downstream always works.

C) Extract PDPs

Batch mode (auto-detect newest validated “new” TXT):

python llm_pdp_extractor_tmobile.py \
  --out data/curated/devices/tmobile_raw \
  --limit 5 \
  --sleep 0.5 \
  --verbose


Single URL:

python llm_pdp_extractor_tmobile.py \
  --url "https://www.t-mobile.com/cell-phone/apple-iphone-17-pro" \
  --out data/curated/devices/tmobile_raw \
  --verbose

D) Reduce to CSV/JSON
python tmobile_reduce_device.py \
  --in-dir data/curated/devices/tmobile_raw \
  --out-dir data/curated/devices/tmobile_reduced


Outputs:

tmobile_devices_*.csv

tmobile_devices_*.json

5️⃣ Auto-Created Folders

outputs/

runs_tmobile/<TIMESTAMP>/...

data/curated/devices/tmobile_raw

data/curated/devices/tmobile_reduced

No manual folder creation needed.

6️⃣ Troubleshooting

Playwright not installed → python -m playwright install

Linux deps → python -m playwright install-deps

Permission denied → run from a writable project path

Proxy issues → ensure open internet

Empty CPO file → automatically skipped if 0 rows

7️⃣ Typical End-to-End Run
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install
python orchestrate_tmobile_pipeline.py --extract-limit 5 --verbose-extractor


You’ll see live logs:

Collector — listing pages & counts

Validator — checked/valid counts

Extractor — device details (title, storage/color, prices)

Reducer — summary CSV/JSON

Final outputs land under:

runs_tmobile/<TIMESTAMP>/data/curated/devices/
  ├─ tmobile_raw/
  └─ tmobile_reduced/