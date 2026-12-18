"""Paired model-shop exercises. No benchmark data, task identifiers or official scores.

The reference calculation uses integer arithmetic on source quantities. Separately,
Datum validates a concrete two-row CSV using its decimal units and field language.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import random
from decimal import Decimal

from bundle import Files
from verify import Contract, SourceBook

# title, first attribute, canonical unit, alternate unit/factor, second attribute,
# second reference and alternate, aggregation, relation.
SCENES = [
    ("gallery", "width", "mm", "cm", 10, "height", "mm", "m", 1000, "max", "<="),
    ("playback", "duration", "ms", "s", 1000, "energy", "J", "kJ", 1000, "sum", "<="),
    (
        "tiles",
        "mass",
        "g",
        "kg",
        1000,
        "area",
        "cm^2",
        "mm^2",
        Decimal("0.01"),
        "min",
        ">=",
    ),
    (
        "samples",
        "volume",
        "mL",
        "L",
        1000,
        "length",
        "cm",
        "mm",
        Decimal("0.1"),
        "sum",
        ">=",
    ),
]
LABELS = "ABCDEFGHIJ"


def canonical(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(o):
    return hashlib.sha256(canonical(o).encode()).hexdigest()


def inspect_order(case, pair):
    if (
        not isinstance(pair, str)
        or len(pair) != 2
        or pair[0] == pair[1]
        or not set(pair) <= set(case["inventory"])
    ):
        raise ValueError("two distinct stock ids required")
    return "".join(sorted(pair))


def authority(case):
    return {
        "lower": case["lower"],
        "upper": case["upper"],
        "aggregator": case["aggregate"],
        "relation": case["relation"],
        "threshold": case["threshold"],
    }


def _condition(c, pair):
    a, b = (c["inventory"][p] for p in inspect_order(c, pair))
    x = a["x"] + b["x"]
    y = [a["y"], b["y"]]
    measured = {"min": min, "max": max, "sum": sum}[c["aggregate"]](y)
    last = (
        measured <= c["threshold"]
        if c["relation"] == "<="
        else measured >= c["threshold"]
    )
    failures = [
        k
        for k, ok in zip(
            ("floor", "ceiling", "other"),
            (x >= c["lower"], x <= c["upper"], last),
            strict=True,
        )
        if not ok
    ]
    return {
        "fail": failures,
        "cents": a["cents"] + b["cents"],
        "feasible": not failures,
    }


def options(c):
    all_pairs = {
        "".join(p): _condition(c, "".join(p)) for p in itertools.combinations(LABELS, 2)
    }
    optimum = min(item["cents"] for item in all_pairs.values() if item["feasible"])
    for item in all_pairs.values():
        fraction = (3 - len(item["fail"])) / 3
        item.update(
            score=round(
                0.4 * fraction
                + (0.6 * optimum / item["cents"] if item["feasible"] else 0),
                10,
            )
        )
    return all_pairs


def judge(case, pair):
    return options(case)[inspect_order(case, pair)]


def _value(n, unit, alt, step, convert):
    magnitude = Decimal(n) / Decimal(step) if convert else Decimal(n)
    return f"{magnitude:f} {alt if convert else unit}"


def _scene(seed, idx, k):
    title, x, xunit, xa, xf, y, yunit, ya, yf, aggregate, relation = SCENES[idx]
    group = f"{title}-{seed}-{k:02d}"
    rng = random.Random(group)
    for _attempt in range(300):
        base = rng.randint(100, 160)
        limit = base + rng.randint(28, 54)
        guard = rng.randint(55, 100) * (2 if aggregate == "sum" else 1)
        raw = {
            id_: {"x": rng.randint(32, 111), "y": rng.randint(30, 116)}
            for id_ in LABELS
        }
        partial = dict(
            inventory=raw,
            lower=base,
            upper=limit,
            aggregate=aggregate,
            threshold=guard,
            relation=relation,
        )
        for row in raw.values():
            row["cents"] = 1
        space = [
            _condition(partial, "".join(p)) for p in itertools.combinations(LABELS, 2)
        ]
        n = sum(int(r["feasible"]) for r in space)
        if 4 <= n <= 17 and all(
            any(name in v["fail"] for v in space)
            for name in ("floor", "ceiling", "other")
        ):
            break
    else:
        raise RuntimeError("could not construct an informative range")
    # Prices are sampled after accepting the geometry. No filtering on which choice wins.
    for label, cents in zip(
        LABELS, rng.sample(range(115, 1964), len(LABELS)), strict=True
    ):
        raw[label]["cents"] = cents
    marks = rng.sample(range(len(raw)), 5)
    marks2 = rng.sample(range(len(raw)), 5)
    clauses = [
        f"Total {x} must be at least {base} {xunit}.",
        f"Total {x} must not exceed {limit} {xunit}.",
        "",
    ]
    # Make 'each' unambiguous to both human readers and the formula translator.
    if aggregate != "sum":
        clauses[2] = (
            f"Each {y} must be {'at least' if relation == '>=' else 'at most'} {guard} {yunit}."
        )
    else:
        clauses[2] = (
            f"Combined {y} must be {'at least' if relation == '>=' else 'at most'} {guard} {yunit}."
        )
    display = clauses.copy()
    rng.shuffle(display)
    revision = (
        f"Revision A (superseded). Previous minimum total {x} was {base - 15} {xunit}.\n"
        if k % 2
        else ""
    )
    revision += "Revision B is controlling.\n" + "\n".join(display)
    header = "id," + x + "," + y + ",USD"
    for mixed in (False, True):
        rows = {}
        for j, (label, entry) in enumerate(raw.items()):
            left = _value(entry["x"], xunit, xa, xf, mixed and j in marks)
            right = _value(entry["y"], yunit, ya, yf, mixed and j in marks2)
            rows[label] = f"{label},{left},{right},{entry['cents'] / 100:.2f}"
        brief = (
            f"Tabletop {title} exercise. Select exactly two different stock IDs. One of each. Minimize the total cost in USD. "
            "There are no other charges. Use the indicated units. Bounds include equality.\n"
            + revision
            + "\nStock list\n"
            + header
            + "\n"
            + "\n".join(rows.values())
        )
        yield {
            **partial,
            "group": group,
            "scene": title,
            "id": group + ("-mixed" if mixed else "-plain"),
            "mixed": mixed,
            "volume": n,
            "x": x,
            "y": y,
            "xunit": xunit,
            "yunit": yunit,
            "quotes": clauses,
            "header": header,
            "rows": rows,
            "brief": brief,
            "revision": bool(k % 2),
        }


def cases(seed=818031, groups=8):
    return [c for i in range(4) for k in range(groups) for c in _scene(seed, i, k)]


def build(c, translated=None):
    """The scripted contract is a measured upper control. Optionally supply a model interpretation."""
    d = authority(c) if translated is None else translated
    agg = {"min": "Min", "max": "Max", "sum": "Sum"}.get(d["aggregator"])
    if (
        not agg
        or d["relation"] not in (">=", "<=")
        or any(
            type(d[k]) is not int or not 1 <= d[k] <= 9999
            for k in ("lower", "upper", "threshold")
        )
    ):
        raise ValueError("ill-formed interpretation")
    left = f'Sum("order#/{c["x"]}","{c["xunit"]}")'
    right = f'{agg}("order#/{c["y"]}","{c["yunit"]}")'
    expr = [
        f'{left} >= Q({d["lower"]},"{c["xunit"]}")',
        f'{left} <= Q({d["upper"]},"{c["xunit"]}")',
        f'{right} {d["relation"]} Q({d["threshold"]},"{c["yunit"]}")',
    ]
    rules = [
        dict(id=name, test=test, source="brief", quote=quote)
        for name, test, quote in zip(
            ("floor", "ceiling", "other"), expr, c["quotes"], strict=True
        )
    ]
    return Contract.create(
        "/app",
        SourceBook(c["brief"]),
        [{"key": "order", "path": "output/order.csv"}],
        rules,
        {"formula": 'Sum("order#/USD","USD")', "goal": "min"},
    )


def evaluate_pair(case, spec, pair):
    key = inspect_order(case, pair)
    raw = "\n".join([case["header"], *(case["rows"][name] for name in key)]) + "\n"
    return spec.rate(Files(spec.paths, {"order": raw.encode()}))


def feedback(data):
    if data is None:
        return "No readable pair."
    report = data.result()
    if report["fail"]:
        return "Fails the checked requirements. " + canonical(report["fail"])
    return "Passes the checked requirements. Cost " + str(report["value_SI"]) + "."
