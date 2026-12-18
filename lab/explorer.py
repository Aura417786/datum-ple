"""Compile a self-contained explorer from validated, authored task records.

Only used for the static demo. This program is never imported by the harness.
"""

import argparse
import json
from pathlib import Path

from lab.conclusions import report
from lab.report import read
from lab.specimens import questions

ROOT = Path(__file__).resolve().parents[1]


def grade(item, task, contents=True):
    g = item["grade"]
    f = item["frames"]
    return (
        f.get("done") == 1
        and not f.get("error")
        and g["targets"]
        and g["opened"]
        and g["intact"]
        and (g["content"] or (not contents and bool(task["outputs"])))
    )


def dataset():
    base = ROOT / "evidence"
    verified = report(base)
    if read(base / "panel-results.json") != verified:
        raise ValueError("unexpected paired outcomes")
    plan = read(base / "panel-design.json")
    tasks = questions()
    if plan["protocol"]["order"] != [q["name"] for q in tasks]:
        raise ValueError("different case order")
    rows = {}
    for model in plan["protocol"]["models"]:
        rows[model] = {}
        for arm in plan["protocol"]["arms"]:
            raw = read(base / f"{model}-panel-{arm}.json")["runs"]
            if any(
                grade(item, task) != item["grade"]["ok"]
                for item, task in zip(raw, tasks, strict=True)
            ):
                raise ValueError("inconsistent predicates")
            rows[model][arm] = raw
    return dict(tasks=tasks, rows=rows, report=verified, protocol=plan)


def render(p):
    template = (ROOT / "docs" / "explorer.html").read_text("utf8")
    payload = json.dumps(dataset(), separators=(",", ":"), sort_keys=True)
    if template.count("#DATASET#") != 1:
        raise ValueError("ambiguous template")
    raw = template.replace(
        "#DATASET#",
        payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026"),
    )
    with Path(p).open("x", encoding="utf-8", newline="\n") as f:
        f.write(raw)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    render(args.output)
