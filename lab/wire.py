"""Loopback integration exercise with synthetic task data, a scripted model and no shell execution."""

from __future__ import annotations

import argparse
import asyncio
import base64
import collections
import contextlib
import hashlib
import json
import os
import pathlib
import sys
import time
from unittest.mock import patch

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

import taskbridge
from harness import solve
from lab.space import Space


def encode(x):
    return base64.b64encode(x.encode()).decode()


LINE = "Keep all clearances at least 120 mm. Supply at least three entries. Minimize total price."
BRIEF = "Write /app/output/bench.csv for a tabletop model. " + LINE
APP = "Read the current finish code from the supplied simulated catalog and put it in /app/output/color.txt."
PROPOSAL = {
    "files": [{"key": "p", "path": "output/bench.csv"}],
    "rules": [
        {
            "id": "gap",
            "quote": "at least 120 mm",
            "source": "brief",
            "test": 'Min("p#/gap","mm") >= Q(120,"mm")',
        },
        {
            "id": "rows",
            "quote": "at least three entries",
            "source": "brief",
            "test": 'Count("p") >= 3',
        },
    ],
    "objective": {"formula": 'Sum("p#/cost","USD")', "goal": "min"},
}
GOOD = "item,gap,cost\nA,0.120 m,3\nB,128,3\nC,124,4"
FIRST = "item,gap,cost\nA,127,9\nB,121,4\nC,124,5"
WEAK = "item,gap,cost\nA,110,1\nB,121,1\nC,124,1"
SERVERS = [
    {
        "name": "design",
        "transport": "streamable-http",
        "url": "http://127.0.0.1:8020/app/",
    }
]


def offer(text):
    return ("offer", {"files": [{"key": "p", "content": text}]})


def roster(case):
    if case == "revise":
        return [
            ("plan", PROPOSAL),
            offer(FIRST),
            offer(WEAK),
            "Initial cost 18.",
            ("inspect", {"path": "output/bench.csv"}),
            "REVISE\nUse a less expensive option with a valid clearance.",
            offer(GOOD),
            "Released 3 items at total cost 10.",
            "PASS\nAll three rows present.",
        ]
    if case == "interrupted":
        return [
            ("plan", PROPOSAL),
            "cut",
            offer(GOOD),
            "Released 3 items at total cost 10.",
            "PASS",
        ]
    if case == "cancel":
        return [("plan", PROPOSAL), offer(GOOD), "stall"]
    if case == "applications":
        return [
            ("apps", {"query": "finish"}),
            ("apps", {"server": "design", "tool": "finish_lookup"}),
            ("apps", {"server": "design", "tool": "finish_lookup", "args": {}}),
            ("plan", {"files": [{"key": "color", "path": "output/color.txt"}]}),
            ("offer", {"files": [{"key": "color", "content": "AQUA-19"}]}),
            "Finish recorded.",
            "PASS",
        ]
    if case == "bad_contract":
        return [
            (
                "plan",
                {
                    **PROPOSAL,
                    "rules": [dict(PROPOSAL["rules"][0], quote="at least 12 mm")],
                },
            ),
            ("plan", PROPOSAL),
            offer(WEAK),
            offer(GOOD),
            "Released 3 items at total cost 10.",
            "PASS",
        ]
    raise ValueError(case)


