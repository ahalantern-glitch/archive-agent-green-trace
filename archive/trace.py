"""Trace signals that make a silent zero-result search visible in Sentry.

Everything here is decided in code from what a tool returned, never by the model.
The point is that a search which finds nothing is a *successful* span with a
status, a duration and no exception, so the trace has to carry the meaning:
`search.empty` on the tool span, and a counter you can alert on.
"""
import json

import sentry_sdk

EMPTY_SEARCH = "archive.search.empty"
UNGROUNDED_ANSWER = "archive.answer.ungrounded"


class _Null:
    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False


def tool_attributes(name, args, out):
    """Attributes for one tool call, all derived from the tool's own return value."""
    a = {}
    if not isinstance(out, dict):
        return a
    if name == "search_archive":
        raw = (args.get("query") or "")
        sent = out.get("query") or raw
        a["search.query.raw"] = raw[:200]
        a["search.query.sent"] = sent[:200]
        a["search.query.folded"] = sent != raw
        a["search.tokens"] = len(sent.split())
        count = int(out.get("count") or 0)
        ok = str(out.get("status")) == "ok"
        a["search.result_count"] = count
        # Empty and broken are different: a query that errored is not a silent zero.
        a["search.empty"] = ok and count == 0
        a["search.error"] = not ok
        a["search.status"] = str(out.get("status"))
        hits = out.get("results") or []
        a["search.top_record"] = str(hits[0].get("id")) if hits else ""
    elif name == "normalize_and_expand_query":
        variants = out.get("variants") or []
        a["normalize.variant_count"] = len(variants)
        a["normalize.changed"] = len(variants) > 1
    elif name == "verify_primary_record":
        a["verify.found"] = bool(out.get("verified"))
        a["verify.record_id"] = str(out.get("record_id") or "")
    return a


def call_tool(sd, name, tools, args, arm="unknown"):
    """Run one tool inside its span and record what it returned.

    Returns the tool's output unchanged; the span is the only side effect.
    """
    ctx = sd.start_span(name=name, attributes={"sentry.op": "gen_ai.execute_tool"}) if sd else _Null()
    with ctx as span:
        out = tools[name](**args) if name in tools else {"status": "unknown_tool"}
        if sd and span is not None:
            span.set_attribute("gen_ai.tool.name", name)
            span.set_attribute("app.tool.args", json.dumps(args, ensure_ascii=False)[:400])
            span.set_attribute("tool.result_count", out.get("count", 0) if isinstance(out, dict) else 0)
            span.set_attribute("tool.status", str(out.get("status")) if isinstance(out, dict) else "?")
            for key, value in tool_attributes(name, args, out).items():
                span.set_attribute(key, value)
            if (name == "search_archive" and isinstance(out, dict)
                    and out.get("status") == "ok" and not out.get("count")):
                count_empty_search(span, out, args, arm)
    return out


def count_empty_search(span, out, args, arm):
    """Emit a counter for a search that found nothing.

    This is the signal an alert watches: the span is green, the counter is not.
    """
    try:
        sentry_sdk.metrics.count(
            EMPTY_SEARCH, 1,
            attributes={
                "archive.arm": arm,
                "search.tokens": len((out.get("query") or args.get("query") or "").split()),
                "search.folded": bool((out.get("query") or "") != (args.get("query") or "")),
            },
        )
    except Exception:
        # Tracing must never break the agent.
        pass
    span.set_attribute("search.alert", "empty_result")


def count_ungrounded(arm, lang):
    try:
        sentry_sdk.metrics.count(UNGROUNDED_ANSWER, 1, attributes={"archive.arm": arm, "archive.lang": lang})
    except Exception:
        pass
