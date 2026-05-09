import json
import logging
from pathlib import Path
from functools import lru_cache
from typing import List, Dict, Any, Optional

log = logging.getLogger("cfr_loader")

CFR_DATA_DIR = Path(__file__).parent.parent.parent.parent / "cfr_data" / "ecfr_titles_json"


@lru_cache(maxsize=50)
def _load_title_cached(data_dir: Path, title_number: int) -> Optional[Dict[str, Any]]:
    """
    Load and cache a CFR title JSON file.
    Cached at the module level so all CFRLoader instances share the same cache.
    """
    file_path = data_dir / f"title-{title_number}.json"

    if not file_path.exists():
        log.warning("_load_title_cached | Title %d not found at %s", title_number, file_path)
        return None

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        log.info("_load_title_cached | Title %d loaded from disk", title_number)
        return data
    except Exception as e:
        log.error("_load_title_cached | Error loading Title %d: %s", title_number, e)
        return None


class CFRLoader:
    """Load and search CFR regulations from local JSON files."""

    def __init__(self, data_dir: Optional[Path] = None):
        self.data_dir = data_dir or CFR_DATA_DIR

        if not self.data_dir.exists():
            raise FileNotFoundError(
                f"CFR data directory not found: {self.data_dir}"
            )

    def _validate_title(self, title_number: int):
        """Raise ValueError if title_number is out of the valid CFR range."""
        if not (1 <= title_number <= 50):
            raise ValueError(
                f"title_number must be between 1 and 50, got {title_number}."
            )

    def load_title(self, title_number: int) -> Optional[Dict[str, Any]]:
        """
        Load a specific CFR title from JSON.
        Results are cached at the module level across all instances.

        Args:
            title_number: Title number (1–50)

        Returns:
            Dict with title data, or None if not found.
        """
        self._validate_title(title_number)
        return _load_title_cached(self.data_dir, title_number)

    def list_all_titles(self) -> List[Dict[str, Any]]:
        """
        List metadata for all available CFR titles.

        Returns:
            List of dicts with title metadata.
        """
        titles = []
        for i in range(1, 51):
            title_data = self.load_title(i)
            if title_data:
                titles.append({
                    "title_number":  title_data.get("title_number"),
                    "title_name":    title_data.get("title_name"),
                    "amendment_date": title_data.get("amendment_date"),
                    "chapter_count": len(title_data.get("chapters", [])),
                })
        log.info("list_all_titles | %d titles available", len(titles))
        return titles

    def get_parts(self, title_number: int) -> List[Dict[str, Any]]:
        """
        Get all parts in a title.

        Args:
            title_number: Title number (1–50)

        Returns:
            List of part metadata dicts.
        """
        self._validate_title(title_number)
        title_data = self.load_title(title_number)
        if not title_data:
            return []

        parts = []
        for chapter in title_data.get("chapters", []):
            for part in chapter.get("parts", []):
                parts.append({
                    "part_number":   part.get("part_number"),
                    "part_heading":  part.get("part_heading"),
                    "chapter_id":    chapter.get("chapter_id"),
                    "section_count": len(part.get("sections", [])),
                })

        log.info("get_parts | title=%d parts=%d", title_number, len(parts))
        return parts

    def get_section(
        self,
        title_number: int,
        part_number: str,
        section_number: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Get a specific regulation section.

        Args:
            title_number:   Title number (1–50)
            part_number:    Part number string
            section_number: Section number (e.g., "164.312")

        Returns:
            Section data dict, or None if not found.
        """
        self._validate_title(title_number)

        if not part_number or not section_number:
            raise ValueError("part_number and section_number must not be empty.")

        title_data = self.load_title(title_number)
        if not title_data:
            return None

        for chapter in title_data.get("chapters", []):
            for part in chapter.get("parts", []):
                if part.get("part_number") == part_number:
                    for section in part.get("sections", []):
                        if section.get("section_number") == section_number:
                            return section

        log.warning(
            "get_section | not found: title=%d part=%s section=%s",
            title_number, part_number, section_number,
        )
        return None

    def search_regulations(
        self,
        query: str,
        title_number: Optional[int] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        Search regulations by text.

        Args:
            query:        Search term.
            title_number: Optional title to restrict the search.
            limit:        Maximum number of results (hard-capped at 200).

        Returns:
            List of matching section metadata dicts.
        """
        if not query or not query.strip():
            raise ValueError("Search query must not be empty.")

        # Input guards
        limit = min(limit, 200)
        query_lower = query.strip().lower()

        if title_number is not None:
            self._validate_title(title_number)
            titles_to_search = [title_number]
        else:
            titles_to_search = range(1, 51)

        results = []

        for t_num in titles_to_search:
            title_data = self.load_title(t_num)
            if not title_data:
                continue

            for chapter in title_data.get("chapters", []):
                for part in chapter.get("parts", []):
                    for section in part.get("sections", []):
                        heading  = section.get("heading", "").lower()
                        reg_text = " ".join(section.get("regulation_text", [])).lower()

                        if query_lower in heading or query_lower in reg_text:
                            results.append({
                                "id":             section.get("id"),
                                "title_number":   t_num,
                                "part_number":    part.get("part_number"),
                                "section_number": section.get("section_number"),
                                "heading":        section.get("heading"),
                                "heading_full":   section.get("heading_full"),
                                "match_type":     "heading" if query_lower in heading else "text",
                            })

                            if len(results) >= limit:
                                log.info(
                                    "search_regulations | limit=%d reached for query=%r",
                                    limit, query,
                                )
                                return results

        log.info(
            "search_regulations | query=%r title=%s results=%d",
            query, title_number, len(results),
        )
        return results

    def get_regulation_by_id(self, reg_id: str) -> Optional[Dict[str, Any]]:
        """
        Get a regulation section by its composite ID (e.g., "45-164-164.312").

        Args:
            reg_id: Regulation ID in "title-part-section" format.

        Returns:
            Section data dict, or None if not found.
        """
        if not reg_id or not reg_id.strip():
            raise ValueError("reg_id must not be empty.")

        parts = reg_id.split("-")
        if len(parts) < 3:
            log.warning("get_regulation_by_id | invalid format: %r", reg_id)
            return None

        try:
            title_num   = int(parts[0])
            part_num    = parts[1]
            section_num = parts[2]
        except (ValueError, IndexError) as e:
            log.warning("get_regulation_by_id | parse error for %r: %s", reg_id, e)
            return None

        return self.get_section(title_num, part_num, section_num)


_cfr_loader: Optional[CFRLoader] = None


def _get_loader() -> CFRLoader:
    """Return the shared CFRLoader, creating it on first call."""
    global _cfr_loader
    if _cfr_loader is None:
        try:
            _cfr_loader = CFRLoader()
        except FileNotFoundError as e:
            log.error("_get_loader | %s", e)
            raise
    return _cfr_loader

def load_title(title_number: int) -> Optional[Dict]:
    """Load a CFR title."""
    return _get_loader().load_title(title_number)


def search_cfr(query: str, title: Optional[int] = None) -> List[Dict]:
    """Search CFR regulations."""
    return _get_loader().search_regulations(query, title)


def get_regulation(reg_id: str) -> Optional[Dict]:
    """Get a regulation by its composite ID."""
    return _get_loader().get_regulation_by_id(reg_id)