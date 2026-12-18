import unittest

from bundle import FormatError
from controls import Console
from delivery import Project
from harness import Policy, Run
from quick import integer_only, quantity
from tests.test_harness import Demo, Script, call, done


class GroupWrites(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s = Demo()
        self.p = Project(self.s)
        self.d = Console(self.p)
        self.first = {"path": "output/recipe.txt", "content": "72"}
        self.second = {"path": "output/parts.json", "content": '{"unit":"g"}'}

    async def test_unit_group(self):
        event, _ = await self.d.use("deliver", {**self.first, "also": [self.second]})
        self.assertEqual(event["action"], "publish")
        before = self.s.disk.files.copy()
        same, _ = await self.d.use("deliver", {**self.second, "also": [self.first]})
        self.assertEqual(same["action"], "unchanged")
        with self.assertRaises(FormatError):
            await self.d.use("deliver", self.first)
        for path in (self.first["path"], self.second["path"]):
            self.assertEqual(self.s.disk.files["/app/" + path], before["/app/" + path])

    async def test_all_or_none_preflight(self):
        for extra in (
            [dict(self.first)],
            [dict(self.second, content=2)],
            None,
            [{"path": "output/a.txt", "content": "", "reuse": True}],
            [dict(self.second, path="../other")],
        ):
            with self.assertRaises(FormatError):
                await self.d.use("deliver", {**self.first, "also": extra})
        self.assertFalse(self.p.contract)
        with self.assertRaises(FormatError):
            await self.d.use(
                "deliver", {**self.first, "also": [dict(self.second, content="{}{}")]}
            )
        self.assertNotIn("/app/output/recipe.txt", self.s.disk.files)

    async def test_unknown_destination_untouched(self):
        path = "/app/output/parts.json"
        self.s.disk.files[path] = b'{"unit":"oz"}'
        with self.assertRaises(FormatError):
            await self.d.use("deliver", {**self.first, "also": [self.second]})
        self.assertNotIn("/app/output/recipe.txt", self.s.disk.files)
        self.assertEqual(self.s.disk.files[path], b'{"unit":"oz"}')


class ShortNumbers(unittest.IsolatedAsyncioTestCase):
    def test_labeled_units(self):
        for expression, unit, expected in [
            ("2.1kg - 300 g", "g", "1800"),
            ("3.5 m/s * 2 s", "m", "7"),
            ("1.2e3 mm / 0.1s", "m/s", "12"),
            ("(12cm + 8 cm) × 10 mm", "cm²", "20"),
            ("2.0 m^2 / 4", "cm2", "5000"),
            ("3 / 4", "", "0.75"),
        ]:
            self.assertEqual(quantity(expression, unit)["value"], expected)
        for expr in (
            "2 apples",
            "3cm+2Hz",
            "2 of 1.5 m",
            "3 m * var",
            "5m sqrt(3m)",
            "2cm + x()",
        ):
            with self.assertRaises(FormatError):
                quantity(expr, "m")

    def test_strict_integer_request(self):
        for asked in (
            "Reply with a single integer only.",
            "Respond with only the integer. Do not save files.",
            "Your answer must be the integer only.",
            "Return only the integer count.",
        ):
            self.assertTrue(integer_only(asked), asked)
        for asked in (
            "Explain the integer argument.",
            "Write an integer only to /app/output/row.csv.",
            "Return only the integer plus units.",
            "Show your work. Respond with only an integer and its units.",
            "List one integer per part. Reply only in JSON.",
            "For a single integer a, find its minimum.",
            "Reply with only the integer count. Also write notes.txt.",
            "Return only the integer in a file.",
            "Give two integers.",
        ):
            self.assertFalse(integer_only(asked), asked)

    async def test_explicit_format_repair(self):
        s = Demo()
        s.instruction = (
            "Compute the total minutes in half an hour. Reply with only an integer."
        )
        model = Script(done("Half an hour is 30 minutes."), done("30"))
        result = await Run(s, model, Policy()).run()
        self.assertEqual(result, "30")
        self.assertEqual(len(model.history), 2)
        self.assertFalse(s.disk.files)
        self.assertNotIn("deliver", model.history[0][1])

    async def test_does_not_guess_or_rewrite(self):
        s = Demo()
        s.instruction = "Find the shipment size. Reply with only the integer."
        model = Script(done("No count."), done("Need inventory data."))
        result = await Run(s, model, Policy(reviews=0)).run()
        self.assertEqual(result, "Need inventory data.")
        self.assertEqual(len(model.history), 2)

    async def test_exact_tool_output(self):
        s = Demo()
        s.instruction = "Compute the width of seven strips each 5mm wide. Reply with only an integer."
        model = Script(
            call("quantity", {"expression": "7 * 5mm", "unit": "mm"}), done("35")
        )
        self.assertEqual(await Run(s, model, Policy()).run(), "35")
        self.assertIn("35", model.history[1][0])
        self.assertEqual(len(model.history), 2)
