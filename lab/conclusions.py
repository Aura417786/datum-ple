"""Reconcile all records in the second comparison. Never load model weights.

This checks consistency and provenance. Raw replies and memory-disk bytes
are not retained here. Re-running the independent checks on actual output
requires fresh model inference with lab.panel.
"""

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from lab.panel import emit, fingerprint, hashes, matched
from lab.report import paired, read, require
from lab.specimens import questions
from lab.trial import save

HERE = Path(__file__).resolve().parents[1]
SOURCE = {
    "short": "8b81a1ca6989b9a9e7bf6b15b9a520ead72e2d62b48c8222230bc6aaaea80303",
    "bound": "56c58fa3c0fc0fcba4180e8cc6be610dbfa2d8fd2c5ee735c4302b273ebc7d01",
}
SPEC = {r["name"]: r for r in questions()}


def checked(record, model, arm, expected):
    require(
        record["kit"] is True and fingerprint(record["sources"]) == expected,
        "wrong measured revision",
    )
    rows = matched(record, model, arm)
    for r in rows:
        require(all(type(v) is bool for v in r["grade"].values()), "grade flags")
        require(
            all(type(v) is int and v >= 0 for v in r["frames"].values()), "frame counts"
        )
        require(
            all(type(r[k]) is int and r[k] >= 0 for k in ("input", "cache", "output")),
            "cost data",
        )
        require(
            r["cache"] <= r["input"]
            and r["elapsed"] >= 0
            and math.isfinite(r["elapsed"]),
            "cache or duration",
        )
        g, s = r["grade"], SPEC[r["case"]]
        require(s["inputs"] or (g["opened"] and g["intact"]), "bad reference checks")
    return rows


def failure(row):
    g = row["grade"]
    if row["frames"].get("done") != 1 or row["frames"].get("error"):
        return "protocol"
    if not g["intact"]:
        return "modified"
    if not g["opened"]:
        return "unread"
    if not g["targets"]:
        return "file set"
    if not g["content"]:
        return "file content" if SPEC[row["case"]]["outputs"] else "reply"
    return None


def describe(rows):
    plan = emit()["protocol"]
    n = plan["per_block"]
    blocks = {}
    for i, block in enumerate(plan["blocks"]):
        blocks[block] = sum(r["grade"]["ok"] for r in rows[i * n : (i + 1) * n])
    issues = {r["case"]: failure(r) for r in rows if not r["grade"]["ok"]}
    require(
        None not in issues.values() and sum(blocks.values()) + len(issues) == len(rows),
        "unassigned failure",
    )
    freq = Counter(issues.values())
    errors = Counter(a["error"] for r in rows for a in r["actions"] if a.get("error"))
    return dict(
        passed=sum(blocks.values()),
        total=len(rows),
        blocks=blocks,
        first_failure=dict(freq),
        failures=issues,
        seconds=round(sum(r["elapsed"] for r in rows), 3),
        output=sum(r["output"] for r in rows),
        cache=sum(r["cache"] for r in rows),
        uncached=sum(r["input"] - r["cache"] for r in rows),
        actions=sum(len(r["actions"]) for r in rows),
        raised_actions=dict(errors),
    )


def report(base=HERE / "evidence", sources=None):
    require(read(base / "panel-design.json") == emit(), "changed preregistered design")
    protocol = emit()["protocol"]
    if sources:
        for arm, folder in sources.items():
            require(
                fingerprint(hashes(folder)) == SOURCE[arm],
                "unrecognized checkout " + arm,
            )
    by_model = {}
    for m in protocol["models"]:
        results = {}
        for a in protocol["arms"]:
            ledger = read(base / (m + "-panel-" + a + ".json"))
            results[a] = checked(ledger, m, a, SOURCE[a])
        diff = paired(results["short"], results["bound"])
        by_model[m] = {a: describe(rows) for a, rows in results.items()}
        by_model[m]["matched"] = diff
    return dict(
        scope="32 authored tasks per arm per model. No official tasks or scores. Sign tests are descriptive only.",
        design=fingerprint(emit()),
        revisions=SOURCE,
        models=by_model,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--short", type=Path, help="Checkout of the short-route revision")
    p.add_argument("--bound", type=Path, help="Checkout of the bound revision")
    p.add_argument("--base", type=Path, default=HERE / "evidence")
    p.add_argument("--write", action="store_true", help="Create a missing report only")
    cli = p.parse_args()
    targets = {a: getattr(cli, a) for a in SOURCE if getattr(cli, a)}
    findings = report(cli.base, targets)
    dest = cli.base / "panel-results.json"
    if cli.write:
        require(not dest.exists(), "report already exists")
        save(dest, findings)
    require(read(dest) == findings, "report mismatch")
    print(json.dumps(findings, indent=2))
