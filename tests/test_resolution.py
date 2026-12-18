"""Regression tests for a price or clearance on the wrong side of an inclusive limit."""

import unittest
from decimal import Decimal

from bundle import Files, FormatError, parse_json
from measure import MeasureError, prove


class Resolution(unittest.TestCase):
    def test_near_boundary(self):
        for suffix, body, pointer in [
            ("json", b'{"a":0.29999999999999999999999999}', "f#/a"),
            ("jsonl", b'{"a":0.29999999999999999999999999}\n', "f#/0/a"),
            ("csv", b"a\n0.29999999999999999999999999\n", "f#/0/a"),
        ]:
            with self.subTest(suffix=suffix):
                f = Files({"f": "/app/r." + suffix}, {"f": body})
                self.assertFalse(prove(f'V("{pointer}","m") >= Q(300,"mm")', f.fetch))

    def test_too_small_and_too_large(self):
        for raw in [b'{"u":1e-900}', b'{"u":1e900}']:
            with self.assertRaises((MeasureError, FormatError)):
                f = Files({"f": "/app/x.json"}, {"f": raw})
                prove('V("f#/u") == 0', f.fetch)

    def test_transport_keeps_default_json(self):
        self.assertIs(type(parse_json("0.83")), float)
        self.assertIs(
            type(Files({"f": "/app/data.json"}, {"f": b'{"v":0.83}'}).fetch("f#/v")),
            Decimal,
        )

    def test_no_silent_normalization_on_records(self):
        raw = b'{"u":0.2999999999999999999999999999999999999999999999999999999999999999999}'
        f = Files({"f": "/app/x.json"}, {"f": raw})
        self.assertFalse(prove('V("f#/u","m") >= Q(300,"mm")', f.fetch))
