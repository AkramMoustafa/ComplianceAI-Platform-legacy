import json
import os
import logging
import datetime
from typing import List, Dict

from src.core.regulations.gov_reg.summary import get_package_summary

log = logging.getLogger("package_cache")

MAX_CACHE_ENTRIES  = 30          # never store more than this many packages
CACHE_EXPIRY_HOURS = 24          # rebuild daily
LOOKBACK_DAYS      = 7           # how far back to pull FR packages

CACHE_FILE = "data/federal_packages.json"

PACKAGE_CACHE: List[Dict] = []
LAST_REFRESH: datetime.datetime = None


def save_cache_to_file():
    """Persist the in-memory cache to disk as JSON."""
    os.makedirs("data", exist_ok=True)

    # Enforce the entry cap before writing
    truncated = PACKAGE_CACHE[:MAX_CACHE_ENTRIES]
    if len(PACKAGE_CACHE) > MAX_CACHE_ENTRIES:
        log.warning(
            "save_cache_to_file | cache truncated from %d → %d entries",
            len(PACKAGE_CACHE), MAX_CACHE_ENTRIES,
        )

    payload = {
        "last_refresh": LAST_REFRESH.isoformat() if LAST_REFRESH else None,
        "packages":     truncated,
    }

    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    log.info("save_cache_to_file | saved %d packages to %s", len(truncated), CACHE_FILE)


def load_cache_from_file() -> bool:
    """Load the on-disk cache into memory. Returns True on success."""
    global PACKAGE_CACHE, LAST_REFRESH

    if not os.path.exists(CACHE_FILE):
        log.info("load_cache_from_file | cache file not found: %s", CACHE_FILE)
        return False

    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        entries = data.get("packages", [])

        # Guard: never load more entries than the cap
        if len(entries) > MAX_CACHE_ENTRIES:
            log.warning(
                "load_cache_from_file | disk had %d entries, trimming to %d",
                len(entries), MAX_CACHE_ENTRIES,
            )
            entries = entries[:MAX_CACHE_ENTRIES]

        PACKAGE_CACHE = entries
        last          = data.get("last_refresh")
        LAST_REFRESH  = datetime.datetime.fromisoformat(last) if last else None

        log.info("load_cache_from_file | loaded %d packages", len(PACKAGE_CACHE))
        return True

    except Exception as e:
        log.error("load_cache_from_file | failed: %s", e)
        return False


def build_last_n_days_packages(days: int = LOOKBACK_DAYS) -> List[Dict]:
    """
    Fetch package summaries for the last *days* Federal Register issues.
    Stops early if MAX_CACHE_ENTRIES is reached.
    """
    days     = min(days, MAX_CACHE_ENTRIES)   # never exceed cap
    today    = datetime.date.today()
    packages = []

    for i in range(days):
        day        = today - datetime.timedelta(days=i)
        package_id = f"FR-{day.year}-{day.month:02d}-{day.day:02d}"

        try:
            summary = get_package_summary(package_id)
            if summary:
                packages.append(summary)
                log.info("build | added package %s", package_id)
        except Exception as e:
            log.debug("build | skipped %s (%s)", package_id, e)
            continue

        if len(packages) >= MAX_CACHE_ENTRIES:
            log.warning("build | reached MAX_CACHE_ENTRIES=%d, stopping early", MAX_CACHE_ENTRIES)
            break

    log.info("build | total packages built: %d", len(packages))
    return packages


def refresh_package_cache():
    """Rebuild the package cache from the Federal Register API."""
    global PACKAGE_CACHE, LAST_REFRESH

    log.info("refresh_package_cache | rebuilding (lookback=%d days)...", LOOKBACK_DAYS)

    PACKAGE_CACHE = build_last_n_days_packages()
    LAST_REFRESH  = datetime.datetime.now()

    save_cache_to_file()

    log.info(
        "refresh_package_cache | done — %d packages at %s",
        len(PACKAGE_CACHE), LAST_REFRESH,
    )


def get_cached_packages() -> List[Dict]:
    """
    Return cached packages, loading from disk or rebuilding as needed.
    Always respects MAX_CACHE_ENTRIES.
    """
    global LAST_REFRESH

    if not PACKAGE_CACHE:
        loaded = load_cache_from_file()
        if loaded and LAST_REFRESH:
            age = datetime.datetime.now() - LAST_REFRESH
            if age < datetime.timedelta(hours=CACHE_EXPIRY_HOURS):
                log.info(
                    "get_cached_packages | serving from disk (age=%s)", age
                )
                return PACKAGE_CACHE
            log.info("get_cached_packages | disk cache stale (age=%s) — refreshing", age)

    refresh_package_cache()
    return PACKAGE_CACHE

if __name__ == "__main__":
    refresh_package_cache()
