import json, os, sqlite3, sys, unicodedata
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "data"))
from catalog import RECORDS
from ids import opaque
import sys as _sys; _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fold import fold_ar

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "archive.db")

def build(path=DB_PATH, fold=False):
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE rec (id TEXT PRIMARY KEY, name_ar TEXT, name_en TEXT,
                   place_ar TEXT, place_en TEXT, year INTEGER, sum_ar TEXT, sum_en TEXT)""")
    # Default FTS5 tokenizer (unicode61). No Arabic orthography normalisation anywhere.
    con.execute("CREATE VIRTUAL TABLE fts USING fts5(id UNINDEXED, name_ar, sum_ar, name_en, sum_en)")
    nfc = lambda x: unicodedata.normalize("NFC", x) if isinstance(x, str) else x
    for r in RECORDS:
        con.execute("INSERT INTO rec VALUES (?,?,?,?,?,?,?,?)",
                    (opaque(r["id"]), nfc(r["ar"]), nfc(r["en"]), nfc(r["place_ar"]), nfc(r["place_en"]), r["year"], nfc(r["sum_ar"]), nfc(r["sum_en"])))
        # The display table keeps the original orthography; only the index is folded.
        fx = fold_ar if fold else (lambda x: unicodedata.normalize("NFC", x) if isinstance(x, str) else x)
        con.execute("INSERT INTO fts VALUES (?,?,?,?,?)",
                    (opaque(r["id"]), fx(r["ar"]), fx(r["sum_ar"]), fx(r["en"]), fx(r["sum_en"])))
    con.commit(); con.close()
    return path

if __name__ == "__main__":
    p = build()
    con = sqlite3.connect(p)
    print("records:", con.execute("select count(*) from rec").fetchone()[0])
    for q in ["الاسكندريه", "الإسكندرية", "الاقصر", "الأقصر"]:
        n = con.execute("select count(*) from fts where fts match ?", (q,)).fetchone()[0]
        print(f"  query {q!r} -> {n}")
    # The folded arm needs its own index; build both so the two commands in the
    # README work on a fresh clone without a second step.
    fp = build(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "archive_fold.db"), fold=True)
    print("folded index:", os.path.normpath(fp))
