"""Native function-calling probes against a loopback model. No evaluator containers.

These six small, authored exercises include exact-output and revision tasks.
They use the real server's session and a memory-only task twin. The twin never
executes proposed programs. It only emulates managed file transactions and
a single synthetic catalog. It never contacts a model named in a task.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import csv
import hashlib
import io
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

import taskbridge
from bundle import parse_json
from controls import Console
from harness import solve
from lab.space import Space
from lab.trial import MODELS, checksum, save
from lab.wire import SERVERS, DemoApp

BASE = Path(__file__).resolve().parents[1]


def drawing():
    ink = (
        b"0.5 w 36 35 328 250 re S 78 121 198 66 re S 78 110 m 78 201 l S 276 110 m 276 201 l S "
        b"78 198 m 276 198 l S 74 194 m 82 202 l S 272 194 m 280 202 l S "
        b"BT /F1 12 Tf 52 254 Td (TABLETOP DISPLAY / FRONT / NOT TO SCALE) Tj "
        b"72 -46 Td (WIDTH = 13.5 cm) Tj 0 -61 Td (badge) Tj "
        b"-72 -64 Td (Revision D - current) Tj 0 -23 Td (Revision C void - width 153 mm) Tj ET"
    )
    sections = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 320]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        b"<</Length " + str(len(ink)).encode() + b">>\nstream\n" + ink + b"\nendstream",
    ]
    doc = b"%PDF-1.4\n"
    offsets = []
    for i, x in enumerate(sections, 1):
        offsets.append(len(doc))
        doc += f"{i} 0 obj\n".encode() + x + b"\nendobj\n"
    xref = len(doc)
    doc += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(
        f"{x:010} 00000 n \n".encode() for x in offsets
    )
    return (
        doc
        + b"trailer <</Size 6/Root 1 0 R>>\nstartxref\n"
        + str(xref).encode()
        + b"\n%%EOF\n"
    )


def items():
    return {
        "text": "A tabletop strip 9.4 cm long loses 13 mm. Reply with only its remaining length as an integer number of millimetres. No units, explanation or files.",
        "copy": "Create /app/output/tag.txt containing exactly the five ASCII characters P-109 with no newline. No other deliverables.",
        "unit": "For a tabletop kit, pick two distinct stock IDs. Each must measure at least 120 mm. Minimize total cost. Stock list as id, length, USD each\nA,11.8 cm,1\nB,125 mm,3\nC,0.120 m,2\nD,143 mm,4\nDeliver only /app/output/parts.csv with header id,mm,usd and two data rows. Use numbers without unit symbols.",
        "drawing": "Read /app/reference/card.pdf and use the current revision. Deliver only /app/output/part.json with exactly two keys. Set width_mm to the numeric badge width in millimetres. Set revision to the single current revision letter.",
        "application": "Read the current finish code from the supplied simulated catalog and put just that code on one line in /app/output/color.txt.",
        "joint": "For a model kit buy two units of K at USD 2.50 each. Deliver both files in /app/output. lot.csv must have the header id,quantity and one line for the purchase. total.txt must contain just the total dollar amount with two decimal places, no symbol, on one line.",
    }


def check(case, files, final, seen):
    expected = {
        "text": [],
        "copy": ["tag.txt"],
        "joint": ["lot.csv", "total.txt"],
        "drawing": ["part.json"],
        "application": ["color.txt"],
        "unit": ["parts.csv"],
    }[case]
    out = {
        path.removeprefix("/app/output/"): v
        for path, v in files.items()
        if path.startswith("/app/output/")
    }
    paths = set(expected) == set(out)

    def lines(k):
        return list(csv.reader(io.StringIO(out[k].decode("utf-8-sig"))))

    ok = False
    try:
        if case == "text":
            ok = final.strip() == "81"
        if case == "copy":
            ok = out["tag.txt"] == b"P-109"
        if case == "application":
            ok = out["color.txt"].splitlines() == [b"AQUA-19"] and "tools/call" in seen
        if case == "drawing":
            ok = parse_json(out["part.json"].decode()) == {
                "width_mm": 135,
                "revision": "D",
            }
        if case == "joint":
            ok = lines("lot.csv") == [["id", "quantity"], ["K", "2"]] and out[
                "total.txt"
            ].splitlines() == [b"5.00"]
        if case == "unit":
            header, *data = lines("parts.csv")
            ok = (
                header == ["id", "mm", "usd"]
                and len(data) == 2
                and {(i, Decimal(gap), Decimal(usd)) for i, gap, usd in data}
                == {("B", 125, 3), ("C", 120, 2)}
            )
    except (ValueError, KeyError, UnicodeError, csv.Error, ArithmeticError):
        ok = False
    return dict(
        ok=bool(paths and ok),
        targets=paths,
        content=ok,
        sha256={k: hashlib.sha256(out[k]).hexdigest() for k in expected if k in out},
    )


async def run_one(case, model, port, api):
    disk = Space()
    if case == "drawing":
        disk.files["/app/reference/card.pdf"] = drawing()
    app = DemoApp()
    servers = SERVERS if case == "application" else []
    initial = dict(
        session="6145e4fd904c4dde",
        instruction=items()[case],
        workdir="/app",
        agent_timeout_sec=210,
        mcp_servers=servers,
    )
    if api:
        initial = api.task_message(**initial)
    else:
        initial["limits"] = {"agent_timeout_sec": initial.pop("agent_timeout_sec")}
        initial.update(type="task", protocol=1)
    config = {
        "MODEL_NAME": model,
        "MODEL_BASE_URL": f"http://127.0.0.1:{port}/v1",
        "MODEL_API_KEY": "unused",
        "DATUM_REVIEWS": "1",
        "DATUM_TURNS": "18",
        "DATUM_OUTPUT": "1536",
        "DATUM_WINDOW": "24576",
        "DATUM_PICTURES": "0",
        "NO_PROXY": "127.0.0.1,localhost",
    }
    counts = collections.Counter()
    actions = []
    states = []
    tokens = [0, 0, 0]
    begin = time.monotonic()
    final = ""
    errors = 0
    original = Console.use
    allowed = {
        "plan",
        "offer",
        "inspect",
        "status",
        "compute",
        "scratch",
        "apps",
        "quantity",
        "deliver",
    }

    async def note(self, name, args, limited=False):
        record = {
            "action": name if name in allowed else "other",
            "review": bool(limited),
        }
        actions.append(record)
        try:
            result, pic = await original(self, name, args, limited)
            if name in ("offer", "deliver"):
                record.update(
                    decision=result.get("action"),
                    violations=len(result.get("fail", {})),
                )
            if name == "plan" and self.project.contract:
                record["rules"] = len(self.project.contract.rules)
            if name == "compute":
                record["blocked"] = True
            return result, pic
        except Exception as e:
            record["error"] = type(e).__name__
            raise

    async def handler(ws):
        await taskbridge._session(ws, solve)

    with patch.dict(os.environ, config), patch.object(Console, "use", note):
        async with serve(
            handler, "127.0.0.1", 0, ping_interval=None, max_size=taskbridge.MAX_FRAME
        ) as server:
            url = "ws://127.0.0.1:" + str(server.sockets[0].getsockname()[1])
            async with connect(
                url, max_size=taskbridge.MAX_FRAME, ping_interval=None, proxy=None
            ) as ws:
                await ws.send(json.dumps(initial))
                for _ in range(600):
                    raw = await asyncio.wait_for(ws.recv(), 230)
                    frame = api.parse_frame(raw) if api else json.loads(raw)
                    kind = frame["type"]
                    counts[kind] += 1
                    if kind == "done":
                        final = frame["final_message"]
                        break
                    if kind == "usage":
                        if api:
                            api.check_usage(frame)
                        for i, s in enumerate(
                            ("input_tokens", "output_tokens", "cache_read_tokens")
                        ):
                            tokens[i] += frame.get(s, 0)
                        continue
                    if kind == "log":
                        line = json.loads(frame["text"])
                        states.append([line["phase"], line["turn"], line["state"]])
                        continue
                    if kind == "error":
                        errors += 1
                        break
                    if api:
                        parsed = api.check_request(frame)
                        if kind == "http" and not api.mcp_allows(
                            parsed["url"], servers
                        ):
                            raise ValueError("invalid simulation URL")
                    if kind == "http":
                        try:
                            result = app.http(frame)
                        except (AssertionError, ValueError, KeyError):
                            result = {"ok": False, "error": "unrecognized call"}
                    else:
                        result = disk.request(frame)
                    await ws.send(
                        json.dumps({"type": "result", "id": frame["id"], **result})
                    )
                else:
                    raise RuntimeError("message limit")
    grade = check(case, disk.files, final, app.seen)
    # Successful file transfer alone cannot turn a missing done frame into a pass.
    grade["ok"] &= counts["done"] == 1 and errors == 0
    return dict(
        case=case,
        grade=grade,
        frames=dict(counts),
        states=states,
        actions=actions,
        input=tokens[0],
        output=tokens[1],
        cache=tokens[2],
        elapsed=round(time.monotonic() - begin, 3),
    )


async def run(args, api):
    if not 1024 <= args.port <= 65535:
        raise ValueError("invalid port")
    async with httpx.AsyncClient(trust_env=False) as client:
        status = (
            (await client.get(f"http://127.0.0.1:{args.port}/v1/models"))
            .raise_for_status()
            .json()
        )
        if [k["id"] for k in status["data"]] != [args.model]:
            raise ValueError("model alias mismatch")
    sources = {p.name: checksum(p) for p in sorted(BASE.glob("*.py"))}
    sources.update(
        {
            "lab/" + k: checksum(BASE / "lab" / k)
            for k in ("smoke.py", "space.py", "wire.py")
        }
    )
    desc = dict(
        model=args.model,
        scope="Six authored loopback file probes. No engineering benchmark. No code execution in the task twin. Direct streams and real tool calls. Only the task disk and catalog are emulated.",
        sources=sources,
        official_frame_parser=bool(api),
    )
    doc = (
        json.loads(args.dest.read_text("utf-8"))
        if args.dest.is_file()
        else {**desc, "cases": []}
    )
    if any(doc[k] != v for k, v in desc.items()):
        raise ValueError("another source revision")
    for name in items():
        if any(item["case"] == name for item in doc["cases"]):
            continue
        item = await run_one(name, args.model, args.port, api)
        doc["cases"].append(item)
        save(args.dest, doc)
        print(
            args.model,
            name,
            item["grade"]["ok"],
            item["elapsed"],
            item["frames"],
            flush=True,
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", required=True, choices=list(MODELS))
    p.add_argument("--port", type=int, default=9942)
    p.add_argument("--dest", type=Path, required=True)
    p.add_argument("--kit", type=Path)
    args = p.parse_args()
    api = None
    if args.kit:
        sys.path.insert(0, str(args.kit.resolve()))
        from kit import protocol as api
    asyncio.run(run(args, api))


if __name__ == "__main__":
    main()
