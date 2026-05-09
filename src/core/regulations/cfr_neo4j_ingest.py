import os
import json
import logging
from typing import Dict, Any, List, Optional

from neo4j import GraphDatabase, basic_auth
from dotenv import load_dotenv
from src.core.regulations.cfr_loader import CFRLoader

load_dotenv()

log = logging.getLogger("cfr_neo4j_ingest")

MAX_BATCH_SIZE = 500   

def get_neo4j_driver():
    """Build and return a Neo4j driver from environment variables."""
    uri  = os.getenv("NEO4J_URI")
    user = os.getenv("NEO4J_USER")
    pwd  = os.getenv("NEO4J_PASSWORD")

    if not uri or not user or not pwd:
        raise RuntimeError(
            "NEO4J_URI, NEO4J_USER, and NEO4J_PASSWORD must all be set "
            "in your environment or .env file."
        )

    return GraphDatabase.driver(uri, auth=basic_auth(user, pwd))



def ingest_cfr_title(title_number: int, batch_size: int = 100) -> Dict[str, Any]:
    """
    Ingest a CFR title into Neo4j.

    Graph structure:
        (:Title)-[:HAS_CHAPTER]->(:Chapter)
        (:Chapter)-[:HAS_PART]->(:Part)
        (:Part)-[:HAS_SECTION]->(:Section)
        (:Section)-[:CONTAINS]->(:Regulation)

    Args:
        title_number: CFR title number (1–50).
        batch_size:   Sections per write transaction (capped at MAX_BATCH_SIZE).

    Returns:
        Dict with ingestion stats or error details.
    """
    if not (1 <= title_number <= 50):
        return {"ok": False, "error": f"title_number must be 1–50, got {title_number}"}

    batch_size = min(batch_size, MAX_BATCH_SIZE)

    loader     = CFRLoader()
    title_data = loader.load_title(title_number)

    if not title_data:
        return {"ok": False, "error": f"Title {title_number} not found in CFR data."}

    driver = get_neo4j_driver()
    stats  = {
        "title":         title_number,
        "chapters":      0,
        "parts":         0,
        "sections":      0,
        "skipped_parts": 0,
        "batch_errors":  0,
    }

    try:
        with driver.session() as session:
            session.execute_write(_create_title_node, title_data)
            log.info("ingest_cfr_title | Title %d node created", title_number)

            for chapter in title_data.get("chapters", []):
                chapter_id = chapter.get("chapter_id")
                if not chapter_id:
                    chapter_id = f"CHAPTER_{title_number}_UNKNOWN_{stats['chapters']}"
                    chapter["chapter_id"] = chapter_id

                session.execute_write(_create_chapter_node, title_number, chapter)
                stats["chapters"] += 1

                for part in chapter.get("parts", []):
                    if not part.get("part_number"):
                        stats["skipped_parts"] += 1
                        log.debug(
                            "ingest_cfr_title | skipping part with no part_number in chapter %s",
                            chapter_id,
                        )
                        continue

                    session.execute_write(_create_part_node, title_number, chapter_id, part)
                    stats["parts"] += 1

                    sections = part.get("sections", [])
                    for i in range(0, len(sections), batch_size):
                        batch = sections[i : i + batch_size]
                        try:
                            session.execute_write(
                                _create_sections_batch,
                                title_number,
                                part["part_number"],
                                batch,
                            )
                            stats["sections"] += len(batch)
                        except Exception as e:
                            batch_num = i // batch_size + 1
                            log.error(
                                "ingest_cfr_title | batch %d error (title=%d part=%s): %s",
                                batch_num, title_number, part["part_number"], e,
                            )
                            stats["batch_errors"] += 1
                            continue

        log.info("ingest_cfr_title | completed — %s", stats)
        return {"ok": True, "stats": stats}

    except Exception as e:
        log.exception("ingest_cfr_title | fatal error for Title %d: %s", title_number, e)
        return {"ok": False, "error": str(e)}

    finally:
        driver.close()


