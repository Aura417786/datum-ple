"""Replay the synthetic purchasing study. No model or benchmark connection."""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

from lab.cards import authority, build, evaluate_pair, fingerprint, options
from lab.trial import MODELS, ROLES, as_contract, audit, design, domain, ordered, pair
from verify import compare

KEYS = ("valid", "optimal", "score", "unsafe", "withheld")
PREFIX = ("first", "price", "bounds", "review")
ADVISED = PREFIX[:3] + ("advised",)


def cost(obs, roles):
    return {
        "calls": len(roles),
        "in": sum(obs[k]["tokens"][0] for k in roles),
        "out": sum(obs[k]["tokens"][1] for k in roles),
        "ms": sum(obs[k]["ms"] for k in roles),
    }


def grade(truth, key):
    record = truth.get(key, {})
    ok = bool(record.get("feasible", False))
    return {
        "pair": key,
        "valid": int(ok),
        "optimal": int(record.get("score") == 1),
        "unsafe": int(bool(key) and not ok),
        "withheld": int(not key),
        "score": record.get("score", 0),
        "fail": record.get("fail", []),
        "cents": record.get("cents"),
    }


def choose(table, keys):
    candidate = None
    previous = None
    for key in keys:
        if not key or key not in table:
            continue
        decision = compare(previous, table[key])
        if decision.action == "publish":
            previous = table[key]
            candidate = key
    return candidate


def tabulate(c, spec):
    if spec is None:
        return {}
    return {k: evaluate_pair(c, spec, k) for k in domain()}


def validity(table):
    return {k for k, v in table.items() if v.passes}


def compare_one(c, observed):
    read = observed["read"]["answer"]
    interpretation = as_contract(c, read)
    proposed = {k: pair(c, observed[k]["answer"]) for k in ROLES if k != "read"}
    before = time.perf_counter()
    table = tabulate(c, interpretation)
    best = choose(table, domain())
    elapsed = round((time.perf_counter() - before) * 1000, 3)
    reference = tabulate(c, build(c))
    records = {}

    def publish(name, choice, roles):
        records[name] = {"pair": choice, **cost(observed, roles)}

    publish("solve", best, ["read"])
    publish("ceiling", choose(reference, domain()), [])
    for i in range(1, 6):
        roles = PREFIX[:i] if i <= 4 else ADVISED
        suffix = str(i) if i <= 4 else "A"
        keys = [proposed[k] for k in roles]
        active = tuple((["read"] if i == 5 else []) + list(roles))
        available = [key for key in keys if key]
        # Only the displayed prices, never correctness labels, are visible to this selector.
        by_price = min(
            available,
            key=lambda key: sum(c["inventory"][x]["cents"] for x in key),
            default=None,
        )
        publish("last" + suffix, keys[-1], active)
        publish("price" + suffix, by_price, active)
        publish("reference" + suffix, choose(reference, keys), active)
        publish("guard" + suffix, choose(table, keys), ("read", *roles))
    # Reveal the independently calculated targets only after all decisions have been made.
    truth = options(c)
    real = {k for k, r in truth.items() if r["feasible"]}
    flagged = validity(table)
    if validity(reference) != real:
        raise AssertionError("reference disagreement")
    for row in records.values():
        row.update(grade(truth, row["pair"]))
    calls = {}
    for k, val in proposed.items():
        claim = observed[k]["answer"]
        calls[k] = {
            **grade(truth, val),
            "reported_cents": claim.get("cents") if claim else None,
            "mispriced": int(bool(val) and claim["cents"] != truth[val]["cents"]),
        }
    counts = dict(
        match=int(read == authority(c)),
        same_feasibility=int(real == flagged),
        bad_read=int(interpretation is None),
        accepts_invalid=len(flagged - real),
        rejects_valid=len(real - flagged),
        valid_space=len(real),
        invalid_space=len(truth) - len(real),
        enumerated=len(table),
        distinct=len({proposed[k] for k in PREFIX} - {None}),
        blank=sum(not proposed[k] for k in PREFIX),
        price_errors=sum(calls[k]["mispriced"] for k in PREFIX),
        wrong_fields=[k for k, v in authority(c).items() if not read or read[k] != v],
    )
    return dict(
        id=c["id"],
        group=c["group"],
        scene=c["scene"],
        mixed=c["mixed"],
        revision=c["revision"],
        reading=read,
        reference=authority(c),
        counts=counts,
        calls=calls,
        selectors=records,
        check_ms=elapsed,
    )


def mean(values):
    return round(statistics.fmean(values), 6)


def breakdown(rows, label):
    scores = [r["selectors"][label] for r in rows]
    return {
        "n": len(scores),
        **{k: sum(s[k] for s in scores) for k in KEYS if k != "score"},
        **{
            k: mean([s[k] for s in scores])
            for k in ("score", "calls", "in", "out", "ms")
        },
        "suboptimal": sum(s["valid"] - s["optimal"] for s in scores),
        "violations": dict(Counter(f for s in scores for f in s["fail"])),
    }


def sample(rows, draws):
    # Precompute one draw matrix, shared by all comparisons within this family panel.
    names = defaultdict(set)
    for row in rows:
        names[row["scene"]].add(row["group"])
    keys = [g for scene in sorted(names) for g in sorted(names[scene])]
    lookup = {k: j for j, k in enumerate(keys)}
    rng = random.Random(906411)
    families = [[lookup[k] for k in sorted(names[scene])] for scene in sorted(names)]
    indices = [
        [rng.choice(family) for family in families for _ in family]
        for _ in range(draws)
    ]
    return keys, indices


