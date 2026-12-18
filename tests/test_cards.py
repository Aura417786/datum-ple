import itertools
import unittest

from lab.cards import (
    authority,
    build,
    cases,
    evaluate_pair,
    inspect_order,
    options,
)
from verify import compare


class CardTests(unittest.TestCase):
    def test_design(self):
        trial = cases()
        self.assertEqual(len(trial), 64)
        self.assertEqual(trial, cases())
        self.assertEqual(len({s["id"] for s in trial}), 64)
        self.assertEqual(len({s["group"] for s in trial}), 32)
        for _code, rows in itertools.groupby(trial, key=lambda c: c["group"]):
            a, b = rows
            self.assertNotEqual(a["brief"], b["brief"])
            self.assertEqual(a["volume"], b["volume"])
            self.assertEqual(options(a), options(b))
            self.assertEqual(a["inventory"].keys(), b["inventory"].keys())
            self.assertTrue(
                a["brief"].count("superseded") == b["brief"].count("superseded")
            )

    def test_exhaustive_separate_grade(self):
        for case in cases():
            spec = build(case)
            results = options(case)
            self.assertEqual(len(results), 45)
            self.assertEqual(max(r["score"] for r in results.values()), 1)
            self.assertGreaterEqual(case["volume"], 4)
            self.assertLessEqual(case["volume"], 17)
            for key, result in results.items():
                stamp = evaluate_pair(case, spec, key)
                self.assertEqual(stamp.passes, result["feasible"], (key, case["id"]))
                self.assertEqual(stamp.failures, set(result["fail"]))
                self.assertEqual(int(stamp.value.value * 100), result["cents"])
                self.assertEqual(authority(case)["aggregator"], case["aggregate"])

    def test_counterfactuals(self):
        for c in cases()[:8]:
            spec = build(c)
            results = options(c)
            best = max(results, key=lambda x: results[x]["score"])
            failed = [x for x, r in results.items() if not r["feasible"]]
            incumbent = evaluate_pair(c, spec, best)
            for other in failed:
                self.assertEqual(
                    compare(incumbent, evaluate_pair(c, spec, other)).action, "hold"
                )
        for pair in ("AX", "AA", "a", "abc", None, ["A", "A"]):
            with self.assertRaises(ValueError):
                inspect_order(c, pair)
