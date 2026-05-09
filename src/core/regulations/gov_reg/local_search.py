import os
import re
import json
import logging
from typing import List, Dict

log = logging.getLogger("local_search")

MAX_QUERY_LENGTH  = 200    # characters
MAX_RESULTS       = 100    # max granules returned in any single search

PROJECT_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "../../../..")
)
PACKAGE_FILE = os.path.join(PROJECT_ROOT, "data", "federal_packages.json")
GRANULE_DIR  = os.path.join(PROJECT_ROOT, "federal_granules")


def _sanitize_topic(topic: str) -> str:
    """
    Lowercase, strip, remove characters that have no place in a topic search,
    and enforce the length cap.
    Raises ValueError on bad input.
    """
    topic = topic.strip().lower()
    # Allow letters, digits, spaces, hyphens, and common punctuation only
    topic = re.sub(r"[^\w\s\-\.]", "", topic)
    topic = re.sub(r"\s+", " ", topic).strip()

    if not topic:
        raise ValueError("Topic is empty after sanitization.")
    if len(topic) > MAX_QUERY_LENGTH:
        raise ValueError(
            f"Topic too long ({len(topic)} chars). Maximum is {MAX_QUERY_LENGTH}."
        )
    return topic

def get_package_ids() -> List[str]:
    """Return the list of cached Federal Register package IDs."""
    if not os.path.exists(PACKAGE_FILE):
        log.warning("get_package_ids | PACKAGE_FILE not found: %s", PACKAGE_FILE)
        return []

    try:
        with open(PACKAGE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        packages = data.get("packages", [])
        ids      = [p["packageId"] for p in packages if "packageId" in p]

        log.info("get_package_ids | %d package IDs loaded", len(ids))
        return ids

    except Exception as e:
        log.error("get_package_ids | failed: %s", e)
        return []

def load_all_granules() -> List[Dict]:
    """Load every granule JSON file into memory."""
    granules = []

    if not os.path.exists(GRANULE_DIR):
        log.warning("load_all_granules | GRANULE_DIR not found: %s", GRANULE_DIR)
        return granules

    for filename in os.listdir(GRANULE_DIR):
        if not filename.endswith(".json"):
            continue

        path = os.path.join(GRANULE_DIR, filename)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            granules.extend(data)
        except Exception as e:
            log.error("load_all_granules | error reading %s: %s", filename, e)

    log.info("load_all_granules | %d granules loaded", len(granules))
    return granules


def load_granules_for_package(package_id: str) -> List[Dict]:
    """Load granules for a single package from disk."""
    path = os.path.join(GRANULE_DIR, f"{package_id}.json")

    if not os.path.exists(path):
        return []

    try:
        with open(path, "r", encoding="utf-8") as f:
            granules = json.load(f)
        log.debug("load_granules_for_package | %s → %d granules", package_id, len(granules))
        return granules
    except Exception as e:
        log.error("load_granules_for_package | %s error: %s", package_id, e)
        return []

def search_granules_in_package(package_id: str, topic: str) -> List[Dict]:
    """
    Search granules within a single package for *topic*.
    Results are capped at MAX_RESULTS.
    """
    try:
        topic = _sanitize_topic(topic)
    except ValueError as e:
        log.warning("search_granules_in_package | rejected: %s", e)
        return []

    granules = load_granules_for_package(package_id)
    results  = []

    for g in granules:
        if len(results) >= MAX_RESULTS:
            log.info(
                "search_granules_in_package | cap reached (%d) for pkg=%s",
                MAX_RESULTS, package_id,
            )
            break

        title   = g.get("title",   "").lower()
        summary = g.get("summary", "").lower()
        details = g.get("details", "").lower()

        if topic in title or topic in summary or topic in details:
            results.append(g)

    log.info(
        "search_granules_in_package | pkg=%s topic=%r matches=%d",
        package_id, topic, len(results),
    )
    return results


def search_local_granules(topic: str) -> List[Dict]:
    """
    Search all cached granules for *topic*.
    Results are capped at MAX_RESULTS across all packages.
    """
    try:
        topic = _sanitize_topic(topic)
    except ValueError as e:
        log.warning("search_local_granules | rejected: %s", e)
        return []

    results     = []
    package_ids = get_package_ids()

    for package_id in package_ids:
        if len(results) >= MAX_RESULTS:
            log.info(
                "search_local_granules | global cap reached (%d)", MAX_RESULTS
            )
            break

        granules = load_granules_for_package(package_id)
        for g in granules:
            if len(results) >= MAX_RESULTS:
                break

            if (
                topic in g.get("title",   "").lower()
                or topic in g.get("summary", "").lower()
                or topic in g.get("details", "").lower()
            ):
                results.append(g)

    log.info(
        "search_local_granules | topic=%r packages=%d matches=%d",
        topic, len(package_ids), len(results),
    )
    return results
