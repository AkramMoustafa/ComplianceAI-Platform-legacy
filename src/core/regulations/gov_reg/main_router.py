import logging
import requests

from src.core.regulations.gov_reg.process_input import (
    detect_input_type, sanitize_query,
    INPUT_PACKAGE, INPUT_GRANULE, INPUT_CFR, INPUT_TOPIC,
    search_federal_register, get_full_text, extract_citations, clean_citations,
    MAX_RESULTS,
)
from src.core.regulations.gov_reg.summary import get_package_summary, get_granules

# ── Logging ───────────────────────────────────────────────────────────────────
log = logging.getLogger("main_router")

# ── Security / retrieval limits ───────────────────────────────────────────────
MAX_DOCS_PER_ROUTE   = MAX_RESULTS   # inherit the global cap
MAX_PACKAGES_RETURNED = 20           # cap on search_packages_by_topic results


# ── Router ────────────────────────────────────────────────────────────────────

def route(user_input: str):
    # ── Sanitize before anything else ────────────────────────────────────────
    try:
        user_input = sanitize_query(user_input)
    except ValueError as e:
        log.warning("route | rejected input: %s", e)
        return {"error": str(e)}

    input_type = detect_input_type(user_input)
    log.info("route | input_type=%s value=%r", input_type, user_input)

    # ── Package lookup ────────────────────────────────────────────────────────
    if input_type == INPUT_PACKAGE:
        try:
            package_summary = get_package_summary(user_input)
        except Exception as e:
            log.error("route | package summary failed: %s", e)
            return {"error": "Could not retrieve package summary."}

        granules_link = package_summary.get("granulesLink")
        if granules_link:
            try:
                package_summary["granules"] = get_granules(granules_link)
                log.info(
                    "route | package=%s granules=%d",
                    user_input, len(package_summary["granules"]),
                )
            except Exception as e:
                log.warning("route | granule fetch failed for %s: %s", user_input, e)
                package_summary["granules"] = []

        return {
            "input_type": "package",
            "package_id": user_input,
            "summary":    package_summary,
        }

    # ── CFR citation lookup ───────────────────────────────────────────────────
    if input_type == INPUT_CFR:
        fr_results  = search_federal_register(user_input)
        all_citations = []

        for doc in fr_results[:MAX_DOCS_PER_ROUTE]:
            doc_number = doc.get("document_number")
            if not doc_number:
                continue

            try:
                full_text, package_id = get_full_text(doc_number)
                package_summary       = get_package_summary(package_id)
                granules_link         = package_summary.get("granulesLink")
                get_granules(granules_link)     # side-effect: populates local cache
                cfr_list, _           = extract_citations(full_text)

                if cfr_list:
                    all_citations.extend(cfr_list)

            except Exception as e:
                log.warning("route | CFR doc=%s error=%s", doc_number, e)
                continue

        unique_citations = clean_citations(all_citations)
        log.info("route | CFR query=%r citations=%d", user_input, len(unique_citations))

        return {
            "input_type": "cfr",
            "query":      user_input,
            "citations":  unique_citations,
        }

    # ── Granule (not yet implemented) ─────────────────────────────────────────
    if input_type == INPUT_GRANULE:
        return {"error": "Granule handler not implemented yet."}

    # ── Topic search ──────────────────────────────────────────────────────────
    if input_type == INPUT_TOPIC:
        fr_results    = search_federal_register(user_input)
        all_citations = []
        package_summary = {}

        for doc in fr_results[:MAX_DOCS_PER_ROUTE]:
            doc_number = doc.get("document_number")
            if not doc_number:
                continue

            try:
                full_text, package_id = get_full_text(doc_number)
                package_summary       = get_package_summary(package_id)
                granules_link         = package_summary.get("granulesLink")
                get_granules(granules_link)
                cfr_list, _           = extract_citations(full_text)

                if cfr_list:
                    all_citations.extend(cfr_list)

            except Exception as e:
                log.warning("route | topic doc=%s error=%s", doc_number, e)
                continue

        unique_citations = clean_citations(all_citations)
        log.info(
            "route | topic=%r docs=%d citations=%d",
            user_input, len(fr_results), len(unique_citations),
        )

        return {
            "input_type": "topic",
            "topic":      user_input,
            "citations":  unique_citations,
            "summary":    package_summary,
        }

    log.warning("route | unknown input_type=%s", input_type)
    return {"error": "Unknown input type.", "detected": input_type}


# ── Topic → packages ──────────────────────────────────────────────────────────

def search_packages_by_topic(topic: str):
    """
    Return a list of unique GovInfo package IDs with summaries for *topic*.
    Capped at MAX_PACKAGES_RETURNED.
    """
    try:
        topic = sanitize_query(topic)
    except ValueError as e:
        log.warning("search_packages_by_topic | rejected: %s", e)
        return []

    fr_docs  = search_federal_register(topic)
    packages = []
    seen     = set()

    for doc in fr_docs:
        if len(packages) >= MAX_PACKAGES_RETURNED:
            log.info(
                "search_packages_by_topic | cap reached (%d)", MAX_PACKAGES_RETURNED
            )
            break

        doc_number = doc.get("document_number")
        if not doc_number:
            continue

        try:
            full_text, package_id = get_full_text(doc_number)
        except Exception as e:
            log.warning("search_packages_by_topic | full_text error: %s", e)
            continue

        if not package_id or package_id in seen:
            continue

        seen.add(package_id)

        try:
            summary = get_package_summary(package_id)
        except Exception as e:
            log.warning("search_packages_by_topic | summary error for %s: %s", package_id, e)
            summary = {}

        packages.append({
            "package_id":       package_id,
            "title":            summary.get("title", doc.get("title")),
            "publication_date": summary.get("publicationDate", doc.get("publication_date")),
            "summary":          summary,
            "document_number":  doc_number,
        })

    log.info(
        "search_packages_by_topic | topic=%r packages=%d", topic, len(packages)
    )
    return packages


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    user_input = input("Enter something: ")
    result     = route(user_input)
    print(result)
