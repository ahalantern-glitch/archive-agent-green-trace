# Sentry said 0 issues. My agent told Arabic users there was no record.

I built a small archive agent, wired it into Sentry Agent Tracing, and let it run a fixed set of questions in two languages. Every span came back green. One language got the right answers and the other one was told, politely, that the archive had nothing.

This post is about that gap: how the traces looked, what they hid, and the four-line fix that closed it.

## What the agent does

It answers history questions over a small local archive of 24 records (an invented catalog, so nothing here is a real heritage dataset). It has three tools:

- `search_archive(query)` — full-text search over SQLite FTS5.
- `normalize_and_expand_query(query)` — returns spelling variants for a second attempt.
- `verify_primary_record(id)` — fetches a record by id to confirm it exists.

The model is `gemini-3.5-flash-lite` on a free tier, called through the OpenAI-compatible endpoint. Sentry's Agents dashboard estimates the whole 24 hours of runs at **$0.0772**; the free tier made the actual bill zero.

## How it is traced

Sentry's Python SDK (v3) gets us three span types per run, all under one `gen_ai.invoke_agent` span:

```python
def _span(sd, op, name):
    return sd.start_span(name=name, attributes={"sentry.op": op})

with _span(sd, "gen_ai.invoke_agent", "archive_agent") as agent_span:
    agent_span.set_attribute("gen_ai.conversation.id", conv_id)
    ...
    with _span(sd, "gen_ai.chat", MODEL) as cs:
        r = _chat(client, messages)
        cs.set_attribute("gen_ai.usage.input_tokens", r.usage.prompt_tokens)
        cs.set_attribute("gen_ai.usage.output_tokens", r.usage.completion_tokens)
    ...
    with _span(sd, "gen_ai.execute_tool", name) as ts:
        out = TOOLS[name](**args)
        ts.set_attribute("gen_ai.tool.name", name)
        ts.set_attribute("tool.result_count", out.get("count", 0))
```

Model calls, tool calls and token usage all land in Sentry. That is the requirement, and it works.

## What the traces showed

