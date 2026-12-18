import os
import json, os, pathlib, sys
from openai import OpenAI
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from archive.tools import TOOLS, TOOL_SPECS, SYSTEM
from archive import score, trace

MODEL = "gemini-3.5-flash-lite"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DSN = os.environ.get("SENTRY_DSN", "")
ENVIRONMENT = os.environ.get("ARCHIVE_ENV", "eval")

def _client():
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        path = pathlib.Path(os.environ.get("GEMINI_KEY_PATH", "~/.config/archive-agent/gemini.key")).expanduser()
        if path.exists():
            key = path.read_text().strip()
    if not key:
        raise SystemExit("No model key. Set GEMINI_API_KEY (or GEMINI_KEY_PATH) to run the agent. "
                         "The data-layer demo needs no key: python3 demo.py")
    return OpenAI(api_key=key, base_url=BASE_URL, max_retries=0)

class RateLimited(Exception):
    """Provider quota exhausted after our own retries. Not an application bug."""


def _chat(client, messages, tries=6):
    """One model call, with our own backoff.

    The OpenAI SDK retries 429s internally by default, which stacks on top of any
    retry loop here and hides how many attempts actually happened. The client is
    created with max_retries=0 so this loop is the only retry, it honours the
    Retry-After header when the provider sends one, and it raises a typed
    RateLimited instead of letting a vendor quota error escape as a crash.
    """
    import time as _t, random
    for i in range(tries):
        try:
            return client.chat.completions.create(model=MODEL, messages=messages, tools=TOOL_SPECS,
                                                  tool_choice="auto", temperature=0, max_tokens=600)
        except Exception as e:
            if "429" not in str(e) and type(e).__name__ != "RateLimitError":
                raise
            if i == tries - 1:
                raise RateLimited(str(e)[:300]) from e
            wait = 0.0
            resp = getattr(e, "response", None)
            if resp is not None:
                try:
                    wait = float(resp.headers.get("retry-after") or 0)
                except (TypeError, ValueError):
                    wait = 0.0
            if wait <= 0:
                wait = min(2 ** i, 20)
            _t.sleep(wait + random.uniform(0, 0.75))

def init_sentry(enabled=True, arm="buggy"):
    if not enabled or not DSN: return None
    import sentry_sdk
    sentry_sdk.init(dsn=DSN, traces_sample_rate=1.0, environment=ENVIRONMENT,
                    release="archive-agent@%s" % arm,
                    data_collection={"gen_ai": {"inputs": True, "outputs": True}},
                    # The OpenAI integration reports every provider 429 as an error event even
                    # when our code handles it, which pages someone for a vendor quota limit.
                    # Quota is recorded on the span as app.rate_limited instead.
                    ignore_errors=["RateLimitError"],
                    debug=(os.environ.get("SENTRY_DEBUG") == "1"))
    return sentry_sdk

def _span(sd, op, name):
    if not sd: return trace._Null()
    return sd.start_span(name=name, attributes={"sentry.op": op})

