"""Negative tests for the local comparison, independent of the agents."""

import copy
import unittest

from lab.conclusions import checked, describe, failure

from lab.panel import emit, fingerprint
from lab.report import paired


def fake():
    return dict(
        model="qwen",
        arm="short",
        protocol=fingerprint(emit()),
        kit=True,
        sources={"harness.py": "a" * 64},
        runs=[
            dict(
                case=k,
                frames={"done": 1},
                grade={
                    k: True for k in ("ok", "intact", "targets", "content", "opened")
                },
                actions=[],
                elapsed=1.02,
                input=20,
                output=3,
                cache=12,
            )
            for k in emit()["protocol"]["order"]
        ],
    )


class Records(unittest.TestCase):
    def test_corrupt_ledgers(self):
        for change in (
            "reordered",
            "missing",
            "wrong_cost",
            "false_frame",
            "source",
            "negative",
            "nan",
            "extra",
        ):
            d = fake()
            a = d["runs"][0]
            x = fingerprint(d["sources"])
            if change == "reordered":
                d["runs"].reverse()
            if change == "missing":
                d["runs"].pop()
            if change == "wrong_cost":
                a["cache"] = 21
            if change == "false_frame":
                a["frames"]["error"] = 1
            if change == "source":
                d["sources"]["harness.py"] = "c" * 64
            if change == "negative":
                a["input"] = -20
            if change == "nan":
                a["elapsed"] = float("nan")
            if change == "extra":
                a["grade"]["opened"] = 1
            with self.subTest(change=change), self.assertRaises(ValueError):
                checked(d, "qwen", "short", x)

    def test_exact_pairs(self):
        d = fake()
        a = checked(d, "qwen", "short", fingerprint(d["sources"]))
        b = copy.deepcopy(a)
        b[0]["grade"].update(ok=False, content=False)
        b[8]["grade"].update(ok=False, targets=False, content=False)
        b[25]["grade"].update(ok=False, opened=False)
        b[28]["grade"].update(ok=False, intact=False)
        b[-1]["grade"]["ok"] = False
        b[-1]["frames"]["done"] = 0
        self.assertEqual(
            [failure(b[k]) for k in (0, 8, 25, 28, 31)],
            ["reply", "file set", "unread", "modified", "protocol"],
        )
        m = describe(b)
        self.assertEqual(m["passed"], 27)
        self.assertEqual(m["uncached"], 256)
        self.assertEqual(m["blocks"]["references"], 5)
        self.assertEqual(m["first_failure"]["file set"], 1)
        self.assertEqual(paired(b, a)["exact_sign_two_sided"], 0.0625)
        self.assertEqual(paired(a, a)["exact_sign_two_sided"], 1.0)
