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

## Layout

- `archive/` — db build, tools, instrumented agent loop
- `data/` — catalog (24 records) and eval set (12 questions: 9 answerable, 3 negatives)
- `run_eval.py` — scores final answers, not spans
- `CONTRACT.md` — behavioural contract and the pre-registered gate, written before scoring

## Run it

```bash
python3 archive/db.py                      # build the index (buggy arm)
ARCHIVE_FOLD=1 python3 archive/agent.py --q "منارة الاسكندريه اتبنت امتى؟" --lang ar
```

Set `SENTRY_DSN` in the environment to send spans. Without it the agent runs untraced.
