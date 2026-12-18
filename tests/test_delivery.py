import json
import unittest

from delivery import FormatError, Project
from lab.space import Space
from tests.test_verify import PRICE, RULES, SHEET, TASK


class Client:
    workdir = "/app"
    instruction = TASK

    def __init__(self):
        self.disk = Space()
        self.final_message = ""

    async def exec(self, command, timeout_sec=60):
        return self.disk.command(command)

    async def write_file(self, path, data, append=False):
        return self.disk.write(
            path, data.encode() if isinstance(data, str) else data, append
        )["size"]

    async def read_result(self, path):
        return self.disk.read(path)


good = {"key": "parts", "content": "gap,usd\n120,5\n121,6\n122,7"}
costly = {"key": "parts", "content": "gap,usd\n120,8\n121,9\n122,10"}
bad = {"key": "parts", "content": "gap,usd\n120,3\n110,4\n122,8"}


class Delivery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = Client()
        self.disk = self.s.disk
        self.p = Project(self.s)
        await self.p.plan(SHEET, RULES, PRICE)
        self.dest = "/app/output/parts.csv"

    async def test_revision(self):
        self.assertEqual((await self.p.offer([bad]))["action"], "hold")
        self.assertNotIn(self.dest, self.disk.files)
        self.assertEqual((await self.p.offer([costly]))["action"], "publish")
        self.assertEqual((await self.p.offer([good]))["action"], "publish")
        self.assertIn(self.dest, self.s.final_message)
        self.assertEqual((await self.p.offer([bad]))["action"], "hold")
        self.assertEqual((await self.p.offer([costly]))["action"], "hold")
        self.assertEqual(self.disk.files[self.dest], good["content"].encode())
        self.assertTrue((await self.p.readback())["intact"])

    async def test_unsafe_draft_and_rewrite(self):
        self.disk.files[self.dest] = b"original"
        with self.assertRaises(FormatError):
            await self.p.offer([good])
        with self.assertRaises(FormatError):
            await self.p.offer([{"key": "parts", "draft": "../tests/file"}])
        self.assertEqual(self.disk.files[self.dest], b"original")
        self.assertEqual(
            (await self.p.offer([good], replace_existing=True))["action"], "publish"
        )
        self.disk.files[self.dest] = b"someone changed it"
        self.assertFalse((await self.p.readback())["intact"])
        with self.assertRaises(FormatError):
            await self.p.offer([good])
        self.assertEqual(self.disk.files[self.dest], b"someone changed it")

    async def test_frozen_plan(self):
        await self.p.offer([good])
        with self.assertRaises(FormatError):
            await self.p.plan(SHEET, [])
        self.assertEqual(self.p.winner.value.value, 18)

    async def test_staged(self):
        self.disk.files[self.p.port.draft + "/day.csv"] = good["content"].encode()
        self.assertEqual(
            (await self.p.offer([{"key": "parts", "draft": "day.csv"}], preview=True))[
                "action"
            ],
            "preview",
        )
        self.assertNotIn(self.dest, self.disk.files)
        await self.p.offer([{"key": "parts", "draft": "day.csv"}])
        self.assertEqual(self.disk.files[self.dest], good["content"].encode())

    async def test_external_program(self):
        await self.p.plan(SHEET, RULES, PRICE, script="print('no')", checks=["site"])
        self.assertEqual((await self.p.offer([good]))["action"], "hold")
        self.disk.fx = lambda _: {"exit_code": 0, "output": json.dumps({"site": True})}
        self.assertEqual((await self.p.offer([good]))["action"], "publish")

    async def test_large_read(self):
        self.disk.files["/app/drawing.pdf"] = b"x" * 10_500_000 + b"y"
        v = await self.p.port.fetch("/app/drawing.pdf")
        self.assertEqual(len(v), 10_500_001)
        self.assertEqual(v[-1:], b"y")
