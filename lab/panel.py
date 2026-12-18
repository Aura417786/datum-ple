"""Matched native-tool comparison across checkouts. Authored tasks only."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    # Keep the model-facing runtime from the specified working directory.
    sys.path.insert(0, str(Path.cwd().resolve()))
from lab import smoke
from lab.offline import engine
from lab.trial import checksum, fingerprint, save

if __name__ == "__main__" and HERE != Path.cwd().resolve():
    sys.path.insert(1, str(HERE / "lab"))
    from specimens import REF, design, grade, questions
else:
    from lab.specimens import REF, design, grade, questions


def emit():
    return {
        "protocol": design(),
        "driver": checksum(Path(__file__)),
        "cases": checksum(HERE / "lab/specimens.py"),
    }


def hashes(folder):
    paths = [
        *sorted(folder.glob("*.py")),
        *(
            folder / "lab" / n
            for n in ("smoke.py", "space.py", "wire.py", "transfer.py")
        ),
    ]
    return {f.relative_to(folder).as_posix(): checksum(f) for f in paths}


def matched(runs, model, arm):
    head = runs.get("protocol")
    meta = emit()
    if head != fingerprint(meta) or runs["model"] != model or runs["arm"] != arm:
        raise ValueError("incompatible panel")
    rows = runs["runs"]
    if [x["case"] for x in rows] != meta["protocol"]["order"]:
        raise ValueError("incomplete panel")
    for r in rows:
        g = r["grade"]
        if g["ok"] != (
            all(g[t] for t in ("targets", "content", "opened", "intact"))
            and r["frames"].get("done") == 1
            and not r["frames"].get("error")
        ):
            raise ValueError("inconsistent assessment")
    return rows


async def attempt(cli, kit):
    source = Path.cwd().resolve()
    plan = emit()
    info = dict(
        model=cli.model,
        arm=cli.arm,
        kit=True,
        protocol=fingerprint(plan),
        sources=hashes(source),
    )
    dest = cli.out / (cli.model + "-panel-" + cli.arm + ".json")
    d = json.loads(dest.read_bytes()) if dest.is_file() else {**info, "runs": []}
    if any(d.get(k) != v for k, v in info.items()):
        raise ValueError("incompatible run")
    seq = questions()
    prior = [row["case"] for row in d["runs"]]
    if prior != plan["protocol"]["order"][: len(prior)]:
        raise ValueError("partial run reordered")
    for spec in seq[len(prior) :]:
        k = spec["name"]
        disk = smoke.Space()
        disk.files.update({REF + p: v.encode() for p, v in spec["inputs"].items()})

        def check(name, files, final, _seen, spec=spec, disk=disk):
            if name != spec["name"] or files is not disk.files:
                raise ValueError("unexpected probe")
            return grade(spec, disk, final)

        with (
            patch.object(smoke, "Space", return_value=disk),
            patch.object(smoke, "items", return_value={k: spec["task"]}),
            patch.object(smoke, "check", check),
        ):
            row = await smoke.run_one(k, cli.model, cli.port, kit)
        d["runs"].append(row)
        save(dest, d)
        print(
            cli.model, cli.arm, k, int(row["grade"]["ok"]), row["elapsed"], flush=True
        )
    matched(d, cli.model, cli.arm)


def start(cli):
    roots = dict(short=cli.short.resolve(strict=True), bound=HERE)
    folder = cli.out.resolve()
    if any(folder.is_relative_to(r) for r in roots.values()):
        raise ValueError("results must be outside both trees")
    spec = emit()
    if spec != json.loads((HERE / "evidence/panel-design.json").read_bytes()):
        raise ValueError("changed design")
    order = spec["protocol"]["arms"]
    if cli.model == "granite":
        order = order[::-1]
    for name in order:
        with engine(
            cli.model, cli.llama, cli.weights, folder / "private", cli.port, gpu=99
        ):
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-u",
                    str(Path(__file__).resolve()),
                    "arm",
                    "--out",
                    str(folder),
                    "--model",
                    cli.model,
                    "--arm",
                    name,
                    "--kit",
                    str(cli.kit.resolve(strict=True)),
                    "--port",
                    str(cli.port),
                ],
                cwd=roots[name],
                check=True,
            )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["design", "arm", "run"])
    p.add_argument("--llama", type=Path)
    p.add_argument("--weights", type=Path)
    p.add_argument("--kit", type=Path)
    p.add_argument("--short", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--port", type=int, default=9942)
    p.add_argument("--model", choices=["qwen", "granite"])
    p.add_argument("--arm", choices=["short", "bound"])
    cli = p.parse_args()
    if cli.mode == "design":
        data = emit()
        print(fingerprint(data))
        save(cli.out, data)
    elif cli.mode == "arm":
        sys.path.insert(0, str(cli.kit.resolve(strict=True)))
        from kit import protocol

        asyncio.run(attempt(cli, protocol))
    else:
        start(cli)


if __name__ == "__main__":
    main()