def _create_title_node(tx, title_data: Dict):
    cypher = """
    MERGE (t:Title {title_number: $title_number})
    SET t.title_name     = $title_name,
        t.amendment_date = $amendment_date,
        t.created_at     = timestamp()
    RETURN t.title_number
    """
    return tx.run(
        cypher,
        title_number=title_data.get("title_number"),
        title_name=title_data.get("title_name", ""),
        amendment_date=title_data.get("amendment_date", ""),
    ).single()


def _create_chapter_node(tx, title_number: int, chapter: Dict):
    chapter_id = chapter.get("chapter_id")
    if not chapter_id:
        raise ValueError("chapter_id cannot be null")

    chapter_heading = chapter.get("chapter_heading") or "Unknown Chapter"

    cypher = """
    MATCH (t:Title {title_number: $title_number})
    MERGE (c:Chapter {title_number: $title_number, chapter_id: $chapter_id})
    SET c.chapter_heading = $chapter_heading,
        c.created_at      = timestamp()
    MERGE (t)-[:HAS_CHAPTER]->(c)
    RETURN c.chapter_id
    """
    return tx.run(
        cypher,
        title_number=str(title_number),
        chapter_id=chapter_id,
        chapter_heading=chapter_heading,
    ).single()


def _create_part_node(tx, title_number: int, chapter_id: str, part: Dict):
    if not chapter_id:
        raise ValueError("chapter_id cannot be null")

    part_number = part.get("part_number")
    if not part_number:
        raise ValueError("part_number cannot be null")

    part_heading = part.get("part_heading") or "Unknown Part"

    cypher = """
    MATCH (c:Chapter {title_number: $title_number, chapter_id: $chapter_id})
    MERGE (p:Part {title_number: $title_number, part_number: $part_number})
    SET p.part_heading = $part_heading,
        p.chapter_id  = $chapter_id,
        p.created_at  = timestamp()
    MERGE (c)-[:HAS_PART]->(p)
    RETURN p.part_number
    """
    return tx.run(
        cypher,
        title_number=str(title_number),
        chapter_id=chapter_id,
        part_number=part_number,
        part_heading=part_heading,
    ).single()


def _create_sections_batch(
    tx, title_number: int, part_number: str, sections: List[Dict]
):
    cypher = """
    MATCH (p:Part {title_number: $title_number, part_number: $part_number})
    UNWIND $sections AS section
    MERGE (s:Section {id: section.id})
    SET s.title_number   = $title_number,
        s.part_number    = $part_number,
        s.section_number = section.section_number,
        s.heading        = section.heading,
        s.heading_full   = section.heading_full,
        s.created_at     = timestamp()
    MERGE (p)-[:HAS_SECTION]->(s)

    MERGE (r:Regulation {regulation_id: section.id})
    SET r.title_number   = $title_number,
        r.part_number    = $part_number,
        r.section_number = section.section_number,
        r.heading        = section.heading,
        r.regulation_text = section.regulation_text_combined,
        r.citations      = section.citations,
        r.created_at     = timestamp()
    MERGE (s)-[:CONTAINS]->(r)

    RETURN count(s) AS section_count
    """

    section_data = []
    for s in sections:
        if not s.get("id"):
            log.debug("_create_sections_batch | skipping section with no id")
            continue

        section_data.append({
            "id":                       s.get("id"),
            "section_number":           s.get("section_number", ""),
            "heading":                  s.get("heading", ""),
            "heading_full":             s.get("heading_full", ""),
            "regulation_text_combined": "\n".join(s.get("regulation_text", [])),
            "citations":                s.get("citations", []),
        })

    if not section_data:
        log.debug("_create_sections_batch | no valid sections in batch")
        return None

    return tx.run(
        cypher,
        title_number=str(title_number),
        part_number=part_number,
        sections=section_data,
    ).single()


