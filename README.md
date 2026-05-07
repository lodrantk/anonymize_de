# German Interview Pseudonymization Pipeline

A three-stage pipeline for extracting, reviewing, and replacing named entities in German text with [Ollama](https://ollama.com) running locally with `llama3.1`.

Suitable for naturalistic text and spoken-language transcripts. The automated NER often yields false positives — making it a useful starting point, but one that requires manual review. Easily adaptable to other information extraction tasks by adjusting the prompts.

The example data was generated via Anthropic‘s Sonnet.
---

```
data/original/*.xlsx  →  extract_entities.py  →  review_server.py  →  anonymize.py  →  data/anonymized/*.xlsx
```

---

## Setup

```bash
pip install pandas openpyxl flask ollama
ollama pull llama3.1
```
---

## Stage 1 — extract_entities.py

Reads each transcript, splits it into windows of 20 rows, and asks the LLM to extract entities by category. Results are saved to `entity_registies/raw_llm` as JSON.

**Entity categories:** `NAMES`, `PLACES`, `SCHOOLS`, `HOSPITALS`, `ORGANIZATIONS`.

## Stage 2 — review_server.py

```bash
python anonymize/review_server.py        # http://localhost:5050
python anonymize/review_server.py 8080   # custom port
```

A local web UI for correcting the LLM output. Entities are highlighted inline in the transcript. You can remove false positives, move entities between categories, and add missed ones by selecting text. Reviewed files are saved to `entity_registies/reviewed` and take priority in stage 3.

## Stage 3 — anonymize.py

Replaces entities with stable placeholders (`[NAME_1]`, `[PLACE_1]`, etc.) and writes anonymized files to `data/anonymized/`.

---

## Example data

`data/original/` contains two short fictional interviews (`P001.xlsx`, `P002.xlsx`) for testing.