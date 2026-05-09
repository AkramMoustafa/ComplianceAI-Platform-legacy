import os
import json
import logging
import requests
from typing import List, Dict

from src.core.regulations.gov_reg.package_cache import get_cached_packages
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("granule_cache")

API_KEY = os.getenv("GOVINFO_API_KEY")
if not API_KEY:
    raise EnvironmentError(
        "GOVINFO_API_KEY is not set. "
        "Add it to your .env file before running granule_cache."
    )

MAX_GRANULES_PER_PACKAGE = 200    # cap granules fetched per package
REQUEST_TIMEOUT          = 10     # seconds
MAX_RESPONSE_BYTES       = 5 * 1024 * 1024   # 5 MB per response

GRANULE_DIR = "federal_granules"
os.makedirs(GRANULE_DIR, exist_ok=True)


def _build_url(base: str) -> str:
    """Append the API key to a GovInfo URL."""
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}api_key={API_KEY}"


def fetch_granules_for_package(package_id: str, granules_link: str) -> List[Dict]:
    """
    Fetch granules for *package_id* using *granules_link*.
    Results are capped at MAX_GRANULES_PER_PACKAGE and saved to disk.
    """
    url = _build_url(granules_link)

    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()

        # Size guard
        content_length = int(resp.headers.get("Content-Length", 0))
        if content_length > MAX_RESPONSE_BYTES:
            log.warning(
                "fetch_granules | %s response too large (%d bytes) — skipping",
                package_id, content_length,
            )
            return []

        data     = resp.json()
        granules = data.get("granules", [])

        # Apply retrieval cap
        if len(granules) > MAX_GRANULES_PER_PACKAGE:
            log.warning(
                "fetch_granules | %s has %d granules — capping at %d",
                package_id, len(granules), MAX_GRANULES_PER_PACKAGE,
            )
            granules = granules[:MAX_GRANULES_PER_PACKAGE]

        path = os.path.join(GRANULE_DIR, f"{package_id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(granules, f, indent=2)

        log.info("fetch_granules | %s → %d granules saved", package_id, len(granules))
        return granules

    except requests.Timeout:
        log.error("fetch_granules | %s timed out after %ds", package_id, REQUEST_TIMEOUT)
        return []
    except Exception as e:
        log.error("fetch_granules | %s error: %s", package_id, e)
        return []


def load_local_granules(package_id: str) -> List[Dict]:
    """Load cached granules from disk for *package_id*."""
    path = os.path.join(GRANULE_DIR, f"{package_id}.json")
    if not os.path.exists(path):
        return []

    try:
        with open(path, "r", encoding="utf-8") as f:
            granules = json.load(f)
        log.info("load_local_granules | %s → %d granules", package_id, len(granules))
        return granules
    except Exception as e:
        log.error("load_local_granules | %s error: %s", package_id, e)
        return []


def refresh_granule_cache(force: bool = False):
    """
    Fetch granules for all cached packages.
    Set *force=True* to re-download already-cached packages.
    """
    packages = get_cached_packages()
    log.info("refresh_granule_cache | %d packages to process", len(packages))

    fetched = skipped = errors = 0

    for pkg in packages:
        package_id    = pkg.get("packageId")
        granules_link = pkg.get("granulesLink")

        if not package_id or not granules_link:
            log.debug("refresh_granule_cache | skipping incomplete package entry")
            continue

        existing = load_local_granules(package_id)
        if existing and not force:
            log.debug(
                "refresh_granule_cache | %s already cached (%d granules)",
                package_id, len(existing),
            )
            skipped += 1
            continue

        result = fetch_granules_for_package(package_id, granules_link)
        if result:
            fetched += 1
        else:
            errors += 1

    log.info(
        "refresh_granule_cache | done — fetched=%d skipped=%d errors=%d",
        fetched, skipped, errors,
    )

if __name__ == "__main__":
    refresh_granule_cache()
