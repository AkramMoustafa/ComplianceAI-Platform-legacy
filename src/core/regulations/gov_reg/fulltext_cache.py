import os
import json
import logging
import requests
from typing import List

log = logging.getLogger("fulltext_cache")

MAX_FULLTEXT_BYTES  = 5 * 1024 * 1024   # 5 MB cap per document
REQUEST_TIMEOUT     = 10                # seconds per HTTP request
MAX_GRANULES_TOTAL  = 500              # hard stop across all granule files

GRANULE_DIR  = "federal_granules"
FULLTEXT_DIR = "federal_fulltext"
os.makedirs(FULLTEXT_DIR, exist_ok=True)

HEADERS = {"User-Agent": "ComplianceMonitor/1.0"}


def read_file(filename: str) -> str:
    """Read a cached full-text file from FULLTEXT_DIR."""
    full_path = os.path.join(FULLTEXT_DIR, filename)
    try:
        with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        log.info("read_file | %s (%d chars)", filename, len(content))
        return content
    except Exception as e:
        log.error("read_file | %s error: %s", filename, e)
        return f"Error reading file: {e}"



def load_all_granule_ids() -> List[str]:
    """
    Read all granule JSON files and return a deduplicated list of granule IDs.
    Hard-capped at MAX_GRANULES_TOTAL to prevent runaway memory use.
    """
    granule_ids = []

    if not os.path.exists(GRANULE_DIR):
        log.warning("load_all_granule_ids | granule directory not found: %s", GRANULE_DIR)
        return granule_ids

    for filename in os.listdir(GRANULE_DIR):
        if not filename.endswith(".json"):
            continue

        path = os.path.join(GRANULE_DIR, filename)
        try:
            with open(path, "r", encoding="utf-8") as f:
                granules = json.load(f)

            for g in granules:
                gid = g.get("granuleId")
                if gid:
                    granule_ids.append(gid)

            if len(granule_ids) >= MAX_GRANULES_TOTAL:
                log.warning(
                    "load_all_granule_ids | reached MAX_GRANULES_TOTAL=%d, stopping",
                    MAX_GRANULES_TOTAL,
                )
                break

        except Exception as e:
            log.error("load_all_granule_ids | error reading %s: %s", filename, e)

    unique = sorted(set(granule_ids))
    log.info("load_all_granule_ids | %d unique granule IDs loaded", len(unique))
    return unique



def fetch_full_text(doc_number: str) -> str:
    """
    Fetch the full text for *doc_number* from the Federal Register API.
    Response is hard-capped at MAX_FULLTEXT_BYTES.
    """
    fr_url = f"https://www.federalregister.gov/api/v1/documents/{doc_number}.json"

    try:
        resp = requests.get(fr_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()

        raw_url = data.get("raw_text_url")
        if not raw_url:
            log.warning("fetch_full_text | no raw_text_url for %s", doc_number)
            return ""

        text_resp = requests.get(raw_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        text_resp.raise_for_status()

        # Size guard: check header first, then truncate content
        content_length = int(text_resp.headers.get("Content-Length", 0))
        if content_length > MAX_FULLTEXT_BYTES:
            log.warning(
                "fetch_full_text | %s too large (%d bytes) — truncating to %d",
                doc_number, content_length, MAX_FULLTEXT_BYTES,
            )

        full_text = text_resp.text[:MAX_FULLTEXT_BYTES]
        log.info(
            "fetch_full_text | %s fetched — %d chars", doc_number, len(full_text)
        )
        return full_text

    except requests.Timeout:
        log.error("fetch_full_text | %s timed out after %ds", doc_number, REQUEST_TIMEOUT)
        return ""
    except Exception as e:
        log.error("fetch_full_text | %s error: %s", doc_number, e)
        return ""



def save_full_text(doc_number: str, text: str):
    """Write full text to disk under FULLTEXT_DIR."""
    path = os.path.join(FULLTEXT_DIR, f"{doc_number}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    log.info("save_full_text | saved %s (%d chars)", doc_number, len(text))



def refresh_full_text_cache(force: bool = False):
    """
    Fetch and cache full text for all known granule IDs.
    Set *force=True* to re-download already-cached files.
    """
    log.info("refresh_full_text_cache | loading granule IDs...")
    granule_ids = load_all_granule_ids()
    log.info("refresh_full_text_cache | %d granule IDs to process", len(granule_ids))

    fetched = skipped = errors = 0

    for doc_number in granule_ids:
        out_path = os.path.join(FULLTEXT_DIR, f"{doc_number}.txt")

        if os.path.exists(out_path) and not force:
            log.debug("refresh_full_text_cache | %s already cached — skipping", doc_number)
            skipped += 1
            continue

        text = fetch_full_text(doc_number)

        if text:
            save_full_text(doc_number, text)
            fetched += 1
        else:
            log.warning("refresh_full_text_cache | skipped %s (no text)", doc_number)
            errors += 1

    log.info(
        "refresh_full_text_cache | done — fetched=%d skipped=%d errors=%d",
        fetched, skipped, errors,
    )

if __name__ == "__main__":
    print("\n=== BUILDING FULL TEXT CACHE ===\n")
    refresh_full_text_cache()
    print("\n=== DONE ===\n")
