import unittest

from controls import allow
from delivery import FormatError, Project
from tests.test_delivery import Client, bad, good
from tests.test_verify import PRICE, RULES, SHEET


class Growth(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = Client()
        self.project = Project(self.client)
        await self.project.plan(SHEET, RULES, PRICE)
        await self.project.offer([good])

    async def test_extension_reuses_original_without_tradeoff(self):
        targets = [{"key": "cover", "path": "output/cover.md"}]
        await self.project.plan(targets, extend=True)
        cover = {"key": "cover", "content": "A new memo."}
        fail = await self.project.offer([bad, cover])
        self.assertEqual(fail["action"], "hold")
        self.assertNotIn("/app/output/cover.md", self.client.disk.files)
        self.assertEqual(
            (await self.project.offer([{"key": "parts", "reuse": True}, cover]))[
                "action"
            ],
            "publish",
        )
        self.assertEqual(
            self.client.disk.files["/app/output/parts.csv"], good["content"].encode()
        )
        self.assertEqual(self.client.disk.files["/app/output/cover.md"], b"A new memo.")
        self.assertTrue((await self.project.readback())["intact"])
        self.assertEqual(self.project.winner.value.value, 18)

    async def test_cannot_relax(self):
        for kwargs in [
            dict(files=[], rules=RULES),
            dict(files=SHEET),
            dict(files=[], objective=PRICE),
            dict(files=[], script='print("yes")'),
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(FormatError):
                await self.project.plan(extend=True, **kwargs)

    async def test_verifier_template_allowed(self):
        allow("import json\nimport sys\npaths=json.loads(sys.argv[1])")
        for s in (
            "cat /sys/devices/info",
            "cat /etc/passwd",
            "cat /proc/1/environ",
            "cat /root/.ssh/a",
            "ls /root",
        ):
            with self.assertRaises(FormatError):
                allow(s)

    async def test_immutable_price(self):
        await self.project.plan([{"key": "note", "path": "note.md"}], extend=True)
        higher = {"key": "parts", "content": "gap,usd\n120,10\n122,11\n123,12"}
        result = await self.project.offer(
            [higher, {"key": "note", "content": "some details"}],
            revision="Added notes on order",
        )
        self.assertEqual(result["action"], "hold")
        self.assertNotIn("/app/note.md", self.client.disk.files)
