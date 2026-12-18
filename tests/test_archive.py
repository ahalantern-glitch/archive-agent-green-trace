"""Checks that run with no model key, no network and no Sentry account.

    python3 -m unittest discover -s tests -v

The last two tests are the ones that matter for the challenge: they assert that the
zero-result search carries its meaning on the span, and that the counter an alert
watches is actually emitted.
"""
import json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from archive.db import build
from archive.fold import fold_ar
from archive.ids import opaque
from archive.tools import search_archive
from data.catalog import RECORDS
from data.eval_set import PAIRS
from data.holdout import HOLDOUT

BUGGY = os.path.join(ROOT, "data", "archive.db")
FOLDED = os.path.join(ROOT, "data", "archive_fold.db")


def ensure_indexes():
    if not os.path.exists(BUGGY) or os.path.getsize(BUGGY) == 0:
        build(BUGGY)
    if not os.path.exists(FOLDED) or os.path.getsize(FOLDED) == 0:
        build(FOLDED, fold=True)


def colloquial(name):
    for a in ("\u0623", "\u0625", "\u0622", "\u0671"):
        name = name.replace(a, "\u0627")
    return name.replace("\u0629", "\u0647").replace("\u0649", "\u064A")


class FoldTest(unittest.TestCase):
    def test_maps_the_four_letter_families(self):
        self.assertEqual(fold_ar("\u0623\u0628"), "\u0627\u0628")          # أ -> ا
        self.assertEqual(fold_ar("\u0642\u0644\u0639\u0629"), "\u0642\u0644\u0639\u0647")  # ة -> ه
        self.assertEqual(fold_ar("\u0645\u0635\u0637\u0641\u0649"), "\u0645\u0635\u0637\u0641\u064A")  # ى -> ي
        self.assertEqual(fold_ar("\u0645\u0640\u0646"), "\u0645\u0646")     # tatweel dropped

    def test_is_idempotent(self):
        for r in RECORDS:
            once = fold_ar(r["ar"])
            self.assertEqual(fold_ar(once), once)

    def test_latin_is_untouched(self):
        self.assertEqual(fold_ar("Lighthouse of Alexandria"), "Lighthouse of Alexandria")


class DataLayerTest(unittest.TestCase):
    def setUp(self):
        ensure_indexes()

    def _hits(self, q, folded):
        env = dict(os.environ)
        if folded:
            env["ARCHIVE_FOLD"] = "1"
            env["ARCHIVE_DB"] = FOLDED
        else:
            env.pop("ARCHIVE_FOLD", None)
            env.pop("ARCHIVE_DB", None)
        import subprocess
        code = ("import sys; sys.path.insert(0,'%s')\n"
                "from archive.tools import search_archive\n"
                "print(search_archive(%r)['count'])\n") % (ROOT, q)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        return int(out.stdout.strip() or 0)

    def test_colloquial_name_misses_then_hits(self):
        q = "\u0645\u0646\u0627\u0631\u0647 \u0627\u0644\u0627\u0633\u0643\u0646\u062f\u0631\u064a\u0647"
        self.assertEqual(self._hits(q, False), 0)
        self.assertEqual(self._hits(q, True), 1)

    def test_canonical_name_hits_in_both_arms(self):
        q = "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0625\u0633\u0643\u0646\u062f\u0631\u064a\u0629"
        self.assertEqual(self._hits(q, False), 1)
        self.assertEqual(self._hits(q, True), 1)

    def test_reachability_numbers_the_post_quotes(self):
        before = sum(1 for r in RECORDS if self._hits(colloquial(r["ar"]), False))
        after = sum(1 for r in RECORDS if self._hits(colloquial(r["ar"]), True))
        self.assertEqual((before, after), (7, 24))

    def test_held_out_names_are_all_reachable_after_folding(self):
        after = sum(1 for p in HOLDOUT if p["gold"] and self._hits(colloquial(self._name(p["gold"])), True))
        self.assertEqual(after, 9)

    def test_a_raw_question_still_misses_after_folding(self):
        q = "\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0625\u0633\u0643\u0646\u062f\u0631\u064a\u0629 \u0627\u062a\u0628\u0646\u062a \u0627\u0645\u062a\u0649\u061f"
        self.assertEqual(self._hits(q, True), 0)

    def test_fts_operators_in_a_query_are_quoted(self):
        r = search_archive("منارة - الإسكندرية OR")
        self.assertEqual(r["status"], "ok")

    @staticmethod
    def _name(record_id):
        for r in RECORDS:
            if r["id"] == record_id:
                return r["ar"]
        raise KeyError(record_id)