![Sentry traces list for the archive agent project, 33 spans in the last hour](https://media2.dev.to/dynamic/image/width=900,fit=scale-down/https%3A%2F%2Fcdn.jsdelivr.net%2Fgh%2Fahalantern-glitch%2Farchive-agent-green-trace%40main%2Fimages%2Fscreenshot-traces.png)

A typical run: **33 spans, root duration 4.5s, Issues: 0.**

![Trace waterfall for one archive_agent run: gen_ai.invoke_agent root with chat and tool spans, 33 spans, 0 issues](https://media2.dev.to/dynamic/image/width=900,fit=scale-down/https%3A%2F%2Fcdn.jsdelivr.net%2Fgh%2Fahalantern-glitch%2Farchive-agent-green-trace%40main%2Fimages%2Fscreenshot-trace-waterfall.png)

The waterfall reads exactly how you want it to read. `chat gemini-3.5-flash-lite` takes 534–1,470ms, `search_archive` takes **0.56ms**, `normalize_and_expand_query` takes 0.22ms, the HTTP span to the model is green, no errors anywhere.

Latency and tokens, measured over 52 scored runs:

| Arm | Median run | Median input tokens | Median output tokens | Median tool calls |
| --- | --- | --- | --- | --- |
| English | 2.0s | 1,408 | 77 | 2 |
| Arabic | 3.3s | 2,482 | 118 | 4 |

Over the whole session: **987 spans, 0 of them marked failed**, 40 agent runs, 143 tool calls (89 `search_archive`, 28 `normalize_and_expand_query`, 26 `verify_primary_record`).

Everything a dashboard shows you is healthy. And in Arabic, roughly half of those runs ended with the user being told the archive had no record.

## What went wrong

I asked the same 12 questions in English and in Arabic. Nine have an answer in the archive, three do not (negatives, to check the agent does not invent records). Then I scored the final answer, not the spans.

Arabic, 25 answerable runs: **12 wrong (48%)**, and **20 of 25 (80%)** had an empty first search.
English, 18 answerable runs on the same questions: **0 wrong**, 1 empty first search (6%).

The three pairs that failed every single time in Arabic were:

- `منارة الاسكندريه اتبنت امتى؟` (When was the Lighthouse of Alexandria built?)
- `معبد الاقصر اتبنى في عهد مين؟` (Under whom was Luxor Temple built?)
- `مسجد ابراهيم باشا اتبنى امتى؟` (When was the Ibrahim Pasha Mosque built?)

In English those same three questions hit the index on the first search and the model never even needed `normalize_and_expand_query`.

The cause is one line of SQLite configuration. FTS5's default `unicode61` tokenizer does not fold Arabic letters that carry the same sound:

| Written canonically | Written the common Egyptian way | Same word? |
| --- | --- | --- |
| الإسكندرية | الاسكندريه | yes, to a human |
| الأقصر | الاقصر | yes |
| قلعة | قلعه | yes |
| مصطفى | مصطفي | yes |

To `unicode61` those are different tokens: `أ` is not `ا`, `ة` is not `ه`, `ى` is not `ي`. The index was built from canonical text and the users type the bare forms. So the search returns zero, the agent tries a few variants, and often gives up.

The important part for this post is that **the failure is invisible in the trace**. A zero-result search is a successful tool call. It has a status, a duration, and no exception. `search_archive` at 0.56ms is not a slow query or a broken call, it is a query that answered correctly and found nothing.

It is also cheap. Wrong Arabic runs used a median of 2,079 input tokens; correct ones used 3,175. The broken runs are the *cheap* ones, so a cost dashboard points away from the problem too.

## A detour: my own metrics lied first

Before I trusted any of those numbers, the harness scored four Arabic runs as correct that were not.

The records had human-readable ids (`azhar_mosque`, `suez_canal`). The model's first search returned nothing, so it guessed an id from the question, called `verify_primary_record("azhar_mosque")`, got a hit, and answered. My scorer only checked "did the answer contain the right record id", so a guess counted as a correct answer.

Two fixes: opaque ids (`rec-1b3d2b`), so there is nothing to guess, and a scorer that only counts an answer as correct when the id came from a search result. Every number in this post is from after those two changes. I also found my first English run was invalid because the FTS query was not quoted, so a `-` in a query could change its meaning.

Worth saying plainly: in that first batch I counted 4 of 7 runs as correct when only 2 were. I nearly published 57% for a system that was answering 29%.

## How I fixed it

Fold the orthography on both sides, the index and the query, and keep the display text canonical.

```python
_ALEF = {"\u0623": "\u0627", "\u0625": "\u0627", "\u0622": "\u0627", "\u0671": "\u0627"}

def fold_ar(text):
    s = unicodedata.normalize("NFC", text)
    s = _DIACRITICS.sub("", s.replace("\u0640", ""))   # diacritics + tatweel
    s = "".join(_ALEF.get(ch, ch) for ch in s)          # أ إ آ ٱ -> ا
    s = s.replace("\u0629", "\u0647")                   # ة -> ه
    s = s.replace("\u0649", "\u064A")                   # ى -> ي
    s = s.replace("\u0624", "\u0648").replace("\u0626", "\u064A")  # ؤ -> و, ئ -> ي
    return s
```

The record table keeps the original spelling for display; only the FTS columns and the query are folded. Then rebuild the index:

```python
con.execute("INSERT INTO fts VALUES (?,?,?,?,?)",
            (rec_id, fold_ar(name_ar), fold_ar(sum_ar), fold_ar(name_en), fold_ar(sum_en)))
```

After the fix, in the same agent, same model, same questions:

| Arabic arm | Wrong answers | Empty first search |
| --- | --- | --- |
| Before folding | 12 / 25 (48%) | 20 / 25 (80%) |
| After folding | **0 / 9 (0%)** | **1 / 9 (11%)** |

The remaining empty first search is a question where the model reformulated the query itself and still got there, so it is not a failure.

### What folding does not fix

A raw question still misses. With folding on, `منارة الإسكندرية اتبنت امتى؟` returns zero rows, because FTS5 ANDs every token and `اتبنت` / `امتى` are not in any record. Folding fixed the orthography; it did not fix query shape.

The reason end-to-end accuracy moved anyway is that the agent writes its own search query, usually two or three keywords, instead of passing the question through. Once the letters match, those keywords land. If I wanted the index to answer raw questions I would need OR semantics or a relaxed match with a BM25 re-rank, which is a different change and one I have not measured.

`python3 demo.py` prints both rows, the fixed case and the unfixed one, side by side on purpose:

```
query                      before                 after
entity, colloquial         0 | -                  1 | منارة الإسكندرية
entity, canonical          1 | منارة الإسكندرية   1 | منارة الإسكندرية
full question, canonical   0 | -                  0 | -
```

Folding is a no-op on Latin text, so I expect the English arm to be unaffected. I did not re-measure it on the folded index: the free tier's rate limit ran out before I could, so treat that as expected rather than measured. The one English failure that does remain is a negative: asked about a Spanish consulate record that does not exist, the agent claimed it did (2 of 2 runs). Different bug, same class of problem: the agent is confident when the index is silent.

![Sentry Agents dashboard: estimated cost $0.0772, 40 agent runs, 143 tool calls split across search_archive, normalize_and_expand_query and verify_primary_record](https://media2.dev.to/dynamic/image/width=900,fit=scale-down/https%3A%2F%2Fcdn.jsdelivr.net%2Fgh%2Fahalantern-glitch%2Farchive-agent-green-trace%40main%2Fimages%2Fscreenshot-agents-dashboard.png)

## Sentry also caught me

While wiring the SDK I got the v3 API wrong twice. Both mistakes became issues with exact stack traces:

- `TypeError: start_span() got an unexpected keyword argument 'op'` — the v3 Python SDK takes `name=` and an attributes dict, not the older `op=`/`description=` shape.
- `AttributeError: module 'sentry_sdk' has no attribute 'start_transaction'` — v3 dropped transactions; a root span is the segment now.

I did not have to guess where the code broke. Two issues, two stack traces pointing at `run_question`, five minutes each. That is the least glamorous and most useful thing tracing did for me all week.

## Bonus

**Conversations.** Every run sets `gen_ai.conversation.id`, so the Arabic failures sit next to the English successes for the same question, with per-conversation cost and tool list. Reading them is what made the "empty search, confident answer" pattern obvious; the span table alone looked fine. One caveat on that table: the Errors column is not zero everywhere, and those are free-tier 429 retries, not failed spans. Worth knowing before you read a red number as a broken tool.

**Wasted tokens.** The wrong runs spend fewer tokens, which is the opposite of what a cost dashboard is built to catch. That is the real lesson for me: token and latency panels are built to find expensive failures, and this class of failure is cheap.

**Broken tool calls.** None. Zero failed spans across 987 spans in this post. That is the whole point. A tool that returns `{"status": "ok", "count": 0}` is not broken from Sentry's side, and no amount of span-level error tracking will flag it.

## Takeaways

1. Trace health and answer quality are different measurements. Green spans say the plumbing works, not that the product works.
2. The bilingual differential is the cheapest bug detector I have used. Same code, same model, same questions, one variable changed. If one language is fine and the other is not, the bug is in your data layer, not in your prompt.
3. Token and latency dashboards find expensive failures. Silent zero-result failures are cheap, fast, and green.
4. Score the answer, not the spans. My first harness counted 4 of 7 runs as correct in a batch where only 2 were, because it checked the id in the answer and not where the id came from.

If you are building anything with Arabic, Hebrew, Persian or Urdu text on top of SQLite FTS5, check your tokenizer before you check your prompt. `unicode61` is doing exactly what it says; it is just not doing what you meant.

Code: https://github.com/ahalantern-glitch/archive-agent-green-trace

---

*Built for the Sentry Agent Tracing Challenge. #sentrychallenge*
