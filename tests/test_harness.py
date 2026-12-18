import asyncio
import json
import time
import unittest

from gateway import Answer, ContextFull, CutOff, Function, Rejected
from harness import Notebook, Policy, Run, solve
from tests.test_delivery import Client, bad, costly, good
from tests.test_verify import PRICE, RULES, SHEET


def call(name, args, uid="new"):
    return Answer("", (Function(uid, name, json.dumps(args)),), "tool_calls")


def done(text):
    return Answer(text, (), "stop")


def offer(item):
    return call("offer", {"files": [item]})


plan = call("plan", {"files": SHEET, "rules": RULES, "objective": PRICE})


class Script:
    def __init__(self, *script):
        self.actions = list(script)
        self.history = []
        self.attempts = 0
        self.input_tokens = self.output_tokens = self.cached = self.discarded = (
            self.unknown
        ) = 0

    async def ask(self, messages, tools, until, limit):
        self.history.append(
            (json.dumps(messages), [row["function"]["name"] for row in tools])
        )
        self.attempts += 1
        item = self.actions.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class Demo(Client):
    def __init__(self, duration=1000):
        super().__init__()
        self.mcp_servers = []
        self.deadline = time.monotonic() + duration
        self.cancelled = asyncio.Event()
        self.logs = []
        self.instruction += " Deliver parts.csv to /app/output. Private test watermark."

    async def log(self, s):
        self.logs.append(s)


class Flow(unittest.IsolatedAsyncioTestCase):
    async def test_isolated_check_and_fix(self):
        s = Demo()
        gateway = Script(
            plan,
            offer(costly),
            done("First draft. Alpha-memo."),
            call("inspect", {"path": "output/parts.csv"}),
            done(
                "REVISE\nThe count passes. Reduce cost with the available alternate lot."
            ),
            offer(good),
            done("Final. Verified bill 18."),
            done("PASS\nChecked."),
        )
        run = Run(s, gateway, Policy())
        result = await run.run()
        self.assertIn("Verified bill 18", result)
        self.assertEqual(
            s.disk.files["/app/output/parts.csv"], good["content"].encode()
        )
        self.assertEqual(len(gateway.actions), 0)
        self.assertNotIn("Alpha-memo", gateway.history[3][0])
        self.assertEqual(set(gateway.history[3][1]), {"status", "inspect", "quantity"})
        self.assertIn("alternate lot", gateway.history[5][0])
        self.assertNotIn("Private test watermark", "".join(s.logs))

    async def test_bad_cheaper_update_rejected(self):
        s = Demo()
        g = Script(plan, offer(good), offer(bad), done("Retained a compliant bill."))
        run = Run(s, g, Policy(reviews=0))
        result = await run.run()
        self.assertEqual(
            s.disk.files["/app/output/parts.csv"], good["content"].encode()
        )
        self.assertIn("Retained", result)
        self.assertIn("length", g.history[-1][0])

    async def test_timeout_returns_verified_fallback(self):
        s = Demo()
        g = Script(plan, offer(good), Rejected(403))
        result = await Run(s, g, Policy()).run()
        self.assertIn("/app/output/parts.csv", result)
        self.assertNotIn("403", result)

    async def test_server_failure_and_cancellation(self):
        s = Demo()
        with self.assertRaises(Rejected):
            await Run(s, Script(Rejected(401)), Policy()).run()
        s.cancelled.set()
        g = Script()
        await Run(s, g, Policy()).run()
        self.assertEqual(g.attempts, 0)
        self.assertEqual(await solve(s), "")

    async def test_cut_off_and_context(self):
        s = Demo()
        g = Script(plan, ContextFull(400), CutOff(), offer(good), done("OK"))
        result = await Run(s, g, Policy(reviews=0)).run()
        self.assertEqual(result, "OK")
        self.assertIn("Private test watermark", g.history[-1][0])
        self.assertNotEqual(g.history[1][0], g.history[2][0])

    async def test_malformed_tool_then_recovery(self):
        s = Demo()
        g = Script(
            Answer("", (Function("bad", "offer", "{"),), "tool_calls"),
            plan,
            offer(good),
            done("OK"),
        )
        self.assertEqual(await Run(s, g, Policy(reviews=0)).run(), "OK")
        self.assertIn("invalid JSON", g.history[1][0])
        self.assertEqual(
            len(s.disk.files["/app/output/parts.csv"]), len(good["content"])
        )

    async def test_history_pruning_never_splits_a_group(self):
        history = Notebook("system prompt", "initial task")
        for k in range(45):
            reply = call("offer", {"body": "x" * 2200}, str(k))
            history.append(
                [
                    reply.message(),
                    {"role": "tool", "content": "y" * 8900, "tool_call_id": str(k)},
                ]
            )
        mess = history.messages("state of task", 14500)
        self.assertIn("initial task", str(mess[1]))
        self.assertIn("state of task", str(mess))
        self.assertTrue(len(json.dumps(mess)) < 16000)
        for i, row in enumerate(mess):
            if row["role"] == "tool":
                self.assertEqual(
                    mess[i - 1]["tool_calls"][0]["id"], row["tool_call_id"]
                )
        self.assertIn("44", str(mess))
