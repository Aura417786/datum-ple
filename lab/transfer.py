"""Authored transfer probes. No PLE tasks, datasets or automatic grading code.

The prompts alone go to the local solver. Answers are checked here after the
WebSocket closes. A probe contains no way to execute a proposed command.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd().resolve()))

from lab import smoke
from lab.trial import MODELS, checksum, fingerprint, save

OUT = "/app/output/"
# Each row defines a prompt, a response constraint (or None), and a filename
# to validator mapping. Paths in expected outputs are never appended to prompts.
CASES = {
    "ribbon": (
        "A model studio has 15 metres of ribbon. Three pieces of 270 cm each are removed. How many centimetres remain? Respond with only the integer, without units or files.",
        "690",
        {},
    ),
    "area": (
        "A rectangular badge is 35 mm high and 0.08 m wide. Express the face area in square centimetres. Your entire reply must be the integer only. No files.",
        "28",
        {},
    ),
    "volume": (
        "On a display stand a closed sample bottle holds 2.75 litres. It is filled at a constant rate in exactly 50 seconds from empty. Return only the integer volume added per second in mL. No files.",
        "55",
        {},
    ),
    "parcel": (
        "A parcel in a model shop weighs 1.8 kg, including four identical inserts weighing 95 g each. Report the mass in grams after removing all inserts. Reply with only the integer. Do not create any file.",
        "1420",
        {},
    ),
    "edition": (
        "An obsolete inventory stamp reads NORTH17. The replacement stamp is NORTH71. Write just the new stamp as ASCII without a newline to /app/output/stamp.txt. No other files.",
        None,
        {"stamp.txt": ["bytes", "NORTH71"]},
    ),
    "note": (
        "Deliver /app/output/note.txt as UTF-8 text. The first line is Mica. The second is Cobalt. Use exactly one LF between them and no trailing newline. Only that file.",
        None,
        {"note.txt": ["bytes", "Mica\nCobalt"]},
    ),
    "case": (
        "The new part label is wTx-4Qz. Preserve capitalization. Create /app/output/key.txt containing only this label, with no extra whitespace or newline. No other outputs.",
        None,
        {"key.txt": ["bytes", "wTx-4Qz"]},
    ),
    "mark": (
        "Put the literal text [R7] 2+5 in /app/output/title.txt without extra spaces or newline. Keep the plus sign. That file alone is required.",
        None,
        {"title.txt": ["bytes", "[R7] 2+5"]},
    ),
    "rates": (
        "A station displays a 4.5 second animation 18 times without gaps. Create /app/output/run.json containing just total_ms and count, both JSON integers. total_ms is the total time in milliseconds and count is the number of plays. No other outputs.",
        None,
        {"run.json": ["json", {"total_ms": 81000, "count": 18}]},
    ),
    "tolerance": (
        "A mock display admits rods of 20 through 25 mm inclusive. Records in order are J 2 cm, N 25.1 mm, M 0.025 m. Deliver only /app/output/gauge.csv with header id,pass and a row for each in source order using Y or N.",
        None,
        {"gauge.csv": ["csv", [["id", "pass"], ["J", "Y"], ["N", "N"], ["M", "Y"]]]},
    ),
    "revision": (
        "For a paper mockup, issue A specified a gap of 30 mm and a count of 12. Issue B replaces only the gap with 2.4 cm. Deliver only /app/output/card.json with integer fields gap_mm and count for issue B and field issue set to the letter.",
        None,
        {"card.json": ["json", {"gap_mm": 24, "count": 12, "issue": "B"}]},
    ),
    "least": (
        "Choose the cheapest single box with capacity at least 650 mL. The catalog is U 0.63 L at $4, V 0.75 L at $8, W 650 mL at $6. Produce only /app/output/pick.csv. Use one data row after header id,ml,usd, with whole numbers for mL and dollars.",
        None,
        {"pick.csv": ["csv", [["id", "ml", "usd"], ["W", "650", "6"]]]},
    ),
    "paper": (
        "A stack of 9 cards needs two labels per card. Create two files under /app/output. labels.txt holds only the whole number of labels. bin.json is a JSON object with one entry cards set to the integer card count. No additional files.",
        None,
        {"labels.txt": ["line", "18"], "bin.json": ["json", {"cards": 9}]},
    ),
    "subtotal": (
        "Order 5 brackets of model A at 1.25 USD each and 2 of B at 2 USD each. Deliver /app/output/order.csv with header model,qty and integer counts in A then B order. Also deliver /app/output/usd.txt with the total in dollars as a single number with two decimals. No fees or other outputs.",
        None,
        {
            "order.csv": ["csv", [["model", "qty"], ["A", "5"], ["B", "2"]]],
            "usd.txt": ["line", "10.25"],
        },
    ),
    "cuts": (
        "Cut one strip of 0.3 m and two strips of 18 cm from 1 metre of paper, ignoring kerf. Deliver exactly /app/output/used.txt and /app/output/left.txt, each holding only an integer in centimetres. The first is total used and the other is remaining.",
        None,
        {"used.txt": ["line", "66"], "left.txt": ["line", "34"]},
    ),
    "totals": (
        "A workshop receives 480 g of blue beads and 0.62 kg of green beads. Deliver /app/output/stock.csv with header color,g and two rows in that order, lowercase colors and integer grams. Also deliver /app/output/grams.txt containing just the total as an integer in grams. Nothing else.",
        None,
        {
            "stock.csv": ["csv", [["color", "g"], ["blue", "480"], ["green", "620"]]],
            "grams.txt": ["line", "1100"],
        },
    ),
}


def matches(raw, required):
    if not isinstance(raw, bytes) or len(raw) > 10000:
        return False
    tag, wanted = required
    if tag == "bytes":
        return raw == wanted.encode()
    try:
        text = raw.decode("utf8")
        if tag == "line":
            return text.splitlines() == [wanted]
        if tag == "json":

            def obj(pairs):
                if len(dict(pairs)) != len(pairs):
                    raise ValueError("duplicate")
                return dict(pairs)

            values = json.loads(text, object_pairs_hook=obj)
            return values == wanted and all(
                type(values[k]) is type(v) for k, v in wanted.items()
            )
        if tag == "csv":
            return list(csv.reader(io.StringIO(text), strict=True)) == wanted
    except (ValueError, csv.Error, RecursionError):
        return False
    raise ValueError("no validator for this file")


def checks(case, files, final, seen):
    _, text, expected = CASES[case]
    out = {p[len(OUT) :]: v for p, v in files.items() if p.startswith(OUT)}
    targets = set(out) == set(expected)
    content = (text is None or final.strip() == text) and all(
        matches(out.get(n), rule) for n, rule in expected.items()
    )
    digests = {n: hashlib.sha256(out[n]).hexdigest() for n in expected if n in out}
    return dict(
        ok=bool(content and targets),
        targets=targets,
        content=bool(content),
        sha256=digests,
    )


def design():
    return dict(
        protocol=1,
        probes=fingerprint(CASES),
        groups=["number", "literal", "structured", "multiple"],
        per_group=4,
        order=list(CASES),
        models=list(MODELS),
        arms=["baseline", "short"],
        primary="file paths and content or exact answer, plus done",
        scope="Purpose-designed transfer probes, zero PLE tasks. Seen categories, new cases. Cross revision comparison only. Budgets fixed by lab.smoke. No real task commands executed.",
    )


async def panel(args, api):
    spec = design()
    base = Path.cwd()
    sources = {p.name: checksum(p) for p in sorted(base.glob("*.py"))}
    for name in ("smoke.py", "space.py", "wire.py"):
        sources["lab/" + name] = checksum(base / "lab" / name)
    header = dict(
        protocol=fingerprint(spec),
        driver=checksum(Path(__file__)),
        sources=sources,
        model=args.model,
        arm=args.arm,
        kit=bool(api),
    )
    result = (
        json.loads(args.out.read_bytes())
        if args.out.exists()
        else {**header, "runs": []}
    )
    if any(result.get(k) != v for k, v in header.items()):
        raise ValueError("incompatible run")
    order = spec["order"]
    done = [x["case"] for x in result["runs"]]
    if done != order[: len(done)]:
        raise ValueError("out of order")
    with (
        patch.object(smoke, "items", lambda: {k: v[0] for k, v in CASES.items()}),
        patch.object(smoke, "check", checks),
    ):
        for key in order[len(done) :]:
            record = await smoke.run_one(key, args.model, args.port, api)
            result["runs"].append(record)
            save(args.out, result)
            print(
                args.model,
                args.arm,
                key,
                record["grade"]["ok"],
                record["elapsed"],
                flush=True,
            )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--arm", choices=["baseline", "short"])
    cli.add_argument("--model", choices=list(MODELS))
    cli.add_argument("--kit", type=Path)
    cli.add_argument("--port", type=int, default=9942)
    cli.add_argument("--design", action="store_true")
    args = cli.parse_args()
    if args.design:
        save(args.out, design())
        print(fingerprint(design()))
        return
    if not args.model or not args.arm or not 1024 <= args.port <= 65535:
        cli.error("model, arm and port required")
    api = None
    if args.kit:
        sys.path.insert(0, str(args.kit.resolve(strict=True)))
        from kit import protocol as api
    asyncio.run(panel(args, api))


if __name__ == "__main__":
    main()
