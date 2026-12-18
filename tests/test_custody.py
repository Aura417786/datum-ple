import json
import unittest

from delivery import FormatError, Project
from harness import Notebook, Policy, Run
from tests.test_delivery import good
from tests.test_harness import Demo, Script, call, done, offer, plan
from tests.test_verify import PRICE, RULES, SHEET

extra = [{"key": "index", "path": "output/index.md"}]
extension = call("plan", {"files": extra, "extend": True})


class Custody(unittest.IsolatedAsyncioTestCase):
    async def test_provisional_cannot_masquerade_as_release(self):
        s = Demo()
        p = Project(s)
        await p.plan(SHEET, RULES, PRICE)
        await p.offer([good])
        await p.plan(extra, extend=True)
        r = await p.readback()
        self.assertTrue(r["intact"])
        self.assertTrue(r["pending"])
        self.assertIn("index.md", s.final_message)
        self.assertIn("pending", s.final_message.casefold())
        await p.offer(
            [
                {"key": "parts", "reuse": True},
                {"key": "index", "content": "Parts list."},
            ]
        )
        self.assertFalse((await p.readback())["pending"])
        self.assertNotIn("pending", s.final_message.casefold())

    async def test_prevent_completion_after_extension(self):
        s = Demo()
        a = done("Both documents are ready.")
        g = Script(plan, offer(good), extension, a, a)
        run = Run(s, g, Policy(turns=5, reviews=0))
        answer = await run.run()
        self.assertIn("pending", answer.casefold())
        self.assertNotIn("Both documents", answer)
        self.assertIn("parts.csv", answer)

    async def test_final_audit_error(self):
        s = Demo()
        g = Script(plan, offer(good), done("Confident final claim."))
        run = Run(s, g, Policy(reviews=0))

        async def broken():
            raise FormatError("broken acknowledgement")

        run.project.readback = broken
        result = await run.run()
        self.assertNotIn("Confident", result)
        self.assertIn("unverified", result.casefold())
        self.assertIn("parts.csv", result)

    async def test_keeps_recent_negative_result(self):
        hist = Notebook("initial policy", "job")
        hist.append(
            [
                call("offer", {"files": [{"content": "x" * 18000}]}, "giant").message(),
                {
                    "role": "tool",
                    "tool_call_id": "giant",
                    "content": json.dumps({"error": "a required cost cell is missing"}),
                },
            ]
        )
        msgs = hist.messages("recent observations", 4500)
        self.assertLess(len(json.dumps(msgs)), 4800)
        self.assertIn("cost cell", str(msgs))
        self.assertNotIn("x" * 300, str(msgs))
        self.assertTrue(all(x["role"] != "tool" for x in msgs))
