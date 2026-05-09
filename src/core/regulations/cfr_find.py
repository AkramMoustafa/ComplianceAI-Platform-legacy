import json
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

log = logging.getLogger("cfr_find")

JSON_DIR = Path(__file__).parent.parent.parent.parent / "cfr_data" / "ecfr_titles_json"

def load_title_json(title_number: int) -> Optional[Dict[str, Any]]:
    """Load the JSON file for a given CFR title number."""
    if not (1 <= title_number <= 50):
        log.error("load_title_json | invalid title number: %d", title_number)
        print(f"ERROR: Title number must be between 1 and 50.")
        return None

    file_path = JSON_DIR / f"title-{title_number}.json"

    if not file_path.exists():
        log.warning("load_title_json | file not found: %s", file_path)
        print(f"ERROR: Title {title_number} does not exist.")
        return None

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log.error("load_title_json | failed to read title %d: %s", title_number, e)
        print(f"ERROR: Could not load title {title_number}.")
        return None


def list_parts(title_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return a flat list of all parts across all chapters."""
    parts = []
    for chapter in title_data.get("chapters", []):
        for part in chapter.get("parts", []):
            parts.append(part)
    return parts


def list_sections(part: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return the list of sections inside a part."""
    return part.get("sections", [])


def choose_title() -> int:
    """Prompt the user to choose a CFR Title number."""
    while True:
        try:
            t = int(input("Enter Title number (1–50): "))
            if 1 <= t <= 50:
                return t
            print("Invalid title number. Must be between 1 and 50.")
        except ValueError:
            print("Please enter a valid number.")


def choose_part(parts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Prompt the user to choose a Part from the available parts."""
    if not parts:
        print("No parts available for this title.")
        return None

    print("\nAvailable Parts:")
    for p in parts:
        print(f"  Part {p['part_number']}: {p.get('part_heading', '')}")

    while True:
        part_num = input("\nEnter Part number: ").strip()
        for p in parts:
            if p["part_number"] == part_num:
                return p
        print("Invalid part number. Try again.")


def choose_section(sections: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Prompt the user to choose a Section."""
    if not sections:
        print("No sections available for this part.")
        return None

    print("\nAvailable Sections:")
    for s in sections:
        print(f"  § {s['section_number']}: {s['heading']}")

    while True:
        section_num = input("\nEnter Section number (e.g., 1.1): ").strip()
        for s in sections:
            if s["section_number"] == section_num:
                return s
        print("Invalid section number. Try again.")



def show_section(section: Dict[str, Any]):
    """Display full regulation text for a section."""
    print("\n======================")
    print(f"SECTION {section['section_number']}: {section['heading']}")
    print("======================\n")

    for para in section.get("regulation_text", []):
        print(para)
        print()

    citations = section.get("citations", [])
    if citations:
        print("CITATIONS:")
        for c in citations:
            print(" -", c)


def ask_add(section: Dict[str, Any], collection: List[Dict[str, Any]]):
    """Ask the user whether to save this regulation to their collection."""
    choice = input("\nAdd this regulation to your collection? (y/n): ").lower().strip()
    if choice == "y":
        collection.append(section)
        print("Added to your collection.\n")
    else:
        print("Not added.\n")



def main():
    # Collection is local to this session — not a shared global
    selected_regulations: List[Dict[str, Any]] = []

    while True:
        print("\n=== ECFR Regulation Browser ===")

        # Step 1: Choose Title
        title_number = choose_title()
        title_data   = load_title_json(title_number)
        if title_data is None:
            continue

        # Step 2: Choose Part
        parts = list_parts(title_data)
        part  = choose_part(parts)
        if part is None:
            continue

        # Step 3: Choose Section
        sections = list_sections(part)
        section  = choose_section(sections)
        if section is None:
            continue

        # Step 4: Display Regulation
        show_section(section)

        # Step 5: Optionally save to collection
        ask_add(section, selected_regulations)

        # Continue?
        again = input("Browse another regulation? (y/n): ").lower().strip()
        if again != "y":
            break

    # Summary at exit
    print("\nYour selected regulations:")
    for s in selected_regulations:
        print(f" - {s.get('id', 'N/A')}: {s.get('heading', '')}")

    print("\nDone.")


if __name__ == "__main__":
    main()