"""One-command demo of the Arabic search gap.

    python3 demo.py

Two things, both at the data layer, no model call and no Sentry needed:

1. the same record name written two ways, before and after folding
2. the case folding does NOT fix: a raw natural-language question, because
   FTS5 ANDs every token
"""
import os, subprocess, sys

CASES = [
    ("entity, colloquial", "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0627\u0633\u0643\u0646\u062f\u0631\u064a\u0647"),
    ("entity, canonical", "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0625\u0633\u0643\u0646\u062f\u0631\u064a\u0629"),
    ("full question, canonical", "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0625\u0633\u0643\u0646\u062f\u0631\u064a\u0629 \u0627\u062a\u0628\u0646\u062a \u0627\u0645\u062a\u0649\u061f"),
]

def search(q, fold):
    env = dict(os.environ)
    if fold:
        env["ARCHIVE_FOLD"] = "1"
        env["ARCHIVE_DB"] = "data/archive_fold.db"
    else:
        env.pop("ARCHIVE_FOLD", None)
        env.pop("ARCHIVE_DB", None)
    code = ("import sys; sys.path.insert(0,'.')\n"
            "from archive.tools import search_archive\n"
            f"r=search_archive({q!r})\n"
            "print(r['count'], '|', r['results'][0]['name_ar'] if r['results'] else '-')\n")
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    return res.stdout.strip() or res.stderr.strip()[:120]

if __name__ == "__main__":
    print(f"{'query':26} {'before':22} after")
    for label, q in CASES:
        print(f"{label:26} {search(q, False):22} {search(q, True)}")
    print("\ncount | matched record")
    print("Folding fixes the orthography. The last row is the next bug: FTS5 ANDs every token,")
    print("so a raw question still misses. The agent narrows the question itself, which is why")
    print("end-to-end accuracy moved; the index alone is not enough.")
