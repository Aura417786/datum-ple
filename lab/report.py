"""Audit the paired native-tool transfer ledgers without loading a model.

Run on a normal checkout and, optionally, point to both measured revisions
for independent verification of their runtime source hashes.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from math import comb
from pathlib import Path

from lab.transfer import CASES, design
from lab.trial import checksum, fingerprint, save

ROOT = Path(__file__).resolve().parents[1]


def require(test, msg):
    if not test:
        raise ValueError(msg)


def read(path):
    return json.loads(Path(path).read_bytes())


def check(d, model, arm, sources, protocol):
    require(d["model"] == model and d["arm"] == arm, "wrong model or run")
    require(d["kit"] is True and d["protocol"] == fingerprint(protocol), "protocol")
    require(
        d["driver"] == checksum(ROOT / "lab/transfer.py"), "transfer driver changed"
    )
    require(d["sources"] == sources, "runtime differs between ledgers")
    records = d["runs"]
    require(
        [x["case"] for x in records] == protocol["order"],
        "incomplete or reordered probes",
    )
    for r in records:
        g, frames = r["grade"], r["frames"]
        require(
            g["ok"]
            is (
                g["content"]
                and g["targets"]
                and frames.get("done") == 1
                and not frames.get("error")
            ),
            "grade vs done frame",
        )
        require(
            all(
                isinstance(r[k], int) and r[k] >= 0
                for k in ("input", "output", "cache")
            ),
            "token data",
        )
        require(r["input"] >= r["cache"] and r["elapsed"] >= 0, "usage or timing")
        if g["targets"]:
            require(set(g["sha256"]) == set(CASES[r["case"]][2]), "missing digest")
    return records


def describe(runs, protocol):
    values = [x["grade"]["ok"] for x in runs]
    n = protocol["per_group"]
    output = dict(total=len(runs), passed=sum(values))
    output["passed_by_group"] = {
        g: sum(values[i * n : (i + 1) * n]) for i, g in enumerate(protocol["groups"])
    }
    output["seconds"] = round(sum(r["elapsed"] for r in runs), 3)
    for k in ["input", "output", "cache"]:
        output[k] = sum(r[k] for r in runs)
    output["uncached"] = output["input"] - output["cache"]
    failures = Counter()
    for x in runs:
        if x["grade"]["ok"]:
            continue
        if x["frames"].get("done") != 1 or x["frames"].get("error"):
            kind = "no clean completion"
        elif not x["grade"]["targets"]:
            kind = "file set"
        elif not CASES[x["case"]][2]:
            kind = "final reply"
        else:
            kind = "file contents"
        failures[kind] += 1
    output["first_failure"] = dict(failures)
    return output


def paired(first, second):
    a = [x["case"] for x in first]
    require(a == [x["case"] for x in second], "unpaired comparison")
    diff = [
        int(y["grade"]["ok"]) - int(x["grade"]["ok"])
        for x, y in zip(first, second, strict=True)
    ]
    lost = [k for k, d in zip(a, diff, strict=True) if d == -1]
    won = [k for k, d in zip(a, diff, strict=True) if d == 1]
    n = len(won) + len(lost)
    p = 2 * sum(comb(n, i) for i in range(min(len(won), len(lost)) + 1)) / (2**n)
    return dict(net=sum(diff), gained=won, lost=lost, exact_sign_two_sided=min(1.0, p))


def report(base=ROOT / "evidence", ref=None):
    protocol = read(base / "transfer-design.json")
    require(protocol == design(), "change to the 16 prompts, checks or design")
    result = {
        "design": fingerprint(protocol),
        "scope": "Authored probes. Exact sign tests are descriptive. Related tasks, only one run per condition, no multiplicity correction. No PLE score.",
    }
    for m in protocol["models"]:
        run = {}
        statement = {}
        for arm in protocol["arms"]:
            filename = base / f"{m}-{arm}.json"
            ledger = read(filename)
            source = read(
                base / (m + ("-short" if arm == "short" else "") + "-smoke.json")
            )["sources"]
            if ref and arm in ref:
                folder = Path(ref[arm])
                match = {p.name: checksum(p) for p in sorted(folder.glob("*.py"))}
                for name in ("smoke", "wire", "space"):
                    k = f"lab/{name}.py"
                    match[k] = checksum(folder / k)
                require(source == match, arm + " checkout differs")
            run[arm] = check(ledger, m, arm, source, protocol)
            statement[arm] = {
                **describe(run[arm], protocol),
                "ledger": checksum(filename),
                "source_set": fingerprint(source),
            }
        statement["change"] = paired(run["baseline"], run["short"])
        result[m] = statement
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", type=Path)
    p.add_argument("--short", type=Path)
    p.add_argument("--write", type=Path)
    args = p.parse_args()
    d = report(
        ref={k: v for k, v in vars(args).items() if k in ("baseline", "short") and v}
    )
    if args.write:
        save(args.write, d)
    else:
        require(
            d == read(ROOT / "evidence/transfer-summary.json"),
            "published summary differs",
        )
    for m in ("qwen", "granite"):
        print(m, d[m]["change"], flush=True)
        for arm in ("baseline", "short"):
            x = d[m][arm]
            print(arm, x["passed"], x["output"], x["uncached"], x["first_failure"])


if __name__ == "__main__":
    main()
