import json
import time
import unittest

import httpx

from gateway import (
    ContextFull,
    CutOff,
    Endpoint,
    Gateway,
    Interrupted,
    Rejected,
    Timeout,
)


def completion(events, done=True):
    body = ": keep alive\n\n" + "".join(
        "data: " + json.dumps(e) + "\n\n" for e in events
    )
    return httpx.Response(
        200,
        text=body + ("data: [DONE]\n\n" if done else ""),
        headers={"content-type": "text/event-stream"},
    )


def part(text=None, calls=None, finish=None, **rest):
    delta = {}
    if text is not None:
        delta["content"] = text
    if calls is not None:
        delta["tool_calls"] = calls
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **rest}


class Streams(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.logs = []
        self.requests = []
        self.replies = []
        self.ep = Endpoint("claude-opus-5-5", "https://example.invalid/v1", "test")

        def handle(req):
            self.requests.append((req, json.loads(req.content)))
            return self.replies.pop(0)

        async def onuse(name, inp, out, read):
            self.logs.append((name, inp, out, read))

        self.g = Gateway(
            self.ep, onuse, transport=httpx.MockTransport(handle), waits=(0, 0)
        )
        self.addAsyncCleanup(self.g.close)
        self.m = [
            {"role": "system", "content": "Build."},
            {"role": "user", "content": "Hi."},
        ]

    async def ask(self, seconds=30):
        return await self.g.ask(
            self.m,
            [{"type": "function", "function": {"name": "report"}}],
            time.monotonic() + seconds,
            500,
        )

    async def test_parts_usage(self):
        self.replies = [
            completion(
                [
                    part(
                        calls=[
                            {
                                "index": 0,
                                "id": "one",
                                "function": {"name": "report", "arguments": '{"x":"'},
                            },
                            {
                                "index": 1,
                                "id": "two",
                                "function": {"name": "other", "arguments": "{"},
                            },
                        ]
                    ),
                    part(
                        calls=[
                            {"index": 1, "function": {"arguments": "}"}},
                            {"index": 0, "function": {"arguments": 'α"}'}},
                        ],
                        finish="tool_calls",
                    ),
                    {
                        "choices": [],
                        "usage": {
                            "prompt_tokens": 101,
                            "completion_tokens": 23,
                            "prompt_tokens_details": {"cached_tokens": 44},
                        },
                    },
                ]
            )
        ]
        answer = await self.ask()
        self.assertEqual(
            [(t.id, t.name, t.args()) for t in answer.calls],
            [("one", "report", {"x": "α"}), ("two", "other", {})],
        )
        self.assertEqual(self.logs, [(self.ep.name, 101, 23, 44)])
        wire, req = self.requests[0]
        self.assertEqual(
            req["messages"][0]["content"][0]["cache_control"]["type"], "ephemeral"
        )
        self.assertTrue(req["stream"])
        for arg in ("temperature", "top_p", "tool_choice", "thinking"):
            self.assertNotIn(arg, req)
        self.assertEqual(self.m[0]["content"], "Build.")
        self.assertEqual(str(wire.url), "https://example.invalid/v1/chat/completions")
        self.assertEqual(answer.message()["tool_calls"][0]["id"], "one")

    async def test_partial_lost_never_executed(self):
        self.replies = [
            completion(
                [
                    part(
                        "bad",
                        calls=[
                            {
                                "index": 0,
                                "id": "never",
                                "function": {"name": "offer", "arguments": "{}"},
                            }
                        ],
                    )
                ],
                False,
            ),
            httpx.Response(429),
            completion([part("OK", finish="stop")]),
        ]
        reply = await self.ask()
        self.assertEqual(reply.text, "OK")
        self.assertFalse(reply.calls)
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(self.requests[0][1], self.requests[-1][1])

    async def test_json_nonstream_and_context(self):
        self.replies = [
            httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "index": 0,
                            "message": {"content": "works"},
                            "finish_reason": "stop",
                        }
                    ]
                },
            )
        ]
        self.assertEqual((await self.ask()).text, "works")
        self.replies = [httpx.Response(400, text="exceeded maximum context length")]
        with self.assertRaises(ContextFull):
            await self.ask()
        self.assertEqual(len(self.requests), 2)
        self.replies = [httpx.Response(403, text="private text in response")]
        with self.assertRaises(Rejected) as info:
            await self.ask()
        self.assertNotIn("private text", str(info.exception))

    async def test_drop_truncated_tool_and_invalid_stream(self):
        self.replies = [
            completion(
                [
                    part(
                        calls=[
                            {
                                "index": 0,
                                "id": "one",
                                "function": {"name": "report", "arguments": '{"x":'},
                            }
                        ],
                        finish="length",
                    )
                ]
            )
        ]
        with self.assertRaises(CutOff):
            await self.ask()
        self.replies = [
            completion([part("test"), {"error": {"type": "overloaded"}}])
            for _ in range(3)
        ]
        with self.assertRaises(Interrupted):
            await self.ask()

    async def test_budget_and_no_redirect(self):
        with self.assertRaises(Timeout):
            await self.ask(-1)
        self.replies = [
            httpx.Response(307, headers={"location": "https://outside.invalid"})
        ]
        with self.assertRaises(Rejected):
            await self.ask()
        self.assertEqual(len(self.requests), 1)

    async def test_strict_id_and_usage_bounds(self):
        row = {"index": 0, "id": "xx", "function": {"name": "wrong", "arguments": "{}"}}
        self.replies = [
            completion([part(calls=[row, {**row, "index": 1}], finish="tool_calls")])
            for _ in range(3)
        ]
        with self.assertRaises(Interrupted):
            await self.ask()
        self.replies = [
            completion(
                [
                    part(
                        "done",
                        finish="stop",
                        usage={
                            "prompt_tokens": -1,
                            "completion_tokens": 2**63,
                            "cache_read_input_tokens": 222,
                        },
                    )
                ]
            )
        ]
        await self.ask()
        self.assertTrue(
            all(
                all(type(n) == int and 0 <= n < 2**53 for n in item[1:])
                for item in self.logs
            )
        )
