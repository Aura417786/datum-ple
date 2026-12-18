from unittest import TestCase

from bundle import Files, FormatError
from verify import Contract, SourceBook, compare

TASK = "Allow at least 120 mm clear. Minimum count of three. Reduce the total material bill."
SHEET = [{"key": "parts", "path": "output/parts.csv"}]
RULES = [
    {
        "id": "length",
        "test": 'Min("parts#/gap","mm") >= Q(120,"mm")',
        "source": "brief",
        "quote": "at least 120 mm clear",
    },
    {
        "id": "count",
        "test": 'Count("parts") >= 3',
        "source": "brief",
        "quote": "Minimum count of three",
    },
]
PRICE = {"goal": "min", "formula": 'Sum("parts#/usd","USD")'}


def run(contract, gaps, price=20):
    payload = "gap,usd\n" + "".join(f"{g},{price}\n" for g in gaps)
    return contract.rate(Files(contract.paths, {"parts": payload.encode()}))


class Gate(TestCase):
    def setUp(self):
        self.book = SourceBook(TASK)
        self.c = Contract.create("/app", self.book, SHEET, RULES, PRICE)

    def test_hard_before_price(self):
        valid = run(self.c, [123, 129, 150], 14)
        attractive = run(self.c, [122, 142, "119.99 mm"], 1)
        cheap = run(self.c, [".12 m", 123, 121], 13)
        self.assertTrue(valid.passes)
        self.assertFalse(attractive.passes)
        self.assertEqual(attractive.failures, {"length"})
        self.assertIn("0.11999", attractive.result()["fail"]["length"])
        self.assertEqual(compare(valid, attractive).action, "hold")
        self.assertEqual(compare(attractive, valid).action, "publish")
        self.assertEqual(compare(valid, cheap).action, "publish")
        self.assertEqual(compare(cheap, valid, "more attractive cover").action, "hold")
        self.assertEqual(compare(cheap, cheap).action, "unchanged")

    def test_hold_partial(self):
        a = run(self.c, [140, 160])
        b = run(self.c, [0, 1, 2])
        self.assertEqual(compare(None, a).action, "hold")
        self.assertEqual(compare(a, b).action, "hold")
        self.assertIn("count", a.result()["fail"])

    def test_ambiguous_amount_or_path(self):
        a = run(self.c, [140, 160, 180])
        foreign = run(self.c, ["128 V", 160, 180])
        price = run(self.c, [140, 160, 180], "1 kW")
        self.assertIn("incompatible", foreign.result()["fail"]["length"])
        self.assertFalse(price.passes)
        self.assertEqual(compare(a, price).action, "hold")
        with self.assertRaises(FormatError):
            self.c.rate(
                Files({"parts": "/app/wrong.csv"}, {"parts": b"gap,usd\n120,3\n"})
            )

    def test_no_fabricated_sources(self):
        key = self.book.add(
            "read", "/app/note.txt", "   actual clause F4.1\n   maximum  40 mm."
        )
        source = dict(RULES[0], source=key, quote="clause F4.1 maximum 40 mm.")
        c = Contract.create("/app", self.book, SHEET, [source])
        self.assertEqual(c.describe()["rules"][0]["source"], key)
        for q in [
            dict(source, quote="clause F4.1 maximum 50 mm."),
            dict(source, source="paper"),
            dict(source, quote=" "),
        ]:
            with self.subTest(q=q), self.assertRaises(FormatError):
                Contract.create("/app", self.book, SHEET, [q])
        with self.assertRaises(FormatError):
            Contract.create("/app", self.book, SHEET, [source, source])

    def test_cannot_compare_different_contracts(self):
        other = Contract.create("/app", self.book, SHEET, [], PRICE)
        a = run(self.c, [1, 4])
        b = run(other, [1, 4])
        self.assertEqual(compare(a, b, "we now ignore that").action, "hold")

    def test_qualitative_revision(self):
        c = Contract.create("/app", self.book, [{"key": "memo", "path": "note.md"}])
        v = lambda s: c.rate(Files(c.paths, {"memo": s.encode()}))
        self.assertEqual(compare(None, v("Initial analysis")).action, "publish")
        self.assertEqual(compare(v("old"), v("new")).action, "hold")
        self.assertEqual(
            compare(
                v("old"),
                v("new"),
                "Added the missing date and cited the supplied appendix",
            ).action,
            "publish",
        )

    def test_criterion_semantics(self):
        self.assertFalse(self.c.describe()["format_only"])
        format_only = Contract.create("/app", self.book, SHEET)
        self.assertTrue(format_only.describe()["format_only"])
        with self.assertRaises(FormatError):
            Contract.create(
                "/app", self.book, SHEET, RULES, {"goal": "drop", "formula": "1"}
            )
        with self.assertRaises(FormatError):
            Contract.create("/app", self.book, SHEET + SHEET)
