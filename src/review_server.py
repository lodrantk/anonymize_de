"""
review_server.py  –  Entity Review Tool
Place in ROOT_DIR/src/ and run:  python review_server.py

- Binds to 127.0.0.1 only (localhost, not network-accessible)
- No external network requests

- assumes text filenames are subject_ids
"""

import json
import logging
import re
from pathlib import Path

from flask import Flask, jsonify, request

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
log = logging.getLogger(__name__)

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT_DIR        = Path(__file__).resolve().parent.parent          # ROOT_DIR
TEXT_DIR = ROOT_DIR / "data" / "original"
ENTITIES_DIR = ROOT_DIR / "entity_registries" / "raw_llm"
REVIEWED_DIR = ROOT_DIR / "entity_registries" / "reviewed"
REVIEWED_DIR.mkdir(parents=True, exist_ok=True)

CATEGORIES = ["NAMES", "PLACES", "SCHOOLS", "HOSPITALS", "ORGANIZATIONS"]

# Max length for a single entity string (sanity cap)
MAX_ENTITY_LEN = 200

app = Flask(__name__)

# ── Subject allowlist ─────────────────────────────────────────────────────────
_SUBJECT_RE = re.compile(r'^[A-Za-z0-9_\-]+$')   # safe characters only

def list_subjects() -> list[str]:
    subjects = []
    for f in sorted(TEXT_DIR.glob("*.xlsx")):
        sid = f.stem
        if _SUBJECT_RE.match(sid):
            subjects.append(sid)
    return subjects

def validate_subject(subject_id: str) -> bool:
    """Return True only if subject_id is safe and exists on disk."""
    if not _SUBJECT_RE.match(subject_id):
        return False
    return subject_id in list_subjects()

# ── Helpers ───────────────────────────────────────────────────────────────────

def load_text(subject_id: str) -> list[dict]:
    import openpyxl
    path = TEXT_DIR / f"{subject_id}.xlsx"
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    role_idx = headers.index("role")
    txt_idx  = headers.index("text")
    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        role = row[role_idx]
        txt  = row[txt_idx]
        if role is not None or txt is not None:
            rows.append({"role": str(role or "").strip(), "txt": str(txt or "").strip()})
    wb.close()
    return rows


def load_entities(subject_id: str) -> dict:
    """Prefer reviewed version, fall back to original."""
    reviewed = REVIEWED_DIR / f"{subject_id}_entities.json"
    original = ENTITIES_DIR / f"{subject_id}_entities.json"
    path = reviewed if reviewed.exists() else original
    if path.exists():
        with open(path) as f:
            data = json.load(f)
        for cat in CATEGORIES:
            data.setdefault(cat, [])
        return data
    return {cat: [] for cat in CATEGORIES}


def save_entities(subject_id: str, entities: dict) -> None:
    path = REVIEWED_DIR / f"{subject_id}_entities.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entities, f, ensure_ascii=False, indent=2)


def validate_entities_payload(data) -> tuple[bool, str]:
    """Validate that POSTed entity data matches expected schema."""
    if not isinstance(data, dict):
        return False, "payload must be a JSON object"
    for key, val in data.items():
        if key not in CATEGORIES:
            return False, f"unknown category: {key!r}"
        if not isinstance(val, list):
            return False, f"category {key!r} must be a list"
        for item in val:
            if not isinstance(item, str):
                return False, f"entities must be strings, got {type(item).__name__}"
            if len(item) > MAX_ENTITY_LEN:
                return False, f"entity string too long (max {MAX_ENTITY_LEN} chars)"
    return True, ""

# ── API Routes ────────────────────────────────────────────────────────────────

@app.route("/api/subjects")
def api_subjects():
    return jsonify(list_subjects())


@app.route("/api/transcript/<subject_id>")
def api_transcript(subject_id):
    if not validate_subject(subject_id):
        return jsonify({"error": "not found"}), 404
    try:
        rows = load_text(subject_id)
        return jsonify(rows)
    except Exception:
        log.exception("Error loading text for %s", subject_id)
        return jsonify({"error": "could not load text"}), 500