class Stub:
    def __init__(self, case):
        self.case = case
        self.sequence = roster(case)
        self.received = []
        self.stalled = asyncio.Event()
        self.allow_close = asyncio.Event()
        self.errors = []
        self.reviewed = False

    async def route(self, r, w):
        try:
            header = (await r.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
            assert header[0] == "POST /v1/chat/completions HTTP/1.1"
            fields = {
                k.casefold(): v.strip()
                for k, v in (line.split(":", 1) for line in header[1:] if line)
            }
            n = int(fields["content-length"])
            assert n < 4_000_000
            request = json.loads(await r.readexactly(n))
            assert request["stream"] and request["model"] == "loopback-example"
            assert self.sequence
            text = json.dumps(request["messages"])
            self.received.append(request)
            if self.case == "revise":
                if len(self.received) == 4:
                    assert "canonical units" in text and "hold" in text
                if len(self.received) == 5:
                    assert "Initial cost 18." not in text
                    assert {t["function"]["name"] for t in request["tools"]} == {
                        "inspect",
                        "quantity",
                        "status",
                    }
                    self.reviewed = True
            if self.case == "bad_contract" and len(self.received) == 2:
                assert "quotation is absent" in text
            if self.case == "applications" and len(self.received) == 4:
                assert "AQUA-19" in text
            if self.case == "interrupted" and len(self.received) == 3:
                assert request == self.received[-2]
            item = self.sequence.pop(0)
            w.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
            )
            await w.drain()

            async def emit(delta, reason=None):
                row = {
                    "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]
                }
                w.write(("data: " + json.dumps(row) + "\n\n").encode())
                await w.drain()

            if item == "stall":
                self.stalled.set()
                await asyncio.wait_for(self.allow_close.wait(), 8)
                return
            if item == "cut":
                await emit(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "function": {
                                    "name": "offer",
                                    "arguments": '{"files":[',
                                },
                                "id": "id-cut",
                            }
                        ]
                    }
                )
                return
            if isinstance(item, str):
                await emit({"content": item}, "stop")
            else:
                name, args = item
                s = json.dumps(args)
                k = min(len(s), max(1, len(s) // 2))
                await emit(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "c" + str(len(self.received)),
                                "type": "function",
                                "function": {"name": name, "arguments": s[:k]},
                            }
                        ]
                    }
                )
                await emit(
                    {"tool_calls": [{"index": 0, "function": {"arguments": s[k:]}}]},
                    "tool_calls",
                )
            # Synthetic accounting marker, never a measurement of a real model.
            row = {
                "choices": [],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 7,
                    "prompt_tokens_details": {"cached_tokens": 5},
                },
            }
            w.write(("data: " + json.dumps(row) + "\n\ndata: [DONE]\n\n").encode())
            await w.drain()
        except Exception as e:
            self.errors.append(type(e).__name__ + " " + str(e)[:140])
        finally:
            w.close()
            with contextlib.suppress(OSError):
                await w.wait_closed()


class DemoApp:
    def __init__(self):
        self.seen = []

    def http(self, frame):
        assert frame["method"] == "POST" and frame["url"] == SERVERS[0]["url"]
        d = json.loads(base64.b64decode(frame["body_b64"]))
        method = d["method"]
        self.seen.append(method)

        def answer(status, headers=None, body=""):
            return {
                "ok": True,
                "status": status,
                "headers": headers or {},
                "body_b64": encode(body),
                "truncated": False,
            }

        h = {"Content-Type": "text/event-stream"}
        if method == "initialize":
            h["mcp-session-id"] = "room"
            result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}}
        else:
            assert frame["headers"]["Mcp-Session-Id"] == "room"
            assert frame["headers"]["MCP-Protocol-Version"] == "2025-06-18"
            if method == "notifications/initialized":
                return answer(202)
            if method == "tools/list":
                if not d["params"].get("cursor"):
                    result = {"tools": [], "nextCursor": "follow"}
                else:
                    result = {
                        "tools": [
                            {
                                "name": "finish_lookup",
                                "description": "Look up current finish",
                                "inputSchema": {"type": "object", "properties": {}},
                            }
                        ]
                    }
            else:
                assert method == "tools/call" and d["params"]["name"] == "finish_lookup"
                result = {"content": [{"type": "text", "text": "finish AQUA-19"}]}
        payload = {"jsonrpc": "2.0", "id": d["id"], "result": result}
        return answer(200, h, "event: message\ndata: " + json.dumps(payload) + "\n\n")


