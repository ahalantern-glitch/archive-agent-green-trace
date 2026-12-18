"""One-command demo of the Arabic search gap.

    python3 demo.py

Builds both indexes on first run (the unfolded one and the folded one), then prints:

1. the same record name written two ways, before and after folding
2. every record name written the way an Egyptian user types it, before and after
3. the case folding does NOT fix: a raw natural-language question, because
   FTS5 ANDs every token

No model call and no Sentry account needed, so a reader can reproduce the whole
data-layer claim with one command and no API key. Exits non-zero if the numbers
move, so it works as a check and not only as a demo.
"""
import os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from archive.db import build
from data.catalog import RECORDS
from data.eval_set import PAIRS
from data.holdout import HOLDOUT

BUGGY_DB = os.path.join(HERE, "data", "archive.db")
FOLD_DB = os.path.join(HERE, "data", "archive_fold.db")

CASES = [
    ("entity, colloquial", "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0627\u0633\u0643\u0646\u062f\u0631\u064a\u0647"),
    ("entity, canonical", "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0625\u0633\u0643\u0646\u062f\u0631\u064a\u0629"),
    ("full question, canonical", "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0625\u0633\u0643\u0646\u062f\u0631\u064a\u0629 \u0627\u062a\u0628\u0646\u062a \u0627\u0645\u062a\u0649\u061f"),
]


def _missing(path):
    return (not os.path.exists(path)) or os.path.getsize(path) == 0


def build_indexes():
    """Both arms, so the demo works from a fresh clone."""
    if _missing(BUGGY_DB):
        build(BUGGY_DB)
    if _missing(FOLD_DB):
        build(FOLD_DB, fold=True)


def search(q, fold):
    env = dict(os.environ)
    if fold:
        env["ARCHIVE_FOLD"] = "1"
        env["ARCHIVE_DB"] = FOLD_DB
    else:
        env.pop("ARCHIVE_FOLD", None)
        env.pop("ARCHIVE_DB", None)
    code = ("import sys; sys.path.insert(0,'%s')\n"
            "from archive.tools import search_archive\n"
            "r=search_archive(%r)\n"
            "print(r['count'], '|', r['results'][0]['name_ar'] if r['results'] else '-')\n") % (HERE, q)
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    return res.stdout.strip() or res.stderr.strip()[:120]


def hit(q, fold):
    return not search(q, fold).startswith("0 |")


def colloquial(name):
    """The spelling an Egyptian user actually types: bare alef, ha, ya."""
    for a in ("\u0623", "\u0625", "\u0622", "\u0671"):
        name = name.replace(a, "\u0627")
    return name.replace("\u0629", "\u0647").replace("\u0649", "\u064A")


def name_of(record_id):
    for r in RECORDS:
        if r["id"] == record_id:
            return r["ar"]
    return None


def reachable(pairs):
    """How many answerable pairs can be found by typing the record name the common way."""
    before = after = total = 0
    for p in pairs:
        rid = p.get("gold") or p.get("id")
        if not rid:
            continue
        name = name_of(rid)
        if not name:
            continue
        total += 1
        q = colloquial(name)
        before += hit(q, False)
        after += hit(q, True)
    return before, after, total


if __name__ == "__main__":
    build_indexes()
    print(f"{'query':26} {'before':22} after")
    rows = []
    for label, q in CASES:
        b, a = search(q, False), search(q, True)
        rows.append((label, b, a))
        print(f"{label:26} {b:22} {a}")

    print("\ncount | matched record")
    print("\nrecord names reachable when typed the common way:")
    b24, a24, t24 = reachable(RECORDS)
    print(f"  all {t24} records      before folding {b24}/{t24}   after folding {a24}/{t24}")
    bh, ah, th = reachable(HOLDOUT)
    print(f"  held-out set ({th})   before folding {bh}/{th}   after folding {ah}/{th}")

    print("\nFolding fixes the orthography. The last row above is the next bug: FTS5 ANDs every")
    print("token, so a raw question still misses. The agent narrows the question itself, which")
    print("is why end-to-end accuracy moved; the index alone is not enough.")

    # The demo is also the check: these are the numbers the post quotes.
    problems = []
    if rows[0][1].startswith("0 |") is False:
        problems.append("the colloquial entity should miss before folding")
    if not rows[0][2].startswith("1 |"):
        problems.append("the colloquial entity should hit after folding")
    if not rows[1][1].startswith("1 |") or not rows[1][2].startswith("1 |"):
        problems.append("the canonical entity should hit in both arms")
    if not rows[2][1].startswith("0 |") or not rows[2][2].startswith("0 |"):
        problems.append("a raw question should still miss after folding")
    if (b24, a24) != (7, 24):
        problems.append(f"reachability moved: {b24}/{a24}")
    if ah != th:
        problems.append(f"the held-out names are not all reachable after folding: {ah}/{th}")
    if problems:
        print("\nCHECK FAILED:")
        for p in problems:
            print("  -", p)
        raise SystemExit(1)
    print("\nall checks passed.")
