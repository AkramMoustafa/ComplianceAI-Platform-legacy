import re
import logging
import requests

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("process_input")

MAX_QUERY_LENGTH   = 200          # characters; reject anything longer
MAX_RESULTS        = 20           # max documents returned from FR search
MAX_RESPONSE_BYTES = 5 * 1024 * 1024   # 5 MB cap on any single HTTP response
REQUEST_TIMEOUT    = 10           # seconds before a request is aborted

INPUT_PACKAGE    = "package"
INPUT_GRANULE    = "granule"
INPUT_CFR        = "cfr"
INPUT_TOPIC      = "topic"
INPUT_FR_DOC     = "federal_register_doc"
INPUT_GOVINFO_URL = "govinfo_url"
INPUT_DOC_URL    = "document_url"
INPUT_UNKNOWN    = "unknown"

BASE_SEARCH_URL = "https://www.federalregister.gov/api/v1/documents"
BASE_FR_URL     = "https://www.federalregister.gov/api/v1/documents"
HEADERS         = {"User-Agent": "ComplianceMonitor/1.0"}



def sanitize_query(text: str) -> str:
    """
    Strip leading/trailing whitespace, collapse internal whitespace,
    and remove characters that have no place in a regulatory search query.
    Raises ValueError if the result is empty or exceeds MAX_QUERY_LENGTH.
    """
    text = text.strip()
    # Remove characters outside printable ASCII (keep letters, digits, common punctuation)
    text = re.sub(r"[^\w\s\.\,\-\/\(\)\§\:]", "", text)
    # Collapse runs of whitespace
    text = re.sub(r"\s+", " ", text)

    if not text:
        raise ValueError("Query is empty after sanitization.")
    if len(text) > MAX_QUERY_LENGTH:
        raise ValueError(
            f"Query too long ({len(text)} chars). Maximum is {MAX_QUERY_LENGTH}."
        )
    return text


def detect_input_type(text: str) -> str:
    text = sanitize_query(text)          # sanitize before pattern matching

    if text.startswith("https://www.govinfo.gov/app/details/"):
        return INPUT_GOVINFO_URL
    if text.startswith("https://"):
        return INPUT_DOC_URL
    if re.search(r"\b(\d+)\s*CFR\s*([\d\.]+)\b", text, re.IGNORECASE):
        return INPUT_CFR
    if re.match(r"^\d{4}-\d{5}$", text):
        return INPUT_FR_DOC
    if re.search(r"-Pg[A-Za-z0-9-]+$", text):
        return INPUT_GRANULE
    if re.match(r"^[A-Z]{2,}-\d{4}-", text):
        return INPUT_PACKAGE
    if re.search(r"[A-Za-z]", text):
        return INPUT_TOPIC

    return INPUT_UNKNOWN



def _safe_get(url: str, params: dict = None) -> requests.Response:
    """
    Wrapper around requests.get that enforces timeout and response-size cap.
    Raises requests.HTTPError on bad status codes.
    """
    resp = requests.get(url, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()

    content_length = int(resp.headers.get("Content-Length", 0))
    if content_length > MAX_RESPONSE_BYTES:
        raise ValueError(
            f"Response from {url} exceeds size limit "
            f"({content_length} bytes > {MAX_RESPONSE_BYTES} bytes)."
        )
    return resp



def search_federal_register(query: str, limit: int = MAX_RESULTS):
    """
    Search the Federal Register for documents matching *query*.
    *limit* is capped at MAX_RESULTS regardless of what the caller passes.
    """
    query = sanitize_query(query)
    limit = min(limit, MAX_RESULTS)        # never exceed the hard cap

    params = {
        "per_page": limit,
        "conditions[term]": query,
    }

    log.info("FR search | query=%r limit=%d", query, limit)

    try:
        resp = _safe_get(BASE_SEARCH_URL, params=params)
    except Exception as e:
        log.error("Federal Register search failed: %s", e)
        return []

    data    = resp.json()
    results = []

    for doc in data.get("results", []):
        results.append({
            "title":            doc.get("title"),
            "document_number":  doc.get("document_number"),
            "type":             doc.get("type"),
            "publication_date": doc.get("publication_date"),
        })

    log.info("FR search | returned %d documents", len(results))
    return results



def get_full_text(doc_number: str):
    """
    Fetch the full text of a Federal Register document.
    Returns (full_text: str, package_id: str | None).
    Full text is hard-capped at MAX_RESPONSE_BYTES.
    """
    # doc_number must look like a real FR doc number
    if not re.match(r"^\d{4}-\d{5}$", doc_number):
        log.warning("get_full_text | invalid doc_number=%r — skipping", doc_number)
        return "", None

    url = f"{BASE_FR_URL}/{doc_number}.json"

    try:
        resp      = _safe_get(url)
        data      = resp.json()
        mods_url  = data.get("mods_url", "")
        package_id = extract_package_id(mods_url)

        raw_text_url = data.get("raw_text_url")
        if raw_text_url:
            text_resp = _safe_get(raw_text_url)
            # Extra guard: truncate at byte limit even when Content-Length is absent
            full_text = text_resp.text[:MAX_RESPONSE_BYTES]
            log.info(
                "get_full_text | doc=%s pkg=%s text_len=%d chars",
                doc_number, package_id, len(full_text),
            )
        else:
            full_text = (
                data.get("full_text_xml_url", "")
                or data.get("document", {}).get("full_text", "")
            )

        return full_text, package_id

    except Exception as e:
        log.error("get_full_text | doc=%s error=%s", doc_number, e)
        return "", None


def extract_package_id(mods_url: str) -> str:
    """Extract the GovInfo package ID from a mods URL."""
    try:
        parts = mods_url.strip("/").split("/")
        if len(parts) >= 3:
            return parts[-3]
    except Exception as e:
        log.debug("extract_package_id | %s", e)
    return None


def extract_citations(full_text: str):
    """
    Extract CFR and USC citations from *full_text*.
    Returns (cfr_citations, usc_citations).
    """
    cfr_pattern = r"\b\d+\s*CFR\s*[\d\.]+\b"
    usc_pattern = r"\b\d+\s*U\.S\.C\.\s*§?\s*[\d\w\(\)\-]+\b"

    cfr_citations = re.findall(cfr_pattern, full_text)
    usc_citations = re.findall(usc_pattern, full_text)

    log.info(
        "extract_citations | cfr=%d usc=%d", len(cfr_citations), len(usc_citations)
    )
    return cfr_citations, usc_citations


def clean_citations(citations):
    """Clean, deduplicate, and sort a list of CFR/USC citation strings."""
    cleaned = [c.replace("\n", " ").strip() for c in citations]
    unique  = sorted(set(cleaned))
    log.info("clean_citations | %d raw → %d unique", len(citations), len(unique))
    return unique
