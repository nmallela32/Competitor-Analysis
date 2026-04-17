#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Single-mode Verizon Deals scraper (Playwright, Chromium).
- Renders JS
- Extracts real promo tiles (filters FAQ/ARIA/carousel junk)
- Pulls tooltip disclaimers, CTAs (abs URLs), images (incl. lazy & CSS bg)
- Adds evidence_lines + helpful flags; de-dupes; writes JSONL
"""

import argparse, json, os, re, sys, hashlib
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

# ---------- Utilities

def log(msg, verbose=True):
    if verbose:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        print(f"[{now}] {msg}", flush=True)

def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())

def sentencify(text: str):
    t = norm_space(text)
    if not t:
        return []
    parts = re.split(r"(?:\.\s+|;+\s+|·\s+|•\s+|—\s+| - | – | \| |\n|<br\s*/?>)", t, flags=re.I)
    out = []
    for p in parts:
        p = norm_space(re.sub(r"<[^>]+>", " ", p))
        if len(p) >= 3:
            out.append(p)
    return out

def is_bad_heading(t: str) -> bool:
    return bool(re.search(r"^Slide\s+\d+\s+of\s+\d+", t, re.I))

def is_faq_like(t: str) -> bool:
    return bool(re.search(r"\b(FAQ|Have questions|How can I|Does Verizon|Where can I find)\b", t, re.I))

def canonical_key(d: dict) -> str:
    base = "|".join([
        norm_space(d.get("section_header", "")),
        norm_space(d.get("tile_title", "")),
        norm_space(d.get("tile_teaser", "")),
        norm_space(d.get("tile_text_full", "")),
    ])
    return hashlib.sha256(base.encode("utf-8")).hexdigest()

def ensure_abs(url, base):
    try:
        return url if bool(urlparse(url).netloc) else urljoin(base, url)
    except Exception:
        return url

# ---------- Scraper

def scrape(url, out_path, save_html=False, wait_ms=2000, timeout_ms=35000, verbose=True):
    from playwright.sync_api import sync_playwright

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent=("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")
        )
        page = ctx.new_page()

        log(f"Fetch: {url}", verbose)
        resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_load_state("networkidle", timeout=timeout_ms)
        page.wait_for_timeout(wait_ms)

        title = page.title()
        status = resp.status if resp else "n/a"
        body_html = page.content()
        log(f" → HTTP {status}, title='{title}'", verbose)
        if save_html:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            html_path = os.path.join(os.path.dirname(out_path), f"verizon_deals_raw_{stamp}.html")
            with open(html_path, "w", encoding="utf-8") as fh:
                fh.write(body_html)
            log(f" saved raw html → {html_path}", verbose)

        # Mark FAQ/ARIA/footers to skip
        page.evaluate("""
            () => {
              const markSkip = (sel) => document.querySelectorAll(sel)
                .forEach(n => n.setAttribute('data-skip','1'));
              markSkip('.cmp-accordion, details, [role="region"][aria-label*="FAQ" i]');
              markSkip('[aria-live], [role="status"]');
              markSkip('footer, nav, [data-testid="site-footer"]');
            }
        """)

        # JS extraction block (fixed JS syntax)
        tiles = page.evaluate("""
          () => {
            const $$ = (sel, root=document) => Array.from(root.querySelectorAll(sel));
            const normSpace = s => (s || '').replace(/\\s+/g,' ').trim();
            const getText = el => normSpace(el ? el.innerText : "");
            const looksPromo = (n) => {
              const cls = `${n.className||''} ${n.id||''}`;
              return /(promo|card|tile|teaser|cmp-|carousel|banner|hero)/i.test(cls);
            };
            const hasCTA = (n) => Array.from(n.querySelectorAll('a,button'))
              .some(a => /shop|learn|details|review|get started|check|buy|see details|availability/i
                .test((a.innerText || a.getAttribute('aria-label') || '').trim()));

            // Collect candidates
            const candidates = new Set();
            const nodes = Array.from(document.querySelectorAll('section,div,li'));
            for (const node of nodes) {
              if (node.offsetParent === null) continue;
              if (node.closest('[data-skip="1"]')) continue;
              const txt = (node.innerText || '').trim();
              if (!txt) continue;
              if (/^Slide\\s+\\d+\\s+of\\s+\\d+/i.test(txt)) continue;
              if (/(FAQ|Have questions|How can I|Does Verizon|Where can I find)/i.test(txt)) continue;

              const r = node.getBoundingClientRect();
              const area = r.width * r.height;
              if (area <= 5 || area > (window.innerWidth * window.innerHeight * 0.9)) continue;

              const kw = /\\b(on us|up to|save|gift card|% off|get it|trade-?in|new line|no trade|any condition)\\b/i.test(txt);
              const hd = node.querySelector('h1,h2,h3,h4,h5,h6');
              if ((kw && (hd || hasCTA(node))) || looksPromo(node)) {
                candidates.add(node);
              }
            }

            const extractBGImages = (el) => {
              const urls = new Set();
              const scan = (n) => {
                try {
                  const cs = getComputedStyle(n);
                  const bg = cs.backgroundImage || '';
                  const m = bg.match(/url\\(([^)]+)\\)/g);
                  if (m) {
                    m.forEach(u => {
                      const clean = u.replace(/^url\\(["']?/, '').replace(/["']?\\)$/, '');
                      if (clean && !clean.startsWith('data:')) urls.add(clean);
                    });
                  }
                } catch(e){}
                Array.from(n.children||[]).forEach(scan);
              };
              scan(el);
              return Array.from(urls);
            };

            const results = [];

            for (const node of Array.from(candidates)) {
              const nodeText = getText(node);
              if (/^Slide\\s+\\d+\\s+of\\s+\\d+/i.test(nodeText)) continue;
              if (/(FAQ|accordion)/i.test(node.className || "")) continue;

              const ownHeading = node.querySelector('h1,h2,h3,h4,h5,h6');
              const tile_title = getText(ownHeading);

              let tile_teaser = "";
              const teaserNode = node.querySelector('.promo-preview-subhead, .u-text--16, p, .subhead, .teaser');
              if (teaserNode) tile_teaser = getText(teaserNode);

              const tile_text_full = getText(node);

              // section header: closest ancestor heading, else previous sibling heading, else title
              let section_header = "";
              let parent = node.parentElement;
              while (parent && !section_header) {
                const ph = parent.querySelector(':scope > h1, :scope > h2, :scope > h3, :scope > h4, :scope > h5, :scope > h6');
                if (ph) section_header = getText(ph);
                parent = parent.parentElement;
              }
              if (!section_header) {
                let prev = node.previousElementSibling;
                while (prev && !section_header) {
                  const ph = prev.querySelector('h1,h2,h3,h4,h5,h6');
                  if (ph) section_header = getText(ph);
                  prev = prev.previousElementSibling;
                }
              }
              if (!section_header) section_header = tile_title;

              // Tooltips -> disclaimers
              const tooltipTexts = Array.from(node.querySelectorAll('.vzrf-tooltip'))
                .map(t => t.getAttribute('data-tooltip-content') || t.getAttribute('aria-label') || "")
                .map(normSpace)
                .filter(Boolean);
              const disclaimer_text = normSpace(tooltipTexts.join(" "));

              // CTA links (keep any visible link/button; mark abs_url in Python)
              const ctas = [];
              const seen = new Set();
              Array.from(node.querySelectorAll('a,button')).forEach(a => {
                const txt = normSpace(a.innerText || a.getAttribute('aria-label') || "");
                const href = a.getAttribute('href') || "";
                const looksCTA = /shop|learn|details|review|get started|check availability|buy|see details/i.test(txt);
                if ((looksCTA || txt) && (href || a.tagName.toLowerCase() === 'button')) {
                  const rec = { text: txt, href: href || "" };
                  const sig = JSON.stringify(rec);
                  if (!seen.has(sig)) { seen.add(sig); ctas.push(rec); }
                }
              });

              // Images (img+source src/srcset + CSS backgrounds)
              const imgs = [];
              Array.from(node.querySelectorAll('img,picture source')).forEach(el => {
                const src = el.getAttribute('src') || el.getAttribute('data-src') || "";
                const srcset = el.getAttribute('srcset') || el.getAttribute('data-srcset') || "";
                if (src) imgs.push(src);
                if (srcset) {
                  srcset.split(',').forEach(part => {
                    const u = (part || '').trim().split(/\s+/)[0];
                    if (u) imgs.push(u);
                  });
                }
              });
              extractBGImages(node).forEach(u => imgs.push(u));
              const images = Array.from(new Set(imgs));

              // Evidence lines
              const evidence_lines = [];
              [tile_title, tile_teaser, tile_text_full, disclaimer_text]
                .map(x => (x||"").trim())
                .forEach(x => {
                  if (x) {
                    x.split(/\\n+/).forEach(y => {
                      const s = normSpace(y);
                      if (s && !/^Slide\\s+\\d+\\s+of\\s+\\d+/.test(s)) evidence_lines.push(s);
                    });
                  }
                });

              results.push({
                section_header,
                tile_title,
                tile_teaser,
                tile_text_full,
                disclaimer_text,
                tile_html_snippet: node.outerHTML,  // debug; reducer can ignore
                cta_links: ctas,
                images,
                evidence_lines
              });
            }

            return results;
          }
        """)

        # Normalize & filter in Python
        cleaned = []
        for t in tiles:
            if not (t.get("tile_title") or t.get("tile_teaser")):
                teaser = t.get("tile_teaser", "")
                if not re.search(r"(on us|save|up to|gift card|% off|get it|trade-?in|no trade|new line|any condition)", teaser, re.I):
                    continue

            if t.get("tile_title") and is_bad_heading(t["tile_title"]):
                continue
            block_text = " ".join([t.get("tile_title",""), t.get("tile_teaser",""), t.get("tile_text_full","")])
            if is_faq_like(block_text):
                continue

            # Fix CTA absolute URLs
            for c in t.get("cta_links", []):
                href = c.get("href")
                c["abs_url"] = ensure_abs(href, url) if href else ""

            # Fix images to abs & cap count
            abs_imgs = []
            for im in t.get("images", []):
                abs_imgs.append(ensure_abs(im, url))
            t["images"] = list(dict.fromkeys(abs_imgs))[:8]

            # Evidence lines (sentence-ified)
            ev = []
            for src in [t.get("tile_title"), t.get("tile_teaser"), t.get("tile_text_full"), t.get("disclaimer_text")]:
                for s in sentencify(src or ""):
                    ev.append(s)
            t["evidence_lines"] = list(dict.fromkeys(ev))[:20]

            # Flags for reducer
            txt = " ".join([
                t.get("tile_title",""),
                t.get("tile_teaser",""),
                t.get("tile_text_full",""),
                t.get("disclaimer_text","")
            ]).lower()
            t["mentions_trade_in"] = ("trade-in" in txt) or ("trade in" in txt)
            t["mentions_new_line"] = ("new line" in txt)
            t["mentions_no_trade_in"] = ("no trade-in" in txt) or ("no trade in" in txt)
            t["mentions_any_condition"] = ("any condition" in txt)
            t["mentions_on_us"] = ("on us" in txt)
            t["mentions_gift_card"] = ("gift card" in txt)

            t["category"] = None
            t["source_url"] = url
            t["page_title"] = title
            t["captured_at"] = datetime.now(timezone.utc).isoformat()

            cleaned.append(t)

        # De-duplicate
        deduped, seen = [], set()
        for t in cleaned:
            key = canonical_key(t)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(t)

        log(f"Candidates: {len(tiles)}; kept: {len(cleaned)}; unique: {len(deduped)}", verbose)

        with open(out_path, "w", encoding="utf-8") as fh:
            for t in deduped:
                fh.write(json.dumps(t, ensure_ascii=False) + "\n")
        log(f"Wrote JSONL → {out_path}", verbose)

        browser.close()

# ---------- CLI

def main():
    ap = argparse.ArgumentParser(description="Single-mode Verizon Deals scraper")
    ap.add_argument("--url", default="https://www.verizon.com/deals/", help="Page to scrape")
    ap.add_argument("--out", default="outputs/verizon_deals_tiles.jsonl", help="Output JSONL path")
    ap.add_argument("--save-html", action="store_true", help="Save rendered HTML snapshot alongside output")
    ap.add_argument("--wait-ms", type=int, default=2000, help="Extra wait after network idle (ms)")
    ap.add_argument("--timeout", type=int, default=35, help="Page timeout (seconds)")
    ap.add_argument("--quiet", action="store_true", help="Reduce console output")
    args = ap.parse_args()

    try:
        scrape(
            url=args.url,
            out_path=args.out,
            save_html=args.save_html,
            wait_ms=args.wait_ms,
            timeout_ms=args.timeout*1000,
            verbose=not args.quiet
        )
    except Exception as e:
        log(f"ERROR: {e}", verbose=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
