"""Run a matched pair locally using two checked-out revisions. No competition data."""

import argparse
import subprocess
import sys
from pathlib import Path

from lab.offline import engine
from lab.transfer import design
from lab.trial import MODELS, fingerprint

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--kit", type=Path)
    p.add_argument("--llama", type=Path, required=True)
    p.add_argument("--weights", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--model", choices=list(MODELS), required=True)
    p.add_argument("--port", type=int, default=9942)
    p.add_argument("--gpu-layers", type=int, default=99)
    args = p.parse_args()
    baseline = args.baseline.resolve(strict=True)
    root = args.out.resolve()
    if root.is_relative_to(ROOT) or root.is_relative_to(baseline):
        p.error("use a separate output folder")
    roots = {"short": ROOT, "baseline": baseline}
    order = ["baseline", "short"] if args.model == "qwen" else ["short", "baseline"]
    extra = [] if not args.kit else ["--kit", str(args.kit.resolve(strict=True))]
    print("Transfer set", fingerprint(design()), flush=True)
    for arm in order:
        with engine(
            args.model,
            args.llama,
            args.weights,
            root / "private",
            args.port,
            gpu=args.gpu_layers,
        ):
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-u",
                    str(ROOT / "lab" / "transfer.py"),
                    "--arm",
                    arm,
                    "--model",
                    args.model,
                    "--port",
                    str(args.port),
                    "--out",
                    str(root / (args.model + "-" + arm + ".json")),
                    *extra,
                ],
                cwd=roots[arm],
                check=True,
            )


if __name__ == "__main__":
    main()
