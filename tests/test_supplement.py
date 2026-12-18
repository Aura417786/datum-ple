"""Recover a named missing item without relaxing a verified package."""

from unittest import IsolatedAsyncioTestCase

from bundle import FormatError
from controls import Console
from delivery import Project
from tests.test_harness import Demo


class Supplement(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = Demo()
        self.client.instruction = (
            "Under /app/output, provide the files order.csv and cash.txt only."
        )
        self.project = Project(self.client)
        self.console = Console(self.project)
        self.sheet = dict(path="output/order.csv", content="name,amount\nD,2\n")
        self.bill = dict(path="/app/output/cash.txt", content="3.40")
        self.a = "/app/output/order.csv"
        self.b = "/app/output/cash.txt"
        await self.console.use("deliver", self.sheet)

    async def test_individual_calls_keep_verified_bytes(self):
        v, _ = await self.console.use("deliver", self.bill)
        self.assertEqual(v["action"], "publish")
        self.assertEqual(set(v["published"].values()), {self.a, self.b})
        self.assertTrue((await self.project.readback())["intact"])
        self.assertEqual(self.client.disk.files[self.a], self.sheet["content"].encode())
        self.assertEqual(self.client.disk.files[self.b], b"3.40")
        self.assertFalse(self.project.pending)

    async def test_manual_plan_immune(self):
        await self.project.plan(
            [dict(key="third", path="output/third.txt")], extend=True
        )
        before = self.project.contract.mark
        with self.assertRaises(FormatError):
            await self.console.use("deliver", self.bill)
        self.assertEqual(self.project.contract.mark, before)
        self.assertTrue(self.project.pending)
        self.assertNotIn(self.b, self.client.disk.files)

    async def test_no_implicit_revisions_or_extra_destinations(self):
        for item in (
            dict(self.bill, path="output/change.txt"),
            dict(self.bill, path="output/notcash.txt"),
            dict(self.bill, path="output/cash.txt.bak"),
            dict(self.bill, path="output/cash.tx"),
            dict(self.bill, path="output/some/cash.txt"),
            dict(self.bill, path="/app/else/cash.txt"),
            dict(self.bill, also=[dict(self.sheet, content="x\n2\n")]),
        ):
            with self.assertRaises(FormatError):
                await self.console.use("deliver", item)
        self.assertEqual(self.client.disk.files[self.a], self.sheet["content"].encode())
        self.assertEqual(len(self.project.contract.paths), 1)
        self.assertNotIn(self.b, self.client.disk.files)

    async def test_instructions_with_specific_output_paths(self):
        self.client.instruction = (
            "Provide /app/output/order.csv plus /app/output/cash.txt."
        )
        self.assertEqual(
            (await self.console.use("deliver", self.bill))[0]["action"], "publish"
        )

    async def test_conflict_keeps_last_certified_plan(self):
        mark = self.project.contract.mark
        self.client.disk.files[self.b] = b"belongs to the requester"
        with self.assertRaises(FormatError):
            await self.console.use("deliver", self.bill)
        self.assertEqual(self.project.contract.mark, mark)
        self.assertFalse(self.project.pending)
        self.assertEqual(self.client.disk.files[self.b], b"belongs to the requester")
        self.assertTrue((await self.project.readback())["intact"])

    async def test_drift_prevents_merge(self):
        self.client.disk.files[self.a] = b"name,amount\nD,55\n"
        with self.assertRaises(FormatError):
            await self.console.use("deliver", self.bill)
        self.assertFalse((await self.project.readback())["intact"])
        self.assertNotIn(self.b, self.client.disk.files)
        self.assertTrue(self.project.issue)

    async def test_negative_and_manual_requests_stay_out(self):
        for request in (
            "Deliver order.csv. Omit cash.txt.",
            "Deliver order.csv. Do not create cash.txt.",
            "Deliver order.csv and other/cash.txt.",
            "Deliver order.csv only, cash.txt is obsolete.",
        ):
            self.client.instruction = request
            with self.assertRaises(FormatError):
                await self.console.use("deliver", self.bill)
        self.client.instruction = "Deliver order.csv and cash.txt."
        await self.project.plan([dict(key="file", path=self.a)])
        with self.assertRaises(FormatError):
            await self.console.use("deliver", self.bill)
        self.assertNotIn(self.b, self.client.disk.files)

    async def test_unreadable_json_does_not_destroy_recovery(self):
        self.client.instruction = "Deliver order.csv, cash.txt and card.json."
        with self.assertRaises(FormatError):
            await self.console.use(
                "deliver", dict(path="output/card.json", content="{")
            )
        self.assertFalse(self.project.pending)
        self.assertTrue((await self.project.readback())["intact"])
        self.assertEqual(
            (await self.console.use("deliver", self.bill))[0]["action"], "publish"
        )
        self.assertEqual(
            (
                await self.console.use(
                    "deliver", dict(path="output/card.json", content="{}")
                )
            )[0]["action"],
            "publish",
        )
        self.assertEqual(len(self.project.contract.paths), 3)
