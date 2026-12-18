# archive-agent — the green-trace trap

A small archive agent traced with Sentry Agent Tracing, built to show one class of
failure that traces do not catch: a tool call that succeeds and returns nothing.

The agent answers history questions over a local SQLite FTS5 archive of 24 invented
records. It has three tools: `search_archive`, `normalize_and_expand_query`,
`verify_primary_record`.

## The bug

SQLite FTS5's default `unicode61` tokenizer does not fold Arabic orthography:
`أ`/`ا`, `ة`/`ه`, `ى`/`ي` are different tokens. Index built from canonical text,
users typing the common Egyptian spelling, so the search returns zero results.
The span is green, fast, and error-free. The answer to the user is "no record".

## The fix

`archive/fold.py` folds both the index and the query. The display table keeps the
original spelling.

## Demo and check (no API key, no Sentry account)

```bash
python3 demo.py
```

Builds both indexes on first run and prints, in about two seconds:

- the same record name written two ways, before and after folding
- how many record names are reachable when typed the common way: 7/24 before, 24/24 after
- the same measure on the held-out set of 9 answerable questions: 1/9 before, 9/9 after
- the case folding does **not** fix: a raw natural-language question, because FTS5 ANDs every token

It exits non-zero if any of those numbers move, so it is a check and not only a demo.
Expected output is in `results/demo.log`.

## Tests (no API key, no network)

```bash
python3 -m unittest discover -s tests -v
```

16 tests: the folding rules, the reachability numbers, the held-out set, and — the
two that matter here — that a zero-result search carries `search.empty` and
`search.result_count` on its span, and that the `archive.search.empty` counter an
alert watches is actually emitted. The span and counter tests read the real envelopes
the SDK produces, captured with a stub transport, so they need no DSN and no network.

## Running the agent (needs a model key)

```bash
pip install -r requirements.txt
python3 archive/db.py                          # builds both indexes, unfolded and folded

export GEMINI_API_KEY=...                      # free tier is enough
export SENTRY_DSN=...                          # optional: without it the agent runs untraced

# buggy arm: unfolded index, unfolded query
python3 archive/agent.py --q "منارة الاسكندريه اتبنت امتى؟" --lang ar

# fixed arm: ARCHIVE_FOLD=1 selects the folded index and folds the query
ARCHIVE_FOLD=1 python3 archive/agent.py --q "منارة الاسكندريه اتبنت امتى؟" --lang ar
```

The key can also be a file: set `GEMINI_KEY_PATH` (default `~/.config/archive-agent/gemini.key`).

## Scoring the whole eval set

```bash
python3 run_eval.py --set eval --langs en,ar --out results/buggy.json
ARCHIVE_FOLD=1 python3 run_eval.py --set eval --langs ar --out results/fold.json
ARCHIVE_FOLD=1 python3 run_eval.py --set holdout --langs ar --out results/fold-holdout.json
python3 run_eval.py --summary results/buggy.json
```

`data/eval_set.py` is the set the fix was built against. `data/holdout.py` is a second
set written after the fix, with different phrasing, so the fixed arm is measured on
questions it was not tuned on. `run_eval.py` scores the final answer, not the spans;
the rules it scores against were written before the scored runs and are in `CONTRACT.md`.

## What the trace carries

| Where | Attribute | Decided by |
| --- | --- | --- |
| tool span | `search.query.raw`, `search.query.sent`, `search.query.folded` | the query the agent wrote vs the one the index got |
| tool span | `search.result_count`, `search.empty`, `search.alert` | the tool's return value |
| agent span | `eval.grounded` | whether the id in the answer came out of a tool call this run — no answer key |
| agent span | `eval.empty_searches`, `eval.first_search_empty`, `eval.records_seen` | the tool calls in this run |
| agent span | `eval.outcome` | the eval harness, when a gold pair is passed in |

Two counters go out with every run: `archive.search.empty` (one per empty search) and
`archive.answer.ungrounded` (one per answer with no tool evidence behind it). The
buggy arm and the fixed arm are separate releases (`archive-agent@buggy`,
`archive-agent@folded`), and `ARCHIVE_ENV` sets the environment, so a held-out run can
go to `holdout` and stay out of the eval numbers.

The alert this is built for counts spans, not errors:

```
Dataset: Spans        Visualize: count(spans)        Interval: 1 hour
Where:  span.op is gen_ai.execute_tool
        tags[search.empty,boolean] is true
High threshold: Above 0
```

Custom span attributes are queried as `tags[<name>,<type>]` in this Sentry version, not
as `search.empty:true` — that syntax silently matches nothing, which is a good joke for
a post about silent zeroes. The monitor `Number of spans above 0 over past 1 hour`
(monitor 11322209) is created in the project with exactly that query, and it opened
issue WARA-ARCHIVE-AGENT-4 with an evaluated value of 2 on the first run of this code.

## Layout

- `archive/` — db build, tools, folding, scoring, trace signals, instrumented agent loop
- `data/` — catalog (24 records), eval set (12 questions), held-out set (12 questions)
- `run_eval.py` — scores final answers, not spans; `--summary` prints the post's table
- `CONTRACT.md` — behavioural contract and the pre-registered gate, written before scoring
- `tests/` — 16 checks that run with no key and no network
- `POST.md` — the DEV submission, same text as the published post

Set `SENTRY_DSN` in the environment to send spans. Without it the agent runs untraced.
