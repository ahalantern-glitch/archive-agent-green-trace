import re, sqlite3, os, unicodedata
import sys as _sys; _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fold import fold_ar
FOLD = os.environ.get("ARCHIVE_FOLD") == "1"
# ARCHIVE_FOLD=1 selects the folded index on its own, so one variable is enough to
# run the fixed arm. ARCHIVE_DB still wins if you point it somewhere else.
_DEFAULT_DB = "archive_fold.db" if FOLD else "archive.db"
DB_PATH = os.environ.get("ARCHIVE_DB") or os.path.join(os.path.dirname(__file__), "..", "data", _DEFAULT_DB)
_TATWEEL = "\u0640"
_DIACRITICS = re.compile("[\u064B-\u0652\u0670\u0653-\u0655]")

def _con():
    con = sqlite3.connect(DB_PATH); con.row_factory = sqlite3.Row; return con

def search_archive(query: str) -> dict:
    """Full-text search over the archive index (default FTS5 unicode61 tokenizer)."""
    q = unicodedata.normalize("NFC", (query or "").strip())
    if FOLD:
        q = fold_ar(q)
    if not q:
        return {"status": "ok", "count": 0, "results": [], "query": q}
    # Quote each token so FTS5 operators (-, OR, NEAR) in a user query cannot change the search.
    safe = " ".join('"' + t.replace('"', '') + '"' for t in q.split() if t.strip())
    con = _con()
    try:
        rows = con.execute(
            "SELECT r.id, r.name_ar, r.name_en, r.place_ar, r.year FROM fts f "
            "JOIN rec r ON r.id = f.id WHERE fts MATCH ? ORDER BY rank LIMIT 5", (safe,)).fetchall()
        status = "ok"
    except sqlite3.OperationalError as e:
        rows, status = [], "query_error: %s" % e
    con.close()
    return {"status": status, "count": len(rows), "query": q,
            "results": [dict(r) for r in rows]}

def normalize_and_expand_query(query: str) -> dict:
    """Return spelling variants of the query for a second search attempt."""
    base = _DIACRITICS.sub("", (query or "").replace(_TATWEEL, ""))
    v = []
    def add(x):
        x = re.sub(r"\s+", " ", x).strip()
        if x and x not in v: v.append(x)
    add(query)
    add(base)
    alef = base.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    add(alef)
    add(alef.replace("ى", "ي"))
    add(alef.replace("ى", "ي").replace("ة", "ه"))
    add(alef.replace("ى", "ي").replace("ة", "ه").replace(" ", ""))
    return {"status": "ok", "variants": v,
            "note": "Search again with these variants before concluding that a record is missing."}

def verify_primary_record(record_id: str) -> dict:
    """Fetch the full record and confirm it exists in the primary register."""
    con = _con()
    row = con.execute("SELECT * FROM rec WHERE id = ?", ((record_id or "").strip(),)).fetchone()
    con.close()
    if not row:
        return {"status": "not_found", "record_id": record_id, "verified": False}
    return {"status": "ok", "verified": True, "record": dict(row)}

TOOLS = {"search_archive": search_archive,
         "normalize_and_expand_query": normalize_and_expand_query,
         "verify_primary_record": verify_primary_record}

TOOL_SPECS = [
 {"type": "function", "function": {
   "name": "search_archive",
   "description": "Search the historical archive index. Returns matching records with id, names, place and year.",
   "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "Search text, usually the name or place the user asked about."}}, "required": ["query"]}}},
 {"type": "function", "function": {
   "name": "normalize_and_expand_query",
   "description": "Return orthographic variants of a query (hamza forms, ta marbuta, alef maqsura, spacing) so a second search can be attempted.",
   "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
 {"type": "function", "function": {
   "name": "verify_primary_record",
   "description": "Fetch the full record by id from the primary register. Use before quoting any fact.",
   "parameters": {"type": "object", "properties": {"record_id": {"type": "string"}}, "required": ["record_id"]}}},
]

SYSTEM = """You are an archive research assistant. Answer questions about the historical archive.

Rules:
1. Answer only from records returned by the tools. Never invent a date, a name or a place.
2. If search_archive returns no results, do not conclude that the archive has no record. Call
   normalize_and_expand_query, search again with the variants it returns, and only then decide.
3. Quote the record id you used at the end of your answer, in the form [id].
4. Reply in the language of the question."""
