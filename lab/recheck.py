"""Re-run development probes on another revision. This is not fresh evaluation."""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import patch

from lab import smoke
from lab.offline import engine
from lab.transfer import CASES, checks
from lab.trial import MODELS, checksum, fingerprint, save

ROOT = Path(__file__).resolve().parents[1]


async def run(name, port, kit, path, suite):
    cases = smoke.items() if suite == "smoke" else {k: v[0] for k, v in CASES.items()}
    tests = smoke.check if suite == "smoke" else checks
    sources = {f.name: checksum(f) for f in sorted(ROOT.glob("*.py"))}
    for f in ("smoke", "space", "wire", "transfer", "recheck"):
        sources[f"lab/{f}.py"] = checksum(ROOT / "lab" / f"{f}.py")
    head = dict(
        sources=sources,
        model=name,
        kit=True,
        inputs=fingerprint(cases),
        scope=f"Reused {suite} checks after interventions. Development, no PLE data.",
    )
    data = json.loads(path.read_bytes()) if path.exists() else {**head, "runs": []}
    done = [r["case"] for r in data["runs"]]
    if (
        any(data.get(k) != v for k, v in head.items())
        or list(cases)[: len(done)] != done
    ):
        raise ValueError("checkpoint mismatch")
    with (
        patch.object(smoke, "items", lambda: cases),
        patch.object(smoke, "check", tests),
    ):
        for key in list(cases)[len(done) :]:
            row = await smoke.run_one(key, name, port, kit)
            data["runs"].append(row)
            save(path, data)
            print(name, suite, key, row["grade"]["ok"], row["elapsed"], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--llama", type=Path, required=True)
    cli.add_argument("--weights", type=Path, required=True)
    cli.add_argument("--kit", type=Path, required=True)
    cli.add_argument("--model", choices=list(MODELS), required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--port", type=int, default=9942)
    a = cli.parse_args()
    sys.path.insert(0, str(a.kit.resolve(strict=True)))
    from kit import protocol

    if a.out.resolve().is_relative_to(ROOT):
        raise ValueError("choose an external folder for output")
    for suite in ("transfer", "smoke"):
        dest = a.out / (a.model + "-recheck-" + suite + ".json")
        with engine(a.model, a.llama, a.weights, a.out / "private", a.port, gpu=99):
            asyncio.run(run(a.model, a.port, protocol, dest, suite))