async def trial(case, api=None):
    stub = Stub(case)
    disk = Space()
    app = DemoApp()
    counts = collections.Counter()
    logs = []
    uses = []
    started = time.monotonic()
    servers = SERVERS if case == "applications" else []
    instruction = APP if servers else BRIEF
    initial = {
        "session": "ae614d93273a440c",
        "workdir": "/app",
        "instruction": instruction,
        "agent_timeout_sec": 480,
        "mcp_servers": servers,
    }
    if api:
        initial = api.task_message(**initial)
    else:
        initial["limits"] = {"agent_timeout_sec": initial.pop("agent_timeout_sec")}
        initial.update(type="task", protocol=1)

    async def handler(ws):
        await taskbridge._session(ws, solve)

    t_cancel = None
    elapsed = None

    async def interrupt(ws):
        nonlocal t_cancel
        await stub.stalled.wait()
        t_cancel = time.monotonic()
        await ws.send(json.dumps({"type": "cancel", "reason": "timeout"}))

    http = await asyncio.start_server(stub.route, "127.0.0.1", 0)
    async with http:
        endpoint = "http://127.0.0.1:" + str(http.sockets[0].getsockname()[1]) + "/v1"
        conf = {
            "MODEL_NAME": "loopback-example",
            "MODEL_BASE_URL": endpoint,
            "MODEL_API_KEY": "unused",
            "DATUM_REVIEWS": "2",
            "DATUM_TURNS": "50",
            "NO_PROXY": "localhost,127.0.0.1",
        }
        with patch.dict(os.environ, conf, clear=False):
            async with serve(
                handler,
                "127.0.0.1",
                0,
                max_size=taskbridge.MAX_FRAME,
                ping_interval=None,
            ) as server:
                url = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
                async with connect(
                    url,
                    max_size=taskbridge.MAX_FRAME,
                    ping_interval=None,
                    open_timeout=6,
                ) as ws:
                    await ws.send(json.dumps(initial))
                    task = (
                        asyncio.create_task(interrupt(ws)) if case == "cancel" else None
                    )
                    try:
                        for _ in range(350):
                            raw = await asyncio.wait_for(ws.recv(), 14)
                            assert (
                                isinstance(raw, str)
                                and len(raw.encode()) <= taskbridge.MAX_FRAME
                            )
                            msg = api.parse_frame(raw) if api else json.loads(raw)
                            kind = msg["type"]
                            counts[kind] += 1
                            if kind == "done":
                                if t_cancel is not None:
                                    elapsed = round(time.monotonic() - t_cancel, 4)
                                final = msg["final_message"]
                                break
                            if kind == "log":
                                row = json.loads(msg["text"])
                                assert all(
                                    set(row)
                                    <= {
                                        "phase",
                                        "turn",
                                        "tools",
                                        "state",
                                        "calls",
                                        "input",
                                        "output",
                                        "cache",
                                        "unmetered",
                                        "discarded",
                                        "seconds",
                                    }
                                    for row in [row]
                                )
                                logs.append(row)
                                continue
                            if kind == "usage":
                                if api:
                                    api.check_usage(msg)
                                assert (
                                    msg["input_tokens"],
                                    msg["output_tokens"],
                                    msg["cache_read_tokens"],
                                ) == (12, 7, 5)
                                uses.append(msg)
                                continue
                            assert kind != "error", (msg, stub.errors)
                            if api:
                                parsed = api.check_request(msg)
                                if kind == "http":
                                    assert api.mcp_allows(parsed["url"], servers)
                            outcome = (
                                app.http(msg) if kind == "http" else disk.request(msg)
                            )
                            await ws.send(
                                json.dumps(
                                    {"type": "result", "id": msg["id"], **outcome}
                                )
                            )
                        else:
                            raise AssertionError("did not finish")
                    finally:
                        stub.allow_close.set()
                        if task:
                            task.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await task
    assert counts["done"] == 1
    assert not stub.sequence, (case, stub.sequence, final)
    assert not stub.errors, stub.errors
    assert len(uses) == len(stub.received) - int(case in {"interrupted", "cancel"})
    target = "/app/output/" + ("color.txt" if servers else "bench.csv")
    assert disk.files[target].decode() == ("AQUA-19" if servers else GOOD)
    if case == "cancel":
        assert elapsed is not None and elapsed < 10 and target in final
    elif case == "applications":
        assert (
            app.seen.count("tools/list") == 2
            and app.seen.count("tools/call") == 1
            and final == "Finish recorded."
        )
    else:
        assert "total cost 10" in final
    if case == "revise":
        assert stub.reviewed and any(r["state"] == "hold" for r in logs)
    if case == "interrupted":
        assert logs[-1]["discarded"] == 1
    return dict(
        case=case,
        frame_counts=dict(sorted(counts.items())),
        model_requests=len(stub.received),
        publish_count=sum(r["state"] == "publish" for r in logs),
        readback_sha256=hashlib.sha256(disk.files[target]).hexdigest(),
        cancel_seconds=elapsed,
        elapsed_seconds=round(time.monotonic() - started, 4),
    )


async def exercise(api=None):
    cases = []
    for case in ["revise", "interrupted", "applications", "bad_contract", "cancel"]:
        row = await trial(case, api)
        print(case, "verified", row["frame_counts"], row["cancel_seconds"], flush=True)
        cases.append(row)
    return {
        "scope": "Loopback HTTP/SSE + WebSocket with scripted replies. Local task file emulator. No Docker, challenge data or official grading.",
        "official_frame_parser": bool(api),
        "cases": cases,
    }


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--kit", type=pathlib.Path)
    cli.add_argument("--out", type=pathlib.Path)
    args = cli.parse_args()
    api = None
    if args.kit:
        sys.path.insert(0, str(args.kit.resolve()))
        from kit import protocol as api
        from kit import spec

        submission = spec.load(".")
        assert not spec.local_only(submission.model)
        print("Kit accepts", submission.name, submission.model.api)
    result = asyncio.run(exercise(api))
    if args.kit:
        result.update(
            {
                "kit_protocol_sha256": hashlib.sha256(
                    pathlib.Path(api.__file__).read_bytes()
                ).hexdigest(),
                "submitted_model": submission.model.api,
            }
        )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