def run_question(question, lang, pair_id, run_idx, arm="buggy", enabled=True, max_turns=8,
                 verbose=False, pair=None):
    sd = init_sentry(enabled, arm)
    conv_id = f"{pair_id}-{lang}-r{run_idx}"
    if sd:
        import sentry_sdk.ai as sai
        sai.set_conversation_id(conv_id)
    client = _client()
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
    calls, answer, in_tok, out_tok = [], "", 0, 0
    rate_limited = False
    ctx = _span(sd, "gen_ai.invoke_agent", "archive_agent")
    with ctx as agent_span:
        if sd:
            agent_span.set_attribute("app.pair", pair_id); agent_span.set_attribute("app.lang", lang)
            agent_span.set_attribute("app.arm", arm); agent_span.set_attribute("gen_ai.conversation.id", conv_id)
        for turn in range(max_turns):
            cctx = _span(sd, "gen_ai.chat", MODEL)
            with cctx as cs:
                try:
                    r = _chat(client, messages)
                except RateLimited as rl:
                    rate_limited = True
                    if sd:
                        cs.set_attribute("app.rate_limited", True)
                        cs.set_attribute("app.rate_limited.reason", str(rl)[:200])
                if rate_limited:
                    pass
                elif r.usage:
                    in_tok += r.usage.prompt_tokens; out_tok += r.usage.completion_tokens
                if sd and not rate_limited and r.usage:
                    cs.set_attribute("gen_ai.request.model", MODEL)
                    cs.set_attribute("gen_ai.usage.input_tokens", r.usage.prompt_tokens)
                    cs.set_attribute("gen_ai.usage.output_tokens", r.usage.completion_tokens)
                    cs.set_attribute("app.turn", turn)
            if rate_limited:
                # Vendor quota is not an application error: record it on the span, do not
                # raise, and do not send an error event that pages someone.
                break
            msg = r.choices[0].message
            messages.append(msg.model_dump(exclude_none=True))
            if not msg.tool_calls:
                answer = msg.content or ""
                break
            for tc in msg.tool_calls:
                name = tc.function.name
                try: args = json.loads(tc.function.arguments or "{}")
                except Exception: args = {}
                out = trace.call_tool(sd, name, TOOLS, args, arm=arm)
                calls.append({"tool": name, "args": args,
                              "count": (out.get("count") if isinstance(out, dict) else None),
                              "status": (out.get("status") if isinstance(out, dict) else None),
                              "records": [x.get("id") for x in (out.get("results") or [])] if isinstance(out, dict) else [],
                              "verified": (out.get("record_id") if isinstance(out, dict) and out.get("verified") else None)})
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps(out, ensure_ascii=False)})
                if verbose:
                    print(f"    tool {name} {args} -> count={calls[-1]['count']} status={calls[-1]['status']}")
        if sd:
            agent_span.set_attribute("app.tool_calls", len(calls))
            agent_span.set_attribute("app.input_tokens", in_tok); agent_span.set_attribute("app.output_tokens", out_tok)
            # What the tools actually handed over, decided from the tool outputs alone.
            seen = [i for c in calls for i in (c.get("records") or [])]
            seen += [c.get("verified") for c in calls if c.get("verified")]
            seen = [i for i in seen if i]
            searches = [c for c in calls if c["tool"] == "search_archive"]
            agent_span.set_attribute("eval.grounded", score.grounded(answer, seen))
            agent_span.set_attribute("eval.records_seen", len(set(seen)))
            agent_span.set_attribute("eval.empty_searches", sum(1 for c in searches if not c["count"]))
            agent_span.set_attribute("eval.first_search_empty", bool(searches and not searches[0]["count"]))
            agent_span.set_attribute("eval.answer_chars", len(answer))
            if pair is not None and not rate_limited:
                agent_span.set_attribute("eval.outcome", score.label(answer, pair, seen))
            if not score.grounded(answer, seen):
                trace.count_ungrounded(arm, lang)
    if sd: sd.flush(timeout=10)
    return {"pair": pair_id, "lang": lang, "run": run_idx, "arm": arm, "question": question,
            "rate_limited": rate_limited,
            "answer": answer, "calls": calls, "input_tokens": in_tok, "output_tokens": out_tok,
            "conv_id": conv_id}

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("--q", required=True); ap.add_argument("--lang", default="en")
    ap.add_argument("--pair", default="adhoc"); ap.add_argument("--run", type=int, default=1)
    ap.add_argument("--no-sentry", action="store_true")
    a = ap.parse_args()
    arm = "folded" if os.environ.get("ARCHIVE_FOLD") == "1" else "buggy"
    out = run_question(a.q, a.lang, a.pair, a.run, arm=arm, enabled=not a.no_sentry, verbose=True)
    print(json.dumps(out, ensure_ascii=False, indent=1))
