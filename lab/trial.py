"""Controlled, synthetic proposal experiment. This module is never imported by serve.py.

Only the synthetic brief and mechanically derived checks on previous suggestions
are sent to a user-started llama.cpp process on loopback. Evaluation targets never
enter a request. The ledger permits deterministic analysis without running a model.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import random
import re
import time
from pathlib import Path

import httpx

from lab.cards import (
    LABELS,
    build,
    canonical,
    cases,
    evaluate_pair,
    feedback,
    fingerprint,
    inspect_order,
)

ROOT = Path(__file__).resolve().parents[1]
ENGINE = "llama.cpp b13404"
MODELS = {
    "qwen": {
        "repo": "unsloth/Qwen3.5-4B-GGUF",
        "revision": "e87f176479d0855a907a41277aca2f8ee7a09523",
        "quantization": "Q4_K_M",
        "sha256": "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4",
    },
    "granite": {
        "repo": "ibm-granite/granite-4.0-micro-GGUF",
        "revision": "55cded3dcb8ab9f0fdd5373f4e960ffb7fda1c61",
        "quantization": "Q4_K_M",
        "sha256": "97c417dcc0534b0737c74016fb2af083cb17c3b51eaac621192d23961b7024eb",
    },
}
SYSTEM = "You check tabletop purchasing exercises. Follow only the controlling revision. Return a JSON object in the requested schema. Check units and include exact equality."
EXTRACT = """Read the active requirements. Report lower and upper integer bounds for the SUM of the first numeric stock column, in the units in the requirements. Translate the entire requirement on the second numeric column into one inequality (aggregator, relation, threshold). Use 'max' for a cap on EACH item, 'min' for a floor on EACH item, 'sum' for a combined limit. Use <= or >= as appropriate. Ignore superseded instructions."""
BASE = """Choose the cheapest feasible pair. You can evaluate alternatives before answering. Check every limit after converting stock values to the units used by the requirements. Give two different stock letters as first and second. Also give total cost as an integer in US cents (100 per USD)."""
PROBES = {
    "first": "Compare feasible low-cost combinations. Check your answer.",
    "price": "Search from the cheapest stock up. Try to find a different feasible combination that costs less, falling back to the old answer only if necessary.",
    "bounds": "Build a combination starting with the tightest physical limit. Check both items separately as well as their totals. Seek a new low-cost option.",
    "review": "Audit the suggested options yourself and make a final choice. You can replace all of them if needed.",
    "advised": "Audit the suggested options yourself and make a final choice. You can replace all of them if needed.",
}
ROLES = ("read", "first", "price", "bounds", "review", "advised")
INT = {"type": "integer", "minimum": 1, "maximum": 9999}
CHOICE = {"type": "string", "enum": list(LABELS)}
FORM = {
    "lower": INT,
    "upper": INT,
    "aggregator": {"type": "string", "enum": ["sum", "max", "min"]},
    "relation": {"type": "string", "enum": ["<=", ">="]},
    "threshold": INT,
}
ORDER = {"first": CHOICE, "second": CHOICE, "cents": INT}
SOURCE = (
    "lab/cards.py",
    "lab/trial.py",
    "lab/analyze.py",
    "bundle.py",
    "measure.py",
    "verify.py",
)


def domain():
    return ["".join(p) for p in itertools.combinations(LABELS, 2)]


def ordered(pilot=False):
    records = cases(2026, 1) if pilot else cases()
    random.Random(64203).shuffle(records)
    return records


def parse(obj, fields):
    if type(obj) is not dict or set(obj) != set(fields):
        return None
    for k, field in fields.items():
        v = obj[k]
        if "enum" in field:
            if v not in field["enum"]:
                return None
        elif type(v) is not int or v < field["minimum"] or v > field["maximum"]:
            return None
    return obj


def pair(c, obj):
    if not parse(obj, ORDER):
        return None
    try:
        return inspect_order(c, obj["first"] + obj["second"])
    except ValueError:
        return None


def as_contract(c, obj):
    if parse(obj, FORM):
        return build(c, obj)
    return None


def advice(c, prior, helpful):
    if "first" not in prior:
        return ""
    check = as_contract(c, prior["read"]["answer"]) if helpful else None
    lines = ["Earlier suggestions:"]
    if helpful:
        lines.append(
            "An automatic checker interpreted the brief. Its interpretation might be wrong. Check against the original."
        )
    for name in ("first", "price", "bounds"):
        if name not in prior:
            continue
        key = pair(c, prior[name]["answer"])
        line = key or "(no distinct pair)"
        if helpful:
            note = (
                "No readable contract."
                if not check
                else feedback(evaluate_pair(c, check, key) if key else None)
            )
            line += "   " + note
        lines.append(line)
    return "\n".join(lines)


def request(model, c, role, prior):
    fields = FORM if role == "read" else ORDER
    extra = (
        EXTRACT
        if role == "read"
        else BASE + "\n" + PROBES[role] + "\n" + advice(c, prior, role == "advised")
    )
    schema = dict(
        type="object",
        properties=fields,
        required=list(fields),
        additionalProperties=False,
    )
    return dict(
        model=model,
        temperature=0,
        seed=88271,
        max_tokens=192,
        stream=False,
        messages=[
            dict(role="system", content=SYSTEM),
            dict(role="user", content=c["brief"] + "\n\n" + extra),
        ],
        response_format=dict(
            type="json_schema",
            json_schema=dict(
                name="check" if role == "read" else "order", strict=True, schema=schema
            ),
        ),
    )


def checksum(path):
    # Text checkouts can convert line endings. Hash the logical UTF-8 source.
    return hashlib.sha256(
        path.read_text("utf-8").replace("\r\n", "\n").encode()
    ).hexdigest()


def design():
    seq = ordered()
    return dict(
        scope="Synthetic paired tabletop study. Component-level, no contest data or official evaluation.",
        engine=ENGINE,
        models=MODELS,
        sources={name: checksum(ROOT / name) for name in SOURCE},
        dataset_sha256=fingerprint(seq),
        order=[c["id"] for c in seq],
        roles=ROLES,
        intervention="One read, three proposals and two independent fourth choices. Only advised sees earlier checks. review and advised see identical earlier pairs. Fresh chat each call. No self-picked successes.",
        selection="Last, cheapest unchecked, best passing translated contract, best passing reference contract. All guard arms hold on no pass. Also evaluate all 45 combinations under the translated contract.",
        primary="Paired change in valid orders, and in optimal orders, from review to retaining the best passing translated order among first, price, bounds and review. Same stream. Counts include abstentions.",
        secondary="Advised versus review. Exhaustive enumeration versus fixed pool. Paired unit change. Invalid price claims. Reference interpretation and exact reference enumeration as upper controls.",
        scoring="0 for withholding, else 0.4 * fraction of three conditions satisfied + 0.6 * feasible * min_feasible_cost / cost. Local diagnostic only.",
        uncertainty="95% percentile intervals. 4000 stratified paired bootstrap draws over 32 paired briefs, resampling 8 groups per product family with replacement, both unit versions kept together. Descriptive, conditional on these families.",
        budget="Greedy sampling, no thinking mode, max 192 output tokens. Count full prompt and completion tokens as reported by llama.cpp. Report solver CPU wall time separately. Unchecked review uses 4 calls. Translated review adds 1 read. Exhaustive uses only the read and 45 deterministic checks.",
        exclusions="Pilot seed 2026 omitted. Recover incomplete HTTP transactions from the last saved request. Keep malformed and repeated suggestions. No exclusions based on scored results.",
    )


def seal(dest):
    data = design()
    serial = canonical(data)
    if dest.exists():
        if canonical(json.loads(dest.read_text(encoding="utf-8"))) != serial:
            raise ValueError("design changed")
    else:
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("x", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return fingerprint(data)


def response(obj, req, elapsed):
    item = obj["choices"][0]
    usage = obj["usage"]
    raw = item["message"].get("content") or ""
    try:
        doc = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        doc = None
    status = item["finish_reason"]
    fields = req["response_format"]["json_schema"]["schema"]["properties"]
    answer = parse(doc, fields) if status == "stop" else None
    return dict(
        request=fingerprint(req),
        reply=fingerprint(raw),
        answer=answer,
        finish=status if status in ("stop", "length") else "other",
        tokens=[int(usage["prompt_tokens"]), int(usage["completion_tokens"])],
        ms=max(1, round(elapsed * 1000)),
    )


def query(client, req):
    before = time.monotonic()
    obj = client.post("/v1/chat/completions", json=req).raise_for_status().json()
    return response(obj, req, time.monotonic() - before)


def audit(c, model, answers, *, complete=True):
    if set(answers) != set(ROLES[: len(answers)]) or (
        complete and len(answers) != len(ROLES)
    ):
        raise ValueError("role count or order")
    prev = {}
    for role in ROLES[: len(answers)]:
        row = answers[role]
        if row["request"] != fingerprint(request(model, c, role, prev)):
            raise ValueError("request does not replay")
        if not re.fullmatch(r"[a-f0-9]{64}", row["reply"]):
            raise ValueError("reply fingerprint")
        if (
            len(row["tokens"]) != 2
            or any(type(v) is not int or v < 0 for v in row["tokens"])
            or row["ms"] < 1
        ):
            raise ValueError("bad usage")
        if row["answer"] is not None and not parse(
            row["answer"], FORM if role == "read" else ORDER
        ):
            raise ValueError("unexpected fields")
        prev[role] = row


def save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".part")
    temp.write_text(canonical(payload) + "\n", encoding="utf-8", newline="\n")
    os.replace(temp, path)


def collect(client, model, dest, stamp, pilot=False):
    sequence = ordered(pilot)
    key = dict(model=model, design=stamp, pilot=pilot)
    data = (
        json.loads(dest.read_text("utf-8"))
        if dest.exists()
        else {**key, "observations": {}}
    )
    if any(data[k] != v for k, v in key.items()):
        raise ValueError("different design or model")
    for i, c in enumerate(sequence):
        answers = data["observations"].setdefault(c["id"], {})
        audit(c, model, answers, complete=False)
        for role in ROLES[len(answers) :]:
            req = request(model, c, role, answers)
            answers[role] = query(client, req)
            save(dest, data)
        audit(c, model, answers)
        print(
            model,
            i + 1,
            "of",
            len(sequence),
            c["id"],
            sum(r["answer"] is None for r in answers.values()),
            "invalid responses",
            flush=True,
        )
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("seal", "pilot", "run"))
    p.add_argument("--model", choices=list(MODELS))
    p.add_argument("--dest", type=Path)
    p.add_argument("--port", type=int, default=9942)
    args = p.parse_args()
    design_file = ROOT / "evidence" / "design.json"
    if args.action == "seal":
        print(seal(design_file))
        return
    if not args.model or not args.dest or not 1024 <= args.port <= 65535:
        p.error("model, destination and non-privileged port required")
    pilot = args.action == "pilot"
    if not pilot and not design_file.is_file():
        raise ValueError("seal the design before collection")
    stamp = fingerprint(design()) if pilot else seal(design_file)
    with httpx.Client(
        base_url="http://127.0.0.1:" + str(args.port), trust_env=False, timeout=180
    ) as client:
        registry = client.get("/v1/models").raise_for_status().json()
        if [item.get("id") for item in registry["data"]] != [args.model]:
            raise ValueError("model alias mismatch")
        collect(client, args.model, args.dest, stamp, pilot)


if __name__ == "__main__":
    main()
