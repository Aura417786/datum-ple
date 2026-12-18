"""A dimensional constraint comes from observed text. Its file mapping is explicit."""

import unittest

from bounds import compile_limits, limits

from bundle import Files, FormatError
from controls import Console
from delivery import Project
from tests.test_delivery import Client
from verify import Contract, SourceBook


class Thresholds(unittest.TestCase):
    def bind(self, prompt, address="sheet#/value", unit=None):
        book = SourceBook(prompt)
        items = limits(book, "brief")
        links = [
            dict(
                receipt=i["receipt"],
                field=address,
                **({"unit": unit} if unit is not None else {}),
            )
            for i in items["found"]
        ]
        rules = compile_limits(book, links)
        return Contract.create(
            "/app", book, [{"key": "sheet", "path": "output/data.csv"}], rules
        )

    def passed(self, plan, values):
        data = ("value\n" + "\n".join(values) + "\n").encode()
        return plan.rate(Files(plan.paths, {"sheet": data})).passes

    def test_total_and_each(self):
        p = self.bind(
            "Total display time must not exceed 2 s. Each display time must be at least 400 ms.",
            unit="ms",
        )
        self.assertEqual(len(p.rules), 2)
        self.assertEqual([x.test[:3] for x in p.rules], ["Sum", "Min"])
        self.assertTrue(self.passed(p, ["400", "1.6 s"]))
        self.assertFalse(self.passed(p, ["399", "1 s"]))
        self.assertFalse(self.passed(p, ["401", "1.6 s"]))
        self.assertFalse(self.passed(p, ["4 mm", "1 s"]))

    def test_strict_limits_and_unicode(self):
        p = self.bind(
            "Each sample area < 2 cm². The combined sample area shall be at least 3 cm^2."
        )
        self.assertTrue(self.passed(p, ["110 mm^2", "1.9 cm²"]))
        self.assertFalse(self.passed(p, ["120 mm^2", "2 cm²"]))
        self.assertFalse(self.passed(p, ["1.0 cm²", "1.9 cm²"]))

    def test_scalar_equality(self):
        p = self.bind(
            "Final flow rate = 0.030 L/s.", address="sheet#/0/value", unit="mL/s"
        )
        self.assertEqual(len(p.rules), 1)
        self.assertTrue(self.passed(p, ["30"]))
        self.assertFalse(self.passed(p, ["3"]))

    def test_range(self):
        p = self.bind("Total mass must be between 2 kg and 2.4 kg inclusive.")
        self.assertEqual(len(p.rules), 2)
        self.assertTrue(self.passed(p, ["800 g", "1.6 kg"]))
        self.assertTrue(self.passed(p, ["800 g", "1.2 kg"]))
        self.assertFalse(self.passed(p, ["800 g", "1.61 kg"]))

    def test_ambiguous_statements(self):
        for text in (
            "Max 40 kWh?",
            "Each height may be 30 cm.",
            "Each sample length is probably at least 3 cm.",
            "If warm, total power shall not exceed 3 W.",
            "Each sample length shall be at most 3 cm unless otherwise specified.",
            "Each mass must be at least 1 g or 2 g.",
            "Total time must not exceed 40 s (historical).",
            "Example: total cost must be at most 2 USD.",
            "Combined width must be between 3 m and 4 m.",
            "Total cost must not exceed 20 UR.",
            "Total cost must be at most USD 250.",
            "Obsolete. Each height must be at least 13 cm.",
            "Old draft. Total energy ≤ 20 Wh.",
            "Each length must be at least 1 m. Each length shall not exceed 80 cm.",
            "Total load ≥ 10 kg. Total load ≥ 20 kg.",
            "Each length must be at least 0.2 s. Each length < 1 m.",
            "Each length > 1 m. Each length ≤ 1 m.",
            "Each mass and weight shall be at least 1 kg.",
            "Each weight must be at least NaN kg.",
            "By default: each length shall be at least 1 cm.",
            "Each width must not exceed -3 K if the cabinet is moved.",
        ):
            self.assertFalse(limits(SourceBook(text), "brief")["found"], text)

    def test_revisions_and_equivalent_units(self):
        p = self.bind(
            "Revision C (superseded). Total time shall be at least 1 s. Revision D is current. Total time ≥ 200 ms."
        )
        self.assertEqual(len(p.rules), 1)
        self.assertEqual(p.rules[0].quote, "Total time ≥ 200 ms.")
        self.assertTrue(self.passed(p, ["250 ms"]))

    def test_mismatch_eviction_duplicate_and_data_injection(self):
        b = SourceBook("Each duration must be at most 1.3 s.")
        source = b.add(
            "document", "photograph", "Combined heat must be at least 4.3 kJ."
        )
        r = limits(b, source)["found"][0]["receipt"]
        good = {"receipt": r, "field": "table#/heat"}
        self.assertEqual(compile_limits(b, [good])[0]["source"], source)
        for failed in (
            [good, good],
            [],
            [dict(good, unit="cm")],
            [dict(good, receipt="brief.bad")],
            [dict(good, relation="==")],
            [dict(good, field="")],
            [dict(good, field="a" * 800)],
        ):
            with self.assertRaises(FormatError):
                compile_limits(b, failed)
        rules = compile_limits(
            b, [dict(good, field='table#/x") <= Q(1,"kJ") or Sum("table#/heat')]
        )
        c = Contract.create("/app", b, [dict(key="table", path="output/h.csv")], rules)
        self.assertFalse(c.rate(Files(c.paths, {"table": b"heat\n0\n"})).passes)
        for i in range(198):
            b.add("document", "x", str(i))
        with self.assertRaises(FormatError):
            compile_limits(b, [good])


class BoundConsole(unittest.IsolatedAsyncioTestCase):
    async def test_rule_via_native_tools(self):
        s = Client()
        s.mcp_servers = []
        s.instruction = "Each power shall not exceed 890 mW."
        desk = Console(Project(s))
        x, _ = await desk.use("status", {"limits": "brief"}, limited=True)
        record = x["limits"]["found"][0]
        plan = {
            "files": [dict(key="usage", path="output/watts.csv")],
            "limits": [dict(receipt=record["receipt"], field="usage#/power", unit="W")],
        }
        reply, _ = await desk.use("plan", plan)
        self.assertFalse(reply["format_only"])
        self.assertEqual(len(reply["rules"]), 1)
        with self.assertRaises(FormatError):
            await desk.use("plan", plan, limited=True)
        out, _ = await desk.use(
            "offer", {"files": [{"key": "usage", "content": "power\n0.890"}]}
        )
        self.assertEqual(out["action"], "publish")
        out, _ = await desk.use(
            "offer",
            {
                "files": [{"key": "usage", "content": "power\n0.891"}],
                "revision": "price",
            },
        )
        self.assertEqual(out["action"], "hold")
        self.assertEqual(s.disk.files["/app/output/watts.csv"], b"power\n0.890")
