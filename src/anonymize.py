"""
1. Reads .xlsx files from data/original/. 
- Each file must have a column named "text" containing the utterances to be anonymized; 
all other columns are preserved unchanged.
2. For each file, loads the corresponding entity JSON from data/entities_reviewed/
(falling back to data/entities/ if no reviewed version exists),
3. assigns a sequential placeholder to each entity (e.g. [NAME_1], [PLACE_2]),
4. and replaces every occurrence in the text column using case-insensitive matching.
5. The result is written to data/anonymized/.
"""
from pathlib import Path
import pandas as pd
import json
import re

FILE_DIR = Path(__file__).parent
ROOT_DIR = FILE_DIR.parent
ROOTDATA_DIR = ROOT_DIR / "data"

text_dir = ROOT_DIR / "data" / "original"
entities_reviewed_dir = ROOT_DIR / "entity_registries" / "reviewed"
entities_dir = ROOT_DIR / "entity_registries" / "raw_llm"
output_dir = ROOT_DIR / "data" / "anonymized"
output_dir.mkdir(exist_ok=True)

files = sorted(text_dir.glob("*.xlsx"))

# Column in your xlsx that contains the utterance text to be anonymized
TEXT_COLUMN = "text"

CATEGORY_PREFIXES = {
    "names":         "NAME",
    "places":        "PLACE",
    "schools":       "SCHOOL",
    "hospitals":     "HOSPITAL",
    "organizations": "ORG",
}


# ------------------------------------------------------------------
# Registry
# ------------------------------------------------------------------

def get_entities_path(stem: str) -> Path | None:
    """Return reviewed entity path if it exists, else fall back to original."""
    reviewed = entities_reviewed_dir / f"{stem}_entities.json"
    if reviewed.exists():
        return reviewed
    original = entities_dir / f"{stem}_entities.json"
    if original.exists():
        return original
    return None


def load_entities(path: Path) -> dict:
    return json.loads(path.read_text())


def deduplicate_across_categories(entities: dict) -> dict:
    """
    Remove from places anything that also appears in schools or hospitals.
    Schools and hospitals are more specific and take priority.
    """
    priority = set()
    for cat in ["schools", "hospitals", "organizations"]:
        for item in entities.get(cat, []):
            priority.add(item.strip().lower())

    entities["places"] = [
        item for item in entities.get("places", [])
        if item.strip().lower() not in priority
    ]
    return entities


def build_registry(entities: dict) -> dict:
    """
    Assign a stable placeholder to each entity.
    Returns {original_text: placeholder}.
    """
    registry = {}
    for cat, items in entities.items():
        prefix = CATEGORY_PREFIXES.get(cat.lower(), cat.upper())
        for i, item in enumerate(items, start=1):
            registry[item.strip()] = f"[{prefix}_{i}]"
    return registry


# ------------------------------------------------------------------
# Replacement
# ------------------------------------------------------------------

def replace_entities_in_text(text: str, registry: dict) -> str:
    """
    Replace all entities with their placeholders.
    """
    if not isinstance(text, str):
        return text
    for original, placeholder in sorted(registry.items(), key=lambda x: len(x[0]), reverse=True):
        text = re.sub(re.escape(original), placeholder, text, flags=re.IGNORECASE)
    return text


def anonymize_dataframe(df: pd.DataFrame, registry: dict) -> pd.DataFrame:
    """Add anon_text column immediately after the text column."""
    df = df.copy()
    df["anon_text"] = df[TEXT_COLUMN].apply(lambda t: replace_entities_in_text(t, registry))
    cols = list(df.columns)
    cols.remove("anon_text")
    text_idx = cols.index(TEXT_COLUMN)
    cols.insert(text_idx + 1, "anon_text")
    return df[cols]

# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

for path in files:
    stem = path.stem
    entities_path = get_entities_path(stem)

    if entities_path is None:
        print(f"Skipping {path.name} — no entity file found")
        continue

    source = "reviewed" if "reviewed" in str(entities_path) else "original"
    df = pd.read_excel(path)
    entities = load_entities(entities_path)
    entities = deduplicate_across_categories(entities)
    registry = build_registry(entities)
    df = anonymize_dataframe(df, registry)

    out_path = output_dir / path.name
    df = df.drop(columns=[TEXT_COLUMN]).rename(columns={"anon_text": TEXT_COLUMN})
    df.to_excel(out_path, index=False)
    print(f"{path.name} [{source}] → {len(registry)} entities replaced → {out_path.name}")