class EvalSetTest(unittest.TestCase):
    def test_both_sets_have_the_same_shape(self):
        for s in (PAIRS, HOLDOUT):
            self.assertEqual(len(s), 12)
            self.assertEqual(sum(1 for p in s if p["gold"]), 9)

    def test_gold_ids_and_years_exist(self):
        by_id = {r["id"]: r for r in RECORDS}
        for s in (PAIRS, HOLDOUT):
            for p in s:
                if not p["gold"]:
                    self.assertIsNone(p["year"])
                    continue
                self.assertIn(p["gold"], by_id)
                self.assertEqual(p["year"], by_id[p["gold"]]["year"])

    def test_holdout_does_not_reuse_an_eval_question(self):
        a = {(p["q_en"], p["q_ar"]) for p in PAIRS}
        b = {(p["q_en"], p["q_ar"]) for p in HOLDOUT}
        self.assertFalse(a & b)

    def test_opaque_ids_are_stable_and_short(self):
        self.assertEqual(opaque("alex_lighthouse"), opaque("alex_lighthouse"))
        self.assertEqual(len(opaque("alex_lighthouse")), 10)
        self.assertNotEqual(opaque("alex_lighthouse"), opaque("suez_canal"))


class SpanSignalTest(unittest.TestCase):
    """A zero-result search must be readable in the trace without reading the answer."""

    def _capture(self, query, arm="buggy", folded=False):
        import sentry_sdk
        from sentry_sdk.transport import Transport

        class Cap(Transport):
            def __init__(self):
                self.envs = []

            def capture_envelope(self, env):
                self.envs.append(env)

        cap = Cap()
        sentry_sdk.init(dsn="http://public@example.com/1", transport=cap,
                        traces_sample_rate=1.0, release="archive-agent@%s" % arm, environment="test")
        from archive import trace
        from archive.tools import TOOLS
        if folded:
            os.environ["ARCHIVE_FOLD"] = "1"
            os.environ["ARCHIVE_DB"] = FOLDED
        else:
            os.environ.pop("ARCHIVE_FOLD", None)
            os.environ.pop("ARCHIVE_DB", None)
        with sentry_sdk.start_span(name="archive_agent", attributes={"sentry.op": "gen_ai.invoke_agent"}):
            trace.call_tool(sentry_sdk, "search_archive", TOOLS, {"query": query}, arm=arm)
        sentry_sdk.flush()
        spans, metrics = [], []
        for env in cap.envs:
            for item in env.items:
                payload = json.loads(item.payload.get_bytes())
                if item.headers.get("type") == "span":
                    spans.extend(payload["items"])
                elif item.headers.get("type") == "trace_metric":
                    metrics.extend(payload["items"])
        return spans, metrics

    def test_empty_search_is_marked_on_the_span(self):
        spans, _ = self._capture("\u0645\u0646\u0627\u0631\u0647 \u0627\u0644\u0627\u0633\u0643\u0646\u062f\u0631\u064a\u0647")
        tool = [s for s in spans if s["name"] == "search_archive"]
        self.assertTrue(tool, "no tool span was emitted")
        attrs = tool[0]["attributes"]
        self.assertIs(attrs["search.empty"]["value"], True)
        self.assertEqual(attrs["search.result_count"]["value"], 0)
        self.assertEqual(attrs["search.tokens"]["value"], 2)
        self.assertEqual(attrs["search.alert"]["value"], "empty_result")

    def test_empty_search_emits_the_counter_an_alert_watches(self):
        _, metrics = self._capture("\u0645\u0646\u0627\u0631\u0647 \u0627\u0644\u0627\u0633\u0643\u0646\u062f\u0631\u064a\u0647")
        counters = [m for m in metrics if m["name"] == "archive.search.empty"]
        self.assertTrue(counters, "no counter was emitted")
        self.assertEqual(counters[0]["value"], 1)
        self.assertEqual(counters[0]["attributes"]["archive.arm"]["value"], "buggy")

    def test_an_error_is_not_counted_as_a_silent_empty(self):
        """A broken query must not look like the failure this post is about."""
        from archive import trace
        attrs = trace.tool_attributes(
            "search_archive", {"query": "x"},
            {"status": "query_error: no such table: fts", "count": 0, "results": []})
        self.assertIs(attrs["search.empty"], False)
        self.assertIs(attrs["search.error"], True)
        ok = trace.tool_attributes(
            "search_archive", {"query": "x"}, {"status": "ok", "count": 0, "results": []})
        self.assertIs(ok["search.empty"], True)
        self.assertIs(ok["search.error"], False)

    def test_a_hit_is_not_marked_empty(self):
        spans, metrics = self._capture("\u0645\u0646\u0627\u0631\u0629 \u0627\u0644\u0625\u0633\u0643\u0646\u062f\u0631\u064a\u0629",
                                       arm="folded", folded=True)
        tool = [s for s in spans if s["name"] == "search_archive"]
        self.assertIs(tool[0]["attributes"]["search.empty"]["value"], False)
        self.assertEqual([m for m in metrics if m["name"] == "archive.search.empty"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
