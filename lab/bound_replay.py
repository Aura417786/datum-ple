"""Post-hoc comparison on reused cards, keeping all original suggestions fixed.

The scripted selector may access the same CSV schema, USD objective and
field meanings used for every arm. It receives no limit values from the
generator. Input text is the only source for the new comparisons.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bounds import compile_limits, limits
from lab.analyze import (
    PREFIX,
    breakdown,
    choose,
    cost,
    effect,
    grade,
    sample,
    tabulate,
    validity,
)
from lab.cards import options
from lab.trial import (
    as_contract,
    audit,
    checksum,
    design,
    domain,
    fingerprint,
    ordered,
    pair,
    save,
)
from verify import Contract, SourceBook

BASE = Path(__file__).resolve().parents[1]


def bind(brief, headers, key="order"):
    # If one column is absent or a date, exception or condition prevented
    # extraction, a human or planner must review the untranslated clause.
    book = SourceBook(brief)
    seen = limits(book, "brief")
    if (
        seen["truncated"]
        or seen["conflicts"]
        or seen["unsupported_units"]
        or not seen["found"]
    ):
        return None
    fields = headers.split(",")
    links = []
    for item in seen["found"]:
        if fields.count(item["subject"]) != 1:
            return None
        links.append(dict(receipt=item["receipt"], field=key + "#/" + item["subject"]))
    rules = compile_limits(book, links)
    return Contract.create(
        "/app",
        book,
        [dict(key=key, path="output/order.csv")],
        rules,
        dict(formula=f'Sum("{key}#/USD","USD")', goal="min"),
    )


def one(c, obs):
    offered = [pair(c, obs[role]["answer"]) for role in PREFIX]
    model_read = as_contract(c, obs["read"]["answer"])
    current = bind(c["brief"], c["header"])
    checks = tabulate(c, current)
    previous = tabulate(c, model_read)
    decisions = {
        "last": (offered[-1], PREFIX),
        "free_read": (choose(previous, offered), ("read", *PREFIX)),
        "bound_read": (choose(checks, offered), PREFIX),
        "free_search": (choose(previous, domain()), ("read",)),
        "bound_search": (choose(checks, domain()), ()),
    }
    truth = options(c)
    target = {k for k, v in truth.items() if v["feasible"]}
    accepted = validity(checks)
    selected = {
        k: {**grade(truth, v), **cost(obs, r)} for k, (v, r) in decisions.items()
    }
    return dict(
        id=c["id"],
        scene=c["scene"],
        group=c["group"],
        mixed=c["mixed"],
        selectors=selected,
        read=int(current is not None),
        checks=len(checks),
        false_accepts=len(accepted - target),
        false_rejections=len(target - accepted),
    )


def replay(model):
    p = BASE / "evidence" / (model + "-run.json")
    ledger = json.loads(p.read_bytes())
    if (
        ledger["model"] != model
        or ledger["pilot"]
        or ledger["design"] != fingerprint(design())
    ):
        raise ValueError("study mismatch")
    rows = []
    for card in ordered():
        obs = ledger["observations"][card["id"]]
        audit(card, model, obs)
        rows.append(one(card, obs))
    mass = sample(rows, 4000)
    summary = {k: breakdown(rows, k) for k in rows[0]["selectors"]}
    stats = {
        k: sum(v[k] for v in rows)
        for k in ("read", "checks", "false_accepts", "false_rejections")
    }
    effects = {
        a + " vs " + b: effect(rows, a, b, mass)
        for a, b in [
            ("bound_read", "last"),
            ("bound_read", "free_read"),
            ("bound_search", "free_search"),
        ]
    }
    return dict(ledger=checksum(p), arms=summary, comparison=effects, constraints=stats)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", type=Path)
    args = p.parse_args()
    output = dict(
        scope="Exploratory, same 64 generated brief templates, selector search and proposals as original study. Grammar written after seeing the experiment. For plain file values, remember to bind units. Perfect results under this template would not establish robust text understanding. The external ledger is distinct from official PLE.",
        design=fingerprint(design()),
        files={
            key: checksum(BASE / key) for key in ("bounds.py", "lab/bound_replay.py")
        },
    )
    for m in ("qwen", "granite"):
        x = output[m] = replay(m)
        print(m, x["constraints"], flush=True)
        for k, v in x["arms"].items():
            print(
                k,
                v["valid"],
                v["unsafe"],
                v["withheld"],
                v["optimal"],
                v["score"],
                flush=True,
            )
        print(x["comparison"]["bound_read vs last"]["valid"])
    if args.write:
        save(args.write, output)
    elif output != json.loads((BASE / "evidence/bound-replay.json").read_bytes()):
        raise ValueError("replay differs from snapshot")
    else:
        print("replay verified")


if __name__ == "__main__":
    main()