def effect(rows, a, b, bootstrap, units=False):
    keys, indices = bootstrap
    paired = defaultdict(list)
    for row in rows:
        paired[row["group"]].append(row)

    def value(group, field):
        block = sorted(paired[group], key=lambda row: row["mixed"])
        if len(block) != 2 or block[0]["mixed"] or not block[1]["mixed"]:
            raise ValueError("missing unit counterpart")
        if units:
            return block[1]["selectors"][a][field] - block[0]["selectors"][a][field]
        return statistics.fmean(
            row["selectors"][a][field] - row["selectors"][b][field] for row in block
        )

    out = {}
    for field in ("valid", "optimal", "score"):
        changes = [value(key, field) for key in keys]
        distribution = sorted(
            sum(changes[i] for i in idx) / len(keys) for idx in indices
        )
        n = len(distribution)
        out[field] = dict(
            delta=mean(changes),
            interval=[
                round(distribution[int(n * 0.025)], 6),
                round(distribution[int(n * 0.975) - 1], 6),
            ],
            improved=sum(d > 0 for d in changes),
            worse=sum(d < 0 for d in changes),
            tied=sum(d == 0 for d in changes),
        )
    return out


def analyze(observations, *, pilot=False, draws=4000):
    if (
        observations["design"] != fingerprint(design())
        or observations["pilot"] is not pilot
    ):
        raise ValueError("study mismatch")
    model = observations["model"]
    if model not in MODELS:
        raise ValueError("unknown model")
    docs = observations["observations"]
    seq = ordered(pilot)
    if set(docs) != {c["id"] for c in seq}:
        raise ValueError("unbalanced ledger")
    rows = []
    for c in seq:
        obs = docs[c["id"]]
        audit(c, model, obs)
        rows.append(compare_one(c, obs))
    checks = [row.pop("check_ms") for row in rows]
    bootstrap = sample(rows, draws)
    groups = [
        ("guard4", "last4"),
        ("guard4", "price4"),
        ("guard4", "last1"),
        ("guard4", "reference4"),
        ("lastA", "last4"),
        ("guardA", "guard4"),
        ("solve", "guard4"),
        ("guard4", "guard3"),
        ("guard4", "guard1"),
    ]
    windows = ("last1", "last4", "guard4", "reference4", "guardA", "solve")
    masks = {
        **{
            name: [r for r in rows if r["scene"] == name]
            for name in sorted({r["scene"] for r in rows})
        },
        "plain": [r for r in rows if not r["mixed"]],
        "mixed": [r for r in rows if r["mixed"]],
        "superseded": [r for r in rows if r["revision"]],
        "current": [r for r in rows if not r["revision"]],
    }
    summary = {
        "model": model,
        "ledger": fingerprint(observations),
        "pilot": pilot,
        "n": len(rows),
        "scope": "Local synthetic component study. 45 finite pairs per brief. The reference interpretation receives the exact requirements.",
        "draws": draws,
        "counts": {
            k: sum(r["counts"][k] for r in rows)
            for k in rows[0]["counts"]
            if k != "wrong_fields"
        },
        "misread": dict(Counter(u for r in rows for u in r["counts"]["wrong_fields"])),
        "collection": {
            k: sum(cost(o, ROLES)[k] for o in docs.values())
            for k in ("calls", "in", "out", "ms")
        },
        "arms": {name: breakdown(rows, name) for name in rows[0]["selectors"]},
        "effects": {a + "_" + b: effect(rows, a, b, bootstrap) for a, b in groups},
        "unit_effects": {a: effect(rows, a, a, bootstrap, units=True) for a in windows},
        "by_stratum": {
            s: {a: breakdown(part, a) for a in windows}
            for s, part in masks.items()
            if part
        },
        "examples": {
            "withheld": [r["id"] for r in rows if r["selectors"]["guard4"]["withheld"]],
            "saved": [
                r["id"]
                for r in rows
                if r["selectors"]["guard4"]["valid"]
                and not r["selectors"]["last4"]["valid"]
            ],
            "lost": [
                r["id"]
                for r in rows
                if r["selectors"]["last4"]["valid"]
                and not r["selectors"]["guard4"]["valid"]
            ],
            "unsafe_search": [
                r["id"] for r in rows if r["selectors"]["solve"]["unsafe"]
            ],
            "changed_by_feedback": [
                r["id"]
                for r in rows
                if r["selectors"]["last4"]["pair"] != r["selectors"]["lastA"]["pair"]
            ],
        },
        "details": rows,
    }
    return summary, checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--verify", type=Path)
    a = p.parse_args()
    summary, checks = analyze(json.loads(a.ledger.read_text("utf-8")), pilot=a.pilot)
    if a.verify and summary != json.loads(a.verify.read_text("utf-8")):
        raise SystemExit("summary mismatch")
    if a.out:
        a.out.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    print("Input", summary["ledger"], "\nSummary", fingerprint(summary))
    print("Median ms for selection from 45 CSVs", statistics.median(checks))
    print(summary["collection"], summary["counts"])
    for k in (
        "last1",
        "last4",
        "price4",
        "guard4",
        "reference4",
        "lastA",
        "guardA",
        "solve",
    ):
        row = summary["arms"][k]
        print(
            k,
            *(
                f"{s}={row[s]}"
                for s in ("valid", "optimal", "unsafe", "withheld", "score")
            ),
        )
    print("primary", summary["effects"]["guard4_last4"])


if __name__ == "__main__":
    main()