def ingest_specific_regulations(regulation_ids: List[str]) -> Dict[str, Any]:
    """
    Ingest specific regulations by their composite ID.

    Args:
        regulation_ids: List of IDs in "title-part-section" format.

    Returns:
        Dict with success/failure lists.
    """
    if not regulation_ids:
        return {"ok": False, "error": "regulation_ids must not be empty."}

    loader  = CFRLoader()
    driver  = get_neo4j_driver()
    results = {"success": [], "failed": []}

    try:
        with driver.session() as session:
            for reg_id in regulation_ids:
                parts = reg_id.split("-")
                if len(parts) < 3:
                    log.warning("ingest_specific | invalid ID format: %r", reg_id)
                    results["failed"].append({"id": reg_id, "error": "Invalid ID format"})
                    continue

                try:
                    title_num   = int(parts[0])
                    part_num    = parts[1]
                    section_num = parts[2]
                except (ValueError, IndexError):
                    results["failed"].append({"id": reg_id, "error": "Could not parse ID"})
                    continue

                section = loader.get_section(title_num, part_num, section_num)
                if not section:
                    log.warning("ingest_specific | not found: %r", reg_id)
                    results["failed"].append({"id": reg_id, "error": "Not found"})
                    continue

                try:
                    session.execute_write(_create_regulation_node, section)
                    results["success"].append(reg_id)
                    log.info("ingest_specific | ingested %s", reg_id)
                except Exception as e:
                    log.error("ingest_specific | failed to ingest %s: %s", reg_id, e)
                    results["failed"].append({"id": reg_id, "error": str(e)})

        return {"ok": True, "results": results}

    except Exception as e:
        log.exception("ingest_specific | fatal error: %s", e)
        return {"ok": False, "error": str(e)}

    finally:
        driver.close()


def _create_regulation_node(tx, section: Dict):
    cypher = """
    MERGE (r:Regulation {regulation_id: $regulation_id})
    SET r.title_number    = $title_number,
        r.part_number     = $part_number,
        r.section_number  = $section_number,
        r.heading         = $heading,
        r.heading_full    = $heading_full,
        r.regulation_text = $regulation_text,
        r.citations       = $citations,
        r.created_at      = timestamp()
    RETURN r.regulation_id
    """
    return tx.run(
        cypher,
        regulation_id=section.get("id"),
        title_number=section.get("title_number"),
        part_number=section.get("part_number"),
        section_number=section.get("section_number"),
        heading=section.get("heading", ""),
        heading_full=section.get("heading_full", ""),
        regulation_text="\n".join(section.get("regulation_text", [])),
        citations=section.get("citations", []),
    ).single()


def ensure_cfr_indexes():
    """Create Neo4j indexes for all CFR node types."""
    driver  = get_neo4j_driver()
    indexes = [
        "CREATE INDEX IF NOT EXISTS FOR (t:Title)      ON (t.title_number);",
        "CREATE INDEX IF NOT EXISTS FOR (c:Chapter)    ON (c.chapter_id);",
        "CREATE INDEX IF NOT EXISTS FOR (p:Part)       ON (p.part_number);",
        "CREATE INDEX IF NOT EXISTS FOR (s:Section)    ON (s.id);",
        "CREATE INDEX IF NOT EXISTS FOR (r:Regulation) ON (r.regulation_id);",
        "CREATE INDEX IF NOT EXISTS FOR (r:Regulation) ON (r.section_number);",
    ]

    try:
        with driver.session() as session:
            for idx in indexes:
                session.run(idx)
        log.info("ensure_cfr_indexes | all indexes created")
    except Exception as e:
        log.error("ensure_cfr_indexes | error: %s", e)
    finally:
        driver.close()


if __name__ == "__main__":
    ensure_cfr_indexes()

    print("Ingesting Title 45 (HIPAA)...")
    result = ingest_cfr_title(45)
    print(json.dumps(result, indent=2))