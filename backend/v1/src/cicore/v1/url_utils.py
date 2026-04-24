from urllib.parse import urlparse, urlunparse


def canonicalize_competitor_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""

    parsed = urlparse(url)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    return urlunparse((scheme, netloc, path, "", "", ""))


def dedupe_url_entries(items):
    """
    Deduplicate URL entries while preserving order.

    Strings are treated as raw URLs. Dict items are deduplicated by their `url`
    value and the first occurrence is kept.
    """
    deduped = []
    seen = set()

    for item in items or []:
        raw_url = item.get("url") if isinstance(item, dict) else item
        canonical_url = canonicalize_competitor_url(raw_url)

        if not canonical_url or canonical_url in seen:
            continue

        seen.add(canonical_url)
        if isinstance(item, dict):
            normalized_item = dict(item)
            normalized_item["url"] = canonical_url
            deduped.append(normalized_item)
        else:
            deduped.append(canonical_url)

    return deduped
