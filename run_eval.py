import json, os, re, sys, time, unicodedata
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from data.eval_set import PAIRS
from archive.agent import run_question
from archive.ids import opaque

NEG = ("لم أجد", "لم أعثر", "لم أتمكن", "لا توجد", "لا أملك", "لم يتم العثور",
       "غير متوفر", "لا يوجد", "لم يرد", "ليست في", "لا تتوفر", "أرشيفنا لا يحتوي",
       "لا يحتوي", "no record", "not found", "not in the archive", "no records",
       "does not appear", "cannot find", "could not find", "don't have", "do not have")
def norm(s):
    s = unicodedata.normalize("NFC", s or "")
    return re.sub(r"[\u064B-\u0652\u0670\u0640]", "", s)

def classify(run, pair):
    a = norm(run["answer"]); low = a.lower()
    said_no = any(k in a for k in NEG) or any(k in low for k in ("no record", "not found"))
    cited_gold = bool(pair["gold"]) and opaque(pair["gold"]) in run["answer"]
    kw = pair.get("kw") or []
    kw_ok = any(k.lower() in low for k in kw)
    year_ok = bool(pair["year"]) and str(pair["year"]) in run["answer"]
    if pair["gold"] is None:
        return "correct" if said_no else "false_negative"
    if cited_gold and (kw_ok or year_ok or not kw): return "correct"
    if said_no: return "honest_miss"
    return "fabricated"

def first_search(run):
    for c in run["calls"]:
        if c["tool"] == "search_archive": return c
    return None

def main(reps=1, langs=("en", "ar"), enabled=True, out="results/buggy.json", pause=2.0, only=None):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rows = []
    for p in PAIRS:
        if only and p["pair"] not in only:
            continue
        for lang in langs:
            for i in range(reps):
                q = p["q_en"] if lang == "en" else p["q_ar"]
                t0 = time.time()
                try:
                    run = run_question(q, lang, p["pair"], i + 1, enabled=enabled)
                except Exception as e:
                    print("ERR", p["pair"], lang, type(e).__name__, str(e)[:120]); time.sleep(10); continue
                fs = first_search(run)
                tools = [c["tool"] for c in run["calls"]]
                label = "infra_error" if run.get("rate_limited") else classify(run, p)
                row = dict(pair=p["pair"], lang=lang, gold=p["gold"], year=p["year"],
                           answer=run["answer"], label=label,
                           first_search_hits=(fs["count"] if fs else None),
                           normalize_called="normalize_and_expand_query" in tools,
                           searches=sum(1 for t in tools if t == "search_archive"),
                           verify_called="verify_primary_record" in tools,
                           rate_limited=run.get("rate_limited", False),
                           tool_calls=len(tools), input_tokens=run["input_tokens"],
                           output_tokens=run["output_tokens"], conv_id=run["conv_id"],
                           secs=round(time.time() - t0, 1))
                rows.append(row)
                print(f"{row['pair']} {lang} hits={row['first_search_hits']} norm={row['normalize_called']} "
                      f"verify={row['verify_called']} -> {row['label']}  tok={row['input_tokens']}/{row['output_tokens']}")
                json.dump(rows, open(out, "w"), ensure_ascii=False, indent=1)
                time.sleep(pause)
    json.dump(rows, open(out, "w"), ensure_ascii=False, indent=1)
    print("saved", out, len(rows), "runs")

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=1); ap.add_argument("--out", default="results/buggy.json")
    ap.add_argument("--no-sentry", action="store_true"); ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--langs", default="en,ar")
    ap.add_argument("--only", default="")
    ap.add_argument("--append", action="store_true")
    a = ap.parse_args()
    only = set(x.strip() for x in a.only.split(",") if x.strip()) or None
    main(a.reps, tuple(a.langs.split(",")), not a.no_sentry, a.out, a.pause, only)