@app.route("/api/entities/<subject_id>")
def api_entities(subject_id):
    if not validate_subject(subject_id):
        return jsonify({"error": "not found"}), 404
    try:
        return jsonify(load_entities(subject_id))
    except Exception:
        log.exception("Error loading entities for %s", subject_id)
        return jsonify({"error": "could not load entities"}), 500


@app.route("/api/entities/<subject_id>", methods=["POST"])
def api_save_entities(subject_id):
    if not validate_subject(subject_id):
        return jsonify({"error": "not found"}), 404
    data = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "invalid JSON"}), 400
    ok, msg = validate_entities_payload(data)
    if not ok:
        return jsonify({"error": msg}), 400
    try:
        save_entities(subject_id, data)
        return jsonify({"ok": True})
    except Exception:
        log.exception("Error saving entities for %s", subject_id)
        return jsonify({"error": "could not save entities"}), 500

# ── Frontend ──────────────────────────────────────────────────────────────────

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Entity Review</title>
<style>
  /* No external font requests — system monospace/sans stack only */
  :root {
    --font-sans: 'Segoe UI', system-ui, -apple-system, sans-serif;
    --font-mono: 'Cascadia Code', 'Fira Code', ui-monospace, 'SF Mono', Consolas, monospace;

    --bg:        #0f1117;
    --panel:     #161b27;
    --panel2:    #1c2333;
    --border:    #2a3147;
    --text:      #cdd5f0;
    --muted:     #5a6585;
    --accent:    #4f80ff;
    --accent2:   #7c5fff;

    --c-names:   #ff6b6b;
    --c-places:  #4ecdc4;
    --c-schools: #f7d070;
    --c-hospitals:#a78bfa;
    --c-orgs:    #6ee7b7;

    --speaker-a-bg: rgba(79,128,255,0.07);
    --speaker-b-bg: rgba(124,95,255,0.05);
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--text);
    height: 100vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  /* ── Top bar ── */
  header {
    display: flex; align-items: center; gap: 12px;
    padding: 10px 20px;
    background: var(--panel);
    border-bottom: 1px solid var(--border);
    flex-shrink: 0;
  }
  header h1 {
    font-family: var(--font-mono);
    font-size: 13px; font-weight: 600;
    letter-spacing: 0.12em; text-transform: uppercase;
    color: var(--accent);
  }
  header .subject-badge {
    font-family: var(--font-mono);
    font-size: 12px; color: var(--muted);
  }
  header .subject-badge span { color: var(--text); }

  .save-btn {
    margin-left: auto;
    background: var(--accent); color: #fff;
    border: none; border-radius: 6px;
    padding: 6px 18px; font-size: 12px; font-weight: 600;
    cursor: pointer; letter-spacing: 0.05em;
    transition: opacity .15s, transform .1s;
  }
  .save-btn:hover { opacity: .85; }
  .save-btn:active { transform: scale(.97); }
  .save-btn:disabled { opacity: .4; cursor: default; }

  .save-status {
    font-size: 11px; color: #6ee7b7;
    opacity: 0; transition: opacity .4s;
    font-family: var(--font-mono);
  }
  .save-status.visible { opacity: 1; }

  /* ── Layout ── */
  .layout {
    display: flex;
    flex: 1;
    overflow: hidden;
  }

  /* ── Subject list ── */
  .subject-list {
    width: 180px; min-width: 160px;
    background: var(--panel);
    border-right: 1px solid var(--border);
    display: flex; flex-direction: column;
    overflow: hidden; flex-shrink: 0;
  }
  .subject-list h2 {
    font-size: 10px; font-weight: 600;
    text-transform: uppercase; letter-spacing: .12em;
    color: var(--muted);
    padding: 12px 14px 8px;
    flex-shrink: 0;
  }
  .subject-list ul {
    list-style: none; overflow-y: auto; flex: 1;
  }
  .subject-list ul li {
    padding: 8px 14px;
    font-size: 12px; font-family: var(--font-mono);
    cursor: pointer; border-radius: 4px; margin: 1px 6px;
    transition: background .12s;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    position: relative;
  }
  .subject-list ul li:hover { background: var(--panel2); }
  .subject-list ul li.active {
    background: rgba(79,128,255,.18);
    color: #fff;
  }
  .subject-list ul li.reviewed::after {
    content: '✓';
    position: absolute; right: 10px; top: 50%;
    transform: translateY(-50%);
    color: #6ee7b7; font-size: 10px;
  }

  /* ── Transcript ── */
  .transcript-area {
    flex: 1;
    overflow-y: auto;
    padding: 20px 28px;
    background: var(--bg);
  }
  .empty-state {
    color: var(--muted); font-size: 13px; margin-top: 40px;
    text-align: center; font-family: var(--font-mono);
  }

  .turn {
    display: flex; gap: 10px;
    margin-bottom: 6px;
    padding: 8px 12px;
    border-radius: 6px;
    line-height: 1.65;
    font-size: 13.5px;
  }
  .turn.speaker-a { background: var(--speaker-a-bg); }
  .turn.speaker-b { background: var(--speaker-b-bg); }

  .turn-role {
    font-family: var(--font-mono);
    font-size: 10px; font-weight: 600;
    text-transform: uppercase; letter-spacing: .08em;
    min-width: 76px;
    padding-top: 3px;
    flex-shrink: 0;
  }
  .turn.speaker-a .turn-role { color: var(--accent); }
  .turn.speaker-b .turn-role { color: var(--accent2); }

  .turn-text { flex: 1; }

  /* Entity highlights */
  mark.entity {
    border-radius: 3px;
    padding: 1px 3px;
    cursor: pointer;
    font-weight: 500;
    transition: filter .1s;
  }
  mark.entity:hover { filter: brightness(1.3); }
  mark.NAMES     { background: rgba(255,107,107,.22); color: var(--c-names); }
  mark.PLACES    { background: rgba(78,205,196,.18); color: var(--c-places); }
  mark.SCHOOLS   { background: rgba(247,208,112,.18); color: var(--c-schools); }
  mark.HOSPITALS { background: rgba(167,139,250,.18); color: var(--c-hospitals); }
  mark.ORGANIZATIONS { background: rgba(110,231,183,.18); color: var(--c-orgs); }

  /* Selection tooltip */
  #sel-tooltip {
    position: fixed; display: none;
    background: var(--panel2); border: 1px solid var(--border);
    border-radius: 8px; padding: 8px;
    z-index: 200; box-shadow: 0 8px 32px rgba(0,0,0,.5);
  }
  #sel-tooltip label {
    display: block; font-size: 10px; color: var(--muted);
    margin-bottom: 6px; text-transform: uppercase; letter-spacing: .08em;
  }
  #sel-tooltip .cat-btns { display: flex; gap: 5px; flex-wrap: wrap; }
  .cat-btn {
    font-size: 11px; font-weight: 600; border: none;
    border-radius: 4px; padding: 4px 9px;
    cursor: pointer; transition: opacity .12s;
  }
  .cat-btn:hover { opacity: .8; }
  .cat-btn.NAMES     { background: rgba(255,107,107,.3); color: var(--c-names); }
  .cat-btn.PLACES    { background: rgba(78,205,196,.25); color: var(--c-places); }
  .cat-btn.SCHOOLS   { background: rgba(247,208,112,.25); color: var(--c-schools); }
  .cat-btn.HOSPITALS { background: rgba(167,139,250,.25); color: var(--c-hospitals); }
  .cat-btn.ORGANIZATIONS { background: rgba(110,231,183,.25); color: var(--c-orgs); }

  /* ── Entity panel ── */
  .entity-panel {
    width: 260px; min-width: 240px;
    background: var(--panel);
    border-left: 1px solid var(--border);
    display: flex; flex-direction: column;
    overflow: hidden; flex-shrink: 0;
  }
  .entity-panel h2 {
    font-size: 10px; font-weight: 600;
    text-transform: uppercase; letter-spacing: .12em;
    color: var(--muted);
    padding: 12px 14px 8px;
    flex-shrink: 0;
  }
  .entity-panel-inner {
    overflow-y: auto; flex: 1; padding: 0 10px 16px;
  }

  .cat-section { margin-bottom: 14px; }
  .cat-header {
    display: flex; align-items: center; gap: 6px;
    margin-bottom: 6px; padding: 0 4px;
  }
  .cat-dot {
    width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0;
  }
  .cat-title {
    font-size: 10px; font-weight: 600; text-transform: uppercase;
    letter-spacing: .1em;
  }
  .cat-dot.NAMES, .cat-title.NAMES { background: var(--c-names); color: var(--c-names); background: none; }
  .cat-dot.NAMES { background: var(--c-names); }
  .cat-dot.PLACES { background: var(--c-places); }
  .cat-title.PLACES { color: var(--c-places); }
  .cat-dot.SCHOOLS { background: var(--c-schools); }
  .cat-title.SCHOOLS { color: var(--c-schools); }
  .cat-dot.HOSPITALS { background: var(--c-hospitals); }
  .cat-title.HOSPITALS { color: var(--c-hospitals); }
  .cat-dot.ORGANIZATIONS { background: var(--c-orgs); }
  .cat-title.ORGANIZATIONS { color: var(--c-orgs); }

  .entity-list { display: flex; flex-direction: column; gap: 3px; }
  .entity-chip {
    display: flex; align-items: center;
    background: var(--panel2); border-radius: 5px;
    padding: 4px 8px; gap: 6px;
    font-size: 12px;
    border: 1px solid transparent;
    transition: border-color .1s;
  }
  .entity-chip:hover { border-color: var(--border); }
  .entity-chip .chip-text { flex: 1; font-family: var(--font-mono); font-size: 11px; }

  .chip-move {
    position: relative; flex-shrink: 0;
  }
  .chip-move-btn {
    background: none; border: none; cursor: pointer;
    color: var(--muted); font-size: 11px; padding: 1px 3px;
    border-radius: 3px; line-height: 1;
    transition: color .1s, background .1s;
  }
  .chip-move-btn:hover { color: var(--text); background: var(--border); }

  .chip-move-menu {
    position: absolute; right: 0; top: 22px;
    background: var(--panel2); border: 1px solid var(--border);
    border-radius: 6px; z-index: 100;
    min-width: 130px; overflow: hidden;
    box-shadow: 0 6px 24px rgba(0,0,0,.5);
    display: none;
  }
  .chip-move-menu.open { display: block; }
  .chip-move-menu button {
    display: block; width: 100%;
    background: none; border: none; cursor: pointer;
    color: var(--text); text-align: left;
    padding: 7px 12px; font-size: 11px;
    transition: background .1s;
  }
  .chip-move-menu button:hover { background: var(--border); }

  .chip-del {
    background: none; border: none; cursor: pointer;
    color: var(--muted); font-size: 13px; padding: 0 2px; line-height: 1;
    transition: color .1s;
    flex-shrink: 0;
  }
  .chip-del:hover { color: var(--c-names); }

  .empty-cat { font-size: 11px; color: var(--muted); padding: 4px 4px 0; font-style: italic; }

  /* scrollbar */
  ::-webkit-scrollbar { width: 5px; height: 5px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
</style>
</head>
<body>

<header>
  <h1>Entity Review</h1>
  <span class="subject-badge" id="hdr-subject"></span>
  <button class="save-btn" id="save-btn" disabled onclick="saveEntities()">Save ✓</button>
  <span class="save-status" id="save-status">Saved!</span>
</header>

<div class="layout">

  <!-- Subject list -->
  <nav class="subject-list">
    <h2>Files</h2>
    <ul id="subject-ul"></ul>
  </nav>

  <!-- Transcript -->
  <main class="transcript-area" id="transcript-area">
    <div class="empty-state">← Select a file to begin</div>
  </main>

  <!-- Entity panel -->
  <aside class="entity-panel">
    <h2>Entities</h2>
    <div class="entity-panel-inner" id="entity-panel-inner">
      <div class="empty-cat">No file selected.</div>
    </div>
  </aside>

</div>

<!-- Selection tooltip -->
<div id="sel-tooltip">
  <label>Add selection to →</label>
  <div class="cat-btns" id="cat-btns"></div>
</div>

<script>
const CATEGORIES = ["NAMES","PLACES","SCHOOLS","HOSPITALS","ORGANIZATIONS"];

let currentSubject = null;
let transcript = [];
let entities = {};
let speakerRoles = [];  // ordered list of unique roles seen, for alternating colours

// ── Boot ─────────────────────────────────────────────────────────────────────
async function init() {
  const subjects = await fetch('/api/subjects').then(r=>r.json());
  renderSubjectList(subjects);
}

function renderSubjectList(subjects) {
  const ul = document.getElementById('subject-ul');
  ul.innerHTML = '';
  subjects.forEach(s => {
    const li = document.createElement('li');
    li.textContent = s;
    li.dataset.sid = s;
    li.onclick = () => selectSubject(s);
    ul.appendChild(li);
  });
}

async function selectSubject(sid) {
  currentSubject = sid;
  document.querySelectorAll('#subject-ul li').forEach(li => {
    li.classList.toggle('active', li.dataset.sid === sid);
  });
  document.getElementById('hdr-subject').innerHTML = `File: <span>${sid}</span>`;
  document.getElementById('save-btn').disabled = false;

  const [tx, ent] = await Promise.all([
    fetch(`/api/transcript/${sid}`).then(r=>r.json()),
    fetch(`/api/entities/${sid}`).then(r=>r.json()),
  ]);
  transcript = tx;
  entities = ent;
  CATEGORIES.forEach(c => { if (!entities[c]) entities[c] = []; });

  // Collect unique speaker roles in order of first appearance
  speakerRoles = [];
  transcript.forEach(row => {
    if (row.role && !speakerRoles.includes(row.role)) speakerRoles.push(row.role);
  });

  renderTranscript();
  renderEntityPanel();
}

// ── Transcript rendering ──────────────────────────────────────────────────────
function escapeRx(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function buildHighlightMap() {
  const all = [];
  CATEGORIES.forEach(cat => {
    (entities[cat] || []).forEach(phrase => {
      if (phrase.trim()) all.push({ phrase: phrase.trim(), cat });
    });
  });
  all.sort((a,b) => b.phrase.length - a.phrase.length);
  return all;
}

function renderTranscript() {
  const area = document.getElementById('transcript-area');
  const highlights = buildHighlightMap();

  area.innerHTML = transcript.map(row => {
    // Alternate background by speaker index
    const speakerIdx = speakerRoles.indexOf(row.role);
    const roleClass = speakerIdx % 2 === 0 ? 'speaker-a' : 'speaker-b';
    const highlighted = highlightTextPunct(row.txt || '', highlights);
    return `<div class="turn ${roleClass}">
      <span class="turn-role">${escapeHtml(row.role||'')}</span>
      <span class="turn-text">${highlighted}</span>
    </div>`;
  }).join('') || '<div class="empty-state">No rows found.</div>';
}

function highlightTextPunct(raw, highlights) {
  if (!highlights.length) return escapeHtml(raw);

  const parts = highlights.map(h => escapeRx(h.phrase));
  const segments = [];

  let safe = false;
  try { new RegExp('(?<=a)b'); safe = true; } catch(e) {}

  if (safe) {
    const rx2 = new RegExp(`(?<=[^\\w]|^)(${parts.join('|')})(?=[^\\w]|$)`, 'giu');
    let m2;
    while ((m2 = rx2.exec(raw)) !== null) {
      segments.push({ start: m2.index, end: m2.index + m2[0].length, matched: m2[0] });
    }
  } else {
    const rx3 = new RegExp(`((?:[^\\w]|^))(${parts.join('|')})(?=[^\\w]|$)`, 'gi');
    let m3;
    while ((m3 = rx3.exec(raw)) !== null) {
      const prefixLen = m3[1].length;
      const start = m3.index + prefixLen;
      const end = start + m3[2].length;
      segments.push({ start, end, matched: m3[2] });
    }
  }

  if (!segments.length) return escapeHtml(raw);

  let out = '';
  let pos = 0;
  for (const seg of segments) {
    if (seg.start < pos) continue;
    out += escapeHtml(raw.slice(pos, seg.start));
    let cat = null;
    for (const h of highlights) {
      if (h.phrase.toLowerCase() === seg.matched.toLowerCase()) { cat = h.cat; break; }
    }
    out += `<mark class="entity ${cat}" data-phrase="${escapeAttr(seg.matched)}" data-cat="${cat}" onclick="handleMarkClick(event,this)">${escapeHtml(seg.matched)}</mark>`;
    pos = seg.end;
  }
  out += escapeHtml(raw.slice(pos));
  return out;
}

// ── Entity panel ──────────────────────────────────────────────────────────────
function renderEntityPanel() {
  const panel = document.getElementById('entity-panel-inner');
  panel.innerHTML = CATEGORIES.map(cat => {
    const items = entities[cat] || [];
    const chips = items.length
      ? items.map((phrase, idx) => chipHTML(cat, phrase, idx)).join('')
      : `<div class="empty-cat">none</div>`;
    return `<div class="cat-section" id="cat-${cat}">
      <div class="cat-header">
        <div class="cat-dot ${cat}"></div>
        <span class="cat-title ${cat}">${cat}</span>
      </div>
      <div class="entity-list" id="list-${cat}">${chips}</div>
    </div>`;
  }).join('');
}

function chipHTML(cat, phrase, idx) {
  const moveTo = CATEGORIES.filter(c=>c!==cat).map(c=>
    `<button onclick="moveEntity('${escapeAttr(phrase)}','${cat}','${c}')">${c}</button>`
  ).join('');
  return `<div class="entity-chip" id="chip-${cat}-${idx}">
    <span class="chip-text">${escapeHtml(phrase)}</span>
    <div class="chip-move">
      <button class="chip-move-btn" title="Move to…" onclick="toggleMoveMenu(this)">⇄</button>
      <div class="chip-move-menu">${moveTo}</div>
    </div>
    <button class="chip-del" title="Remove" onclick="removeEntity('${escapeAttr(phrase)}','${cat}')">×</button>
  </div>`;
}

function toggleMoveMenu(btn) {
  const menu = btn.nextElementSibling;
  const wasOpen = menu.classList.contains('open');
  document.querySelectorAll('.chip-move-menu.open').forEach(m=>m.classList.remove('open'));
  if (!wasOpen) menu.classList.add('open');
}
document.addEventListener('click', e => {
  if (!e.target.closest('.chip-move')) {
    document.querySelectorAll('.chip-move-menu.open').forEach(m=>m.classList.remove('open'));
  }
});

function removeEntity(phrase, cat) {
  entities[cat] = (entities[cat]||[]).filter(p => p.toLowerCase() !== phrase.toLowerCase());
  renderTranscript();
  renderEntityPanel();
}

function moveEntity(phrase, fromCat, toCat) {
  removeEntitySilent(phrase, fromCat);
  addEntitySilent(phrase, toCat);
  renderTranscript();
  renderEntityPanel();
}

function addEntitySilent(phrase, cat) {
  if (!entities[cat]) entities[cat] = [];
  if (!entities[cat].some(p => p.toLowerCase() === phrase.toLowerCase())) {
    entities[cat].push(phrase);
  }
}
function removeEntitySilent(phrase, cat) {
  entities[cat] = (entities[cat]||[]).filter(p => p.toLowerCase() !== phrase.toLowerCase());
}

// ── Tooltip ───────────────────────────────────────────────────────────────────
const tooltip = document.getElementById('sel-tooltip');
const catBtns = document.getElementById('cat-btns');

let pendingAction = null;

function showTooltip(x, y, buttons) {
  catBtns.innerHTML = '';
  buttons.forEach(({ label, className, style, action }) => {
    const btn = document.createElement('button');
    btn.className = `cat-btn ${className || ''}`;
    if (style) btn.style.cssText = style;
    btn.textContent = label;
    btn.addEventListener('mousedown', e => { e.stopPropagation(); });
    btn.addEventListener('click', e => {
      e.stopPropagation();
      hideTooltip();
      action();
    });
    catBtns.appendChild(btn);
  });
  tooltip.style.left = `${x}px`;
  tooltip.style.top  = `${y}px`;
  tooltip.style.display = 'block';
}

function hideTooltip() {
  tooltip.style.display = 'none';
  pendingAction = null;
}

document.addEventListener('mousedown', e => {
  if (!e.target.closest('#sel-tooltip')) hideTooltip();
});

// ── Text selection → add to category ─────────────────────────────────────────
document.getElementById('transcript-area').addEventListener('mouseup', e => {
  if (e.target.closest('#sel-tooltip')) return;
  setTimeout(() => {
    const sel = window.getSelection();
    const text = sel ? sel.toString().trim() : '';
    if (!text) { hideTooltip(); return; }
    const clean = text.replace(/^[^\w]+|[^\w]+$/g, '');
    if (!clean) { hideTooltip(); return; }

    const range = sel.getRangeAt(0);
    const rect  = range.getBoundingClientRect();
    const x = rect.left + window.scrollX;
    const y = rect.bottom + window.scrollY + 6;

    showTooltip(x, y, CATEGORIES.map(cat => ({
      label: cat,
      className: cat,
      action: () => {
        addEntitySilent(clean, cat);
        window.getSelection().removeAllRanges();
        renderTranscript();
        renderEntityPanel();
      }
    })));
  }, 10);
});

// ── Click on existing highlight → move / remove ───────────────────────────────
function handleMarkClick(e, el) {
  e.stopPropagation();
  window.getSelection().removeAllRanges();

  const phrase = el.dataset.phrase;
  const cat    = el.dataset.cat;
  const rect   = el.getBoundingClientRect();
  const x = rect.left + window.scrollX;
  const y = rect.bottom + window.scrollY + 6;

  const moveButtons = CATEGORIES.filter(c => c !== cat).map(c => ({
    label: `→ ${c}`,
    className: c,
    action: () => { moveEntity(phrase, cat, c); }
  }));

  const removeButton = {
    label: '✕ Remove',
    className: '',
    style: 'background:rgba(255,107,107,.2);color:#ff6b6b',
    action: () => { removeEntity(phrase, cat); }
  };

  showTooltip(x, y, [...moveButtons, removeButton]);
}

// ── Save ──────────────────────────────────────────────────────────────────────
async function saveEntities() {
  if (!currentSubject) return;
  await fetch(`/api/entities/${currentSubject}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(entities),
  });
  const li = document.querySelector(`#subject-ul li[data-sid="${currentSubject}"]`);
  if (li) li.classList.add('reviewed');
  const status = document.getElementById('save-status');
  status.classList.add('visible');
  setTimeout(() => status.classList.remove('visible'), 2000);
}

// ── Utils ─────────────────────────────────────────────────────────────────────
function escapeHtml(s) {
  return String(s||'')
    .replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function escapeAttr(s) {
  return String(s||'').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}

init();
</script>
</body>
</html>"""


@app.route("/")
def index():
    return HTML


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5050
    print(f"\n  Entity Review Tool")
    print(f"  Open → http://localhost:{port}")
    print(f"  Bound to 127.0.0.1 only — not accessible from the network\n")
    app.run(host="127.0.0.1", port=port, debug=False)