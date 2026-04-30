from typing import List
from urllib.parse import urlsplit, urlunsplit


def normalize_device_url(url: str) -> str:
    """
    Normalize device URLs conservatively so obviously duplicated entries
    collapse together without changing the meaning of distinct URLs.
    """
    if not isinstance(url, str):
        return url

    candidate = url.strip()
    if not candidate:
        return candidate

    parts = urlsplit(candidate)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") or "/"

    return urlunsplit((scheme, netloc, path, parts.query, ""))


def dedupe_device_urls(urls: List[str | dict]) -> List[str | dict]:
    """
    Remove duplicate URL entries while preserving the first occurrence and
    the original item structure.
    """
    unique = []
    seen = set()

    for item in urls or []:
        raw_url = item.get("url") if isinstance(item, dict) else item
        normalized_url = normalize_device_url(raw_url)
        if not normalized_url or normalized_url in seen:
            continue

        if isinstance(item, dict):
            item = dict(item)
            item["url"] = normalized_url
        else:
            item = normalized_url

        seen.add(normalized_url)
        unique.append(item)

    return unique
