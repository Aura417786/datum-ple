import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import httpx

from lab.analyze import analyze, compare_one
from lab.cards import authority, cases, fingerprint, options
from lab.trial import (
    FORM,
    ORDER,
    audit,
    collect,
    design,
    ordered,
    parse,
    request,
    response,
    seal,
)


def doc(c, pair):
    return {"first": pair[0], "second": pair[1], "cents": options(c)[pair]["cents"]}


class TestStudy(unittest.TestCase):
    def setUp(self):
        self.c = cases()[0]
        truth = options(self.c)
        self.valid = max(truth, key=lambda k: truth[k]["score"])
        self.bad = next(k for k in truth if not truth[k]["feasible"])
        self.worse = next(
            k for k in truth if truth[k]["feasible"] and truth[k]["score"] < 1
        )
        self.fake = {
            "read": {"answer": authority(self.c)},
            **{
                role: {"answer": doc(self.c, key)}
                for role, key in zip(
                    ["first", "price", "bounds", "review", "advised"],
                    [self.worse, self.valid, self.bad, self.bad, self.valid],
                    strict=True,
                )
            },
        }
        for item in self.fake.values():
            item.update(tokens=[800, 19], ms=210)

    def test_last_can_regress(self):
        a = compare_one(self.c, self.fake)
        r = a["selectors"]
        self.assertEqual(r["guard4"]["pair"], self.valid)
        self.assertEqual(r["last4"]["unsafe"], 1)
        self.assertEqual(r["guard4"]["calls"], 5)
        self.assertEqual(r["last4"]["calls"], 4)
        self.assertEqual(r["lastA"]["calls"], 5)
        self.assertEqual(r["solve"]["calls"], 1)
        self.assertEqual(a["counts"]["price_errors"], 0)
        self.assertEqual(a["counts"]["distinct"], 3)

    def test_no_automatic_oracle(self):
        spec = self.fake["read"]["answer"]
        spec["lower"] = 9999
        a = compare_one(self.c, self.fake)
        self.assertEqual(a["selectors"]["guard4"]["withheld"], 1)
        self.assertEqual(a["selectors"]["guard4"]["score"], 0)
        self.assertEqual(a["selectors"]["reference4"]["score"], 1)
        self.assertEqual(a["counts"]["rejects_valid"], self.c["volume"])
        self.fake["read"]["answer"] = None
        for name in ("first", "price", "bounds", "review"):
            self.fake[name]["answer"] = {"first": "B", "second": "B", "cents": 459}
        a = compare_one(self.c, self.fake)
        self.assertEqual(a["selectors"]["solve"]["score"], 0)
        self.assertEqual(a["selectors"]["price4"]["score"], 0)
        self.assertEqual(a["counts"]["blank"], 4)

    def test_feedback_branch(self):
        c = self.c
        a = request("qwen", c, "advised", self.fake)
        b = request("qwen", c, "review", self.fake)
        for fake in (self.fake,):
            fake["review"]["answer"] = None
            fake["advised"]["answer"] = None
        self.assertEqual(a, request("qwen", c, "advised", self.fake))
        self.assertEqual(b, request("qwen", c, "review", self.fake))
        self.assertIn("Fails the checked", a["messages"][1]["content"])
        self.assertNotIn("Fails the checked", b["messages"][1]["content"])
        self.fake["read"]["answer"]["lower"] = 9999
        self.assertNotEqual(a, request("qwen", c, "advised", self.fake))
        self.assertEqual(b, request("qwen", c, "review", self.fake))
        # The client gets the displayed problem even if hidden arrays are removed.
        for role in ("read", "first"):
            self.assertEqual(
                request("qwen", c, role, {}),
                request("qwen", {"brief": c["brief"]}, role, {}),
            )

    def test_bad_and_cutoff(self):
        self.assertIsNone(parse(dict(authority(self.c), lower=True), FORM))
        self.assertIsNone(parse(dict(first="A", second="C", cents=-1), ORDER))
        for why, raw in [("stop", "oops"), ("length", json.dumps(authority(self.c)))]:
            obj = dict(
                choices=[dict(message=dict(content=raw), finish_reason=why)],
                usage=dict(prompt_tokens=80, completion_tokens=3),
            )
            rec = response(obj, request("granite", self.c, "read", {}), 0.41)
            self.assertIsNone(rec["answer"])
            self.assertEqual(rec["tokens"], [80, 3])

    def test_http_resume_and_replay(self):
        panel = ordered(True)
        actual = []

        def handler(req):
            self.assertEqual(req.url.path, "/v1/chat/completions")
            payload = json.loads(req.content)
            c = next(
                c for c in panel if c["brief"] in payload["messages"][1]["content"]
            )
            actual.append(c["id"])
            answer = (
                authority(c)
                if payload["response_format"]["json_schema"]["name"] == "check"
                else doc(c, "AB")
            )
            if len(actual) == 8:
                raise httpx.ReadError("simulated outage")
            return httpx.Response(
                200,
                json=dict(
                    choices=[
                        dict(
                            message=dict(content=json.dumps(answer)),
                            finish_reason="stop",
                        )
                    ],
                    usage=dict(prompt_tokens=740, completion_tokens=13),
                ),
            )

        with (
            tempfile.TemporaryDirectory() as t,
            httpx.Client(
                transport=httpx.MockTransport(handler),
                base_url="http://127.0.0.1:9942",
                trust_env=False,
            ) as client,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            dest = Path(t) / "test.json"
            stamp = seal(Path(t) / "design.json")
            self.assertEqual(stamp, fingerprint(design()))
            with self.assertRaises(httpx.ReadError):
                collect(client, "qwen", dest, stamp, True)
            all_data = collect(client, "qwen", dest, stamp, True)
            self.assertEqual(len(actual), 49)
            data, checks = analyze(all_data, pilot=True, draws=200)
            self.assertEqual(data["arms"]["solve"]["optimal"], 8)
            self.assertEqual(len(checks), 8)
            self.assertEqual(
                data["effects"]["guard4_reference4"]["valid"]["interval"], [0, 0]
            )
            self.assertEqual(
                data["unit_effects"]["guard4"]["valid"]["interval"], [0, 0]
            )
            replay, _ = analyze(
                json.loads(dest.read_text("utf-8")), pilot=True, draws=200
            )
            self.assertEqual(replay, data)
            last = all_data["observations"][panel[-1]["id"]]
            last["advised"]["request"] = "f" * 64
            with self.assertRaises(ValueError):
                audit(panel[-1], "qwen", last)
            with self.assertRaises(ValueError):
                analyze(all_data, pilot=False)
