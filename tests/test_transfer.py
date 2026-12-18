import csv
import io
import json
from unittest import TestCase

from lab.transfer import CASES, OUT, checks, design, matches


class TransferTests(TestCase):
    def test_oracles(self):
        self.assertEqual(len(CASES), 16)
        self.assertEqual(len(set(design()["order"])), 16)
        for case, (_, answer, wanted) in CASES.items():
            files = {}
            for name, (kind, data) in wanted.items():
                if kind == "csv":
                    buf = io.StringIO()
                    csv.writer(buf).writerows(data)
                    data = buf.getvalue()
                if kind == "json":
                    data = json.dumps(data)
                files[OUT + name] = data.encode()
            self.assertTrue(checks(case, files, answer or "", [])["ok"], case)
            if files:
                self.assertFalse(checks(case, {}, answer or "", [])["ok"])
            else:
                self.assertFalse(checks(case, {}, "It is " + answer, [])["ok"])
            files[OUT + "surplus.txt"] = b"X"
            self.assertFalse(checks(case, files, answer or "", [])["ok"])

    def test_edge_cases(self):
        rule = ["json", {"n": 1}]
        for payload in (
            b'{"n":1.0}',
            b'{"n":true}',
            b'{"n":1,"n":1}',
            b"{",
            b"\xff",
            b'{"n":1,"m":3}',
        ):
            self.assertFalse(matches(payload, rule))
        self.assertTrue(matches(b"3.00\n", ["line", "3.00"]))
        self.assertFalse(matches(b"3.00\n\n", ["line", "3.00"]))
        self.assertFalse(matches(b"hi\n", ["bytes", "hi"]))
        self.assertTrue(matches("£".encode(), ["bytes", "£"]))
