import unittest

from bundle import FormatError
from controls import Console
from delivery import Project
from tests.test_delivery import Client, bad, costly, good
from tests.test_verify import PRICE, RULES, SHEET


class Shortcuts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = Client()
        self.s.mcp_servers = []
        self.p = Project(self.s)
        self.d = Console(self.p)
        self.dest = "/app/output/a.txt"

    async def test_single_file(self):
        event, picture = await self.d.use(
            "deliver", dict(path=self.dest, content="£0.06")
        )
        self.assertIsNone(picture)
        self.assertEqual(event["action"], "publish")
        self.assertEqual(self.s.disk.files[self.dest], "£0.06".encode())
        self.assertTrue((await self.p.readback())["intact"])
        same, _ = await self.d.use(
            "deliver", dict(path="output/a.txt", content="£0.06")
        )
        self.assertEqual(same["action"], "unchanged")
        self.assertEqual(len(self.p.contract.paths), 1)

    async def test_existing_file_is_protected(self):
        self.s.disk.files[self.dest] = b"keep"
        with self.assertRaisesRegex(FormatError, "exists"):
            await self.d.use("deliver", dict(path=self.dest, content="new"))
        self.assertEqual(self.s.disk.files[self.dest], b"keep")
        self.assertIsNone(self.p.winner)
        with self.assertRaises(FormatError):
            await self.d.use("deliver", dict(path="/app/input/book.txt", content="new"))

    async def test_shortcut_cannot_remove_constraints(self):
        await self.p.plan(SHEET, RULES, PRICE)
        for entry, action in ((good, "publish"), (bad, "hold"), (costly, "hold")):
            r, _ = await self.d.use(
                "deliver", dict(path="output/parts.csv", content=entry["content"])
            )
            self.assertEqual(r["action"], action)
        self.assertEqual(
            self.s.disk.files["/app/output/parts.csv"], good["content"].encode()
        )
        with self.assertRaises(FormatError):
            await self.d.use("deliver", dict(path=self.dest, content="new"))

    async def test_no_partial_multi_target_or_reviewer(self):
        await self.p.plan([*SHEET, dict(key="memo", path=self.dest)])
        for limited in (False, True):
            with self.assertRaises(FormatError):
                await self.d.use(
                    "deliver", dict(path=self.dest, content="new"), limited=limited
                )
        self.assertFalse(self.s.disk.files)

    async def test_unsafe_targets_and_invalid_data_do_not_write(self):
        for path, body in (
            ("../bad", "bad"),
            (self.dest, None),
            (self.dest, {}),
            ("", "x"),
            (self.dest, "x" * 300001),
        ):
            with self.assertRaises(FormatError):
                await self.d.use("deliver", dict(path=path, content=body))
        self.assertFalse(self.s.disk.files)
        self.assertIsNone(self.p.winner)

    async def test_measure_preserves_units_and_precision_in_both_roles(self):
        for limited in (False, True):
            x, _ = await self.d.use(
                "quantity",
                dict(expression='Q(0.031,"m") * Q(0.2,"m")', unit="cm^2"),
                limited=limited,
            )
            self.assertEqual(x["value"], "62")
            self.assertEqual(x["unit"], "cm^2")
            y, _ = await self.d.use("quantity", dict(expression="0.1 + 0.2", unit=""))
            self.assertEqual(y["value"], "0.3")
        self.assertFalse(self.s.disk.commands)

    async def test_quantity_cannot_read_deliverables_or_change_dimensions(self):
        for formula in [
            'Q(2,"m")',
            'V("a#/x")',
            "1/0",
            'open("x")',
            'Q(10,"lm*wrong")',
            "2**999999",
            "3**3**3**3",
            'Q(1, "s")*Q(3,"m")',
            "1" * 2000,
            None,
        ]:
            with self.assertRaises(FormatError, msg=str(formula)):
                await self.d.use("quantity", dict(expression=formula, unit="s"))
        self.assertFalse(self.s.disk.commands)
