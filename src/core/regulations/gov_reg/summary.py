import os
import logging
import requests

log = logging.getLogger("summary")

API_KEY = os.getenv("GOVINFO_API_KEY")
if not API_KEY:
    raise EnvironmentError(
        "GOVINFO_API_KEY is not set. "
        "Add it to your .env file before using the summary module."
    )

REQUEST_TIMEOUT      = 10              # seconds
MAX_GRANULES_PER_PKG = 200            # cap on granules returned per package
MAX_RESPONSE_BYTES   = 2 * 1024 * 1024  # 2 MB — summaries are small

BASE = "https://api.govinfo.gov/packages"



def _safe_get(url: str) -> requests.Response:

    resp = requests.get(url, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()

    content_length = int(resp.headers.get("Content-Length", 0))
    if content_length > MAX_RESPONSE_BYTES:
        raise ValueError(
            f"Response from {url} is too large "
            f"({content_length} bytes > {MAX_RESPONSE_BYTES} bytes)."
        )
    return resp


def _append_key(url: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}api_key={API_KEY}"



def get_package_summary(package_id: str) -> dict:
    """
    Fetch the summary JSON for *package_id* from GovInfo.
    Returns a dict. Raises on network or API errors.
    """
    if not package_id:
        raise ValueError("package_id must not be empty.")

    url = _append_key(f"{BASE}/{package_id}/summary")
    log.info("get_package_summary | fetching %s", package_id)

    resp = _safe_get(url)
    data = resp.json()

    log.info("get_package_summary | %s OK (keys=%s)", package_id, list(data.keys()))
    return data


def get_granules(granules_link: str) -> list:
    """
    Fetch granules from *granules_link*.
    Results are capped at MAX_GRANULES_PER_PKG.
    Returns an empty list on any error.
    """
    if not granules_link:
        log.warning("get_granules | empty granules_link")
        return []

    url = _append_key(granules_link)
    log.info("get_granules | fetching %s", granules_link)

    try:
        resp     = _safe_get(url)
        data     = resp.json()
        granules = data.get("granules", [])

        if len(granules) > MAX_GRANULES_PER_PKG:
            log.warning(
                "get_granules | %d granules returned — capping at %d",
                len(granules), MAX_GRANULES_PER_PKG,
            )
            granules = granules[:MAX_GRANULES_PER_PKG]

        log.info("get_granules | retrieved %d granules", len(granules))
        return granules

    except requests.Timeout:
        log.error("get_granules | request timed out after %ds", REQUEST_TIMEOUT)
        return []
    except Exception as e:
        log.error("get_granules | error: %s", e)
        return []
