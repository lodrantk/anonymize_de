# extract_entities.py
from pathlib import Path
import pandas as pd
import ollama
import json
import re
import time

FILE_DIR = Path(__file__).parent
ROOT_DIR = FILE_DIR.parent
DATA_DIR = ROOT_DIR / "data"

text_dir = ROOT_DIR / "data" / "original" # Directory containing original .xlsx files with a "text" column to anonymize
entities_dir = ROOT_DIR / "entity_registries" / "raw_llm" # Directory to save raw LLM-extracted entities
entities_dir.mkdir(exist_ok=True)

files = sorted(text_dir.glob("*.xlsx"))

WINDOW = 20 # Number of rows to include in each LLM prompt window; adjust based on transcript length and LLM context limits
MODEL = "llama3.1"

# Column in your xlsx that contains the speaker/role label
ROLE_COLUMN = "role"
# Column in your xlsx that contains the utterance text
TEXT_COLUMN = "text"

BLOCKLIST = { # common misidentified entities to exclude from the registry, in lowercase
    # role labels
    "interviewer", "participant",
    # pronouns
    "er", "sie", "ich", "du", "wir", "ihr", "es",
    # phrases
    "lass uns",
    # titles / honorifics
    "herr", "frau", "doktor", "professor",
    # family / relationship nouns
    "mutter", "vater", "eltern", "bruder", "schwester", "oma", "opa",
    "onkel", "tante", "cousin", "cousine", "freund", "freundin",
    "herkunftsfamilie", "familie",
    # generic school words
    "schule", "die schule", "volksschule", "schulsystem",
    "gymnasium", "realschule", "hauptschule", "kindergarten",
    "klasse", "die klasse",
    # generic org/place words
    "nationalen", "lokalen", "stadt", "region", "gegend", "zuhause",
    "hier", "dort",
    # common nouns mistaken for names
    "vorstellungen", "therapeut", "therapeutin", "kollege", "kollegin",
    "verein", "klub", "mannschaft", "krankenhaus", "klinik", "arzt",
}

# ------------------------------------------------------------------
# Load prompt template and entity categories
# ------------------------------------------------------------------

_PROMPT_TEMPLATE = (FILE_DIR / "prompt_template.txt").read_text(encoding="utf-8")
_ENTITY_CATEGORIES: dict = json.loads((FILE_DIR / "ner_entities.json").read_text(encoding="utf-8"))

CATEGORIES = list(_ENTITY_CATEGORIES.keys())

def build_prompt(category: str) -> str:
    return _PROMPT_TEMPLATE.format(
        **_ENTITY_CATEGORIES[category], # adds description, examples_yes, examples_no, and output format for the category into the prompt

    )

# ------------------------------------------------------------------
# LLM calls
# ------------------------------------------------------------------

def call_llm_for_category(window_text: str, category: str) -> list[str]:
    """Call the LLM for a single entity category and return a list of strings.
    Retries up to 3 times if the response is not valid JSON."""
    prompt = build_prompt(category)
    messages = [{"role": "user", "content": prompt + window_text}]
    for attempt in range(3):
        response = ollama.chat(model=MODEL, messages=messages)
        raw = response["message"]["content"].strip()
        raw = re.sub(r"^```json|^```|```$", "", raw, flags=re.MULTILINE).strip()
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            print(f"      {category} attempt {attempt + 1}: malformed JSON, retrying...")
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": "Return only a valid JSON array, nothing else."})
    print(f"      Warning: {category} extraction failed after 3 attempts, returning []")
    return []

def extract_entities_from_window(window_df: pd.DataFrame) -> dict:
    """Extract all entity categories from one window of rows.
    Builds text to analyze (role & text values merged for context).
    Calls the LLM for each category, and returns a dict {category: [entities]}.
    Entities might be duplicated across categories at this stage."""
    window_text = "\n".join(
        f"[{row.Index}] {getattr(row, ROLE_COLUMN)}: {getattr(row, TEXT_COLUMN)}"
        for row in window_df.itertuples()
    )
    return {
        category: call_llm_for_category(window_text, category)
        for category in CATEGORIES
    }

# ------------------------------------------------------------------
# Filtering & Merging
# ------------------------------------------------------------------

def is_valid_entity(item: str, full_text_lower: str) -> bool:
    """Return True if the entity should be kept in the registry. 
    Filters out empty strings, blocklisted items, and things that don't appear in the transcript."""
    key = item.strip().lower()
    if not key:
        return False
    if key in BLOCKLIST:
        return False
    if key not in full_text_lower:
        return False
    return True

def merge_window_entities(all_window_entities: list[dict], full_text_lower: str) -> dict:
    """
    Merge entity lists from all windows into one deduplicated dict per category.
    Deduplicates by exact lowercase match, keeps first-seen casing.
    Filters out invalid entries.
    """
    merged = {cat: {} for cat in CATEGORIES}
    for window_entities in all_window_entities:
        for cat in CATEGORIES:
            for item in window_entities.get(cat, []):
                key = item.strip().lower()
                #if not is_valid_entity(item, full_text_lower): # inspect mistakes in the LLM output
                #   print(f"Invalid entity found: {item}")
                if key not in merged[cat] and is_valid_entity(item, full_text_lower):
                    merged[cat][key] = item.strip()
    return {cat: list(items.values()) for cat, items in merged.items()}

def build_full_text_lower(df: pd.DataFrame) -> str:
    """ For filtering entities: build one big lowercase string of all the text in the transcript, so we can check if the entity candidates actually appear in the text."""
    return " ".join(df[TEXT_COLUMN].fillna("")).lower()

def extract_entities_from_transcript(df: pd.DataFrame) -> dict:
    """Run windowed entity extraction over a full transcript dataframe."""
    full_text_lower = build_full_text_lower(df)
    all_window_entities = []

    for window_start in range(0, len(df), WINDOW):
        t0 = time.time()
        window_df = df.iloc[window_start:window_start + WINDOW]
        window_entities = extract_entities_from_window(window_df)
        all_window_entities.append(window_entities)
        rows_done = min(window_start + WINDOW, len(df))
        counts = {cat: len(window_entities.get(cat, [])) for cat in CATEGORIES}
        print(f"    Rows {window_start}-{rows_done}: {counts} ({time.time() - t0:.1f}s)")

    return merge_window_entities(all_window_entities, full_text_lower)


def save_entities(entities: dict, path: Path):
    path.write_text(json.dumps(entities, ensure_ascii=False, indent=2))

# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

t_total = time.time()

for path in files:
    out_path = entities_dir / (path.stem + "_entities.json")

    if out_path.exists():
        print(f"Skipping {path.name} — already extracted ({out_path.name})")
        continue

    print(f"\nExtracting: {path.name}")
    t_start = time.time()
    df = pd.read_excel(path)

    entities = extract_entities_from_transcript(df)
    save_entities(entities, out_path)

    summary = {cat: len(v) for cat, v in entities.items()}
    print(f"  Done in {time.time() - t_start:.1f}s — {summary}")
    print(f"  Saved to {out_path.name}")

print(f"\nAll files processed in {time.time() - t_total:.1f}s")
print(f"Review JSON files in {entities_dir} before running anonymization.")