"""Run a short-lived local llama.cpp process. Bring your own binary and pinned GGUF.

No download, API account, external network connection or evaluator access.
Run from the repository root with python -m lab.offline --help.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from lab.trial import MODELS, ROOT, save

ALLOWED = {
    "PATH",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "WINDIR",
    "SYSTEMDRIVE",
    "PATHEXT",
    "COMSPEC",
    "USERPROFILE",
    "HOME",
    "LOCALAPPDATA",
    "APPDATA",
    "PROGRAMFILES",
    "LD_LIBRARY_PATH",
    "LANG",
    "LC_ALL",
    "PROCESSOR_ARCHITECTURE",
    "NUMBER_OF_PROCESSORS",
}
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def now():
    return datetime.datetime.now(datetime.UTC).isoformat()


def clear(port):
    with socket.socket() as s:
        s.settimeout(0.6)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError("loopback port already in use")


def ready(process, port):
    until = time.monotonic() + 110
    while time.monotonic() < until:
        if process.poll() is not None:
            raise RuntimeError("model stopped at launch")
        try:
            with LOCAL.open(f"http://127.0.0.1:{port}/health", timeout=2) as conn:
                if conn.status == 200 and process.poll() is None:
                    return
        except OSError:
            pass
        time.sleep(0.25)
    raise TimeoutError("model start")


@contextlib.contextmanager
def engine(model, binary, weights, folder, port=9942, ctx=16384, gpu=99):
    if model not in MODELS or not 1024 <= port <= 65535:
        raise ValueError("model or port")
    binary = binary.resolve(strict=True)
    weights = weights.resolve(strict=True)
    if sha(weights) != MODELS[model]["sha256"]:
        raise ValueError("GGUF does not match study pin")
    folder.mkdir(exist_ok=True, parents=True)
    clear(port)
    env = {k: v for k, v in os.environ.items() if k.upper() in ALLOWED}
    env.update(NO_PROXY="localhost,127.0.0.1")
    flags = [
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-a",
        model,
        "-c",
        str(ctx),
        "-np",
        "1",
        "-ngl",
        str(gpu),
        "-fa",
        "on",
        "--jinja",
        "--reasoning",
        "off",
        "--no-webui",
        "--cors-origins",
        f"http://127.0.0.1:{port}",
        "--cache-ram",
        "0",
        "--temp",
        "0",
        "--seed",
        "88271",
    ]
    stamp = dict(
        started=now(),
        model=model,
        model_sha256=MODELS[model]["sha256"],
        binary=sha(binary),
        flags=flags,
    )
    tag = model + "-" + str(time.time_ns())
    record = folder / (tag + ".json")
    save(record, stamp)
    with (folder / (tag + ".log")).open("xb") as log:
        proc = subprocess.Popen(
            [str(binary), "-m", str(weights), *flags],
            cwd=binary.parent,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            ready(proc, port)
            stamp["ready"] = now()
            save(record, stamp)
            print("ready", tag, flush=True)
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=15)
            stamp["closed"] = now()
            save(record, stamp)
            print("closed", tag, flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("pilot", "run", "smoke", "both"))
    cli.add_argument("--llama", type=Path, required=True)
    cli.add_argument("--weights", type=Path, required=True)
    cli.add_argument("--model", choices=list(MODELS), required=True)
    cli.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Independent working directory for this run, outside submission tree.",
    )
    cli.add_argument("--kit", type=Path)
    cli.add_argument("--port", type=int, default=9942)
    cli.add_argument("--gpu-layers", type=int, default=99)
    args = cli.parse_args()
    root = args.out.resolve()
    if root.is_relative_to(ROOT.resolve()):
        raise ValueError("use an external folder for local logs")
    with engine(
        args.model,
        args.llama,
        args.weights,
        root / "private",
        args.port,
        gpu=args.gpu_layers,
    ):
        actions = ("run", "smoke") if args.action == "both" else (args.action,)
        for name in actions:
            mod = ["lab.smoke"] if name == "smoke" else ["lab.trial", name]
            if name == "smoke" and args.kit:
                mod += ["--kit", str(args.kit.resolve(strict=True))]
            dest = root / (args.model + "-" + name + ".json")
            subprocess.run(
                [
                    sys.executable,
                    "-u",
                    "-m",
                    *mod,
                    "--model",
                    args.model,
                    "--port",
                    str(args.port),
                    "--dest",
                    str(dest),
                ],
                check=True,
                cwd=ROOT,
            )
            if name == "pilot":
                data = json.loads(dest.read_text("utf8"))
                counts = [
                    sum(cell["answer"] is not None for cell in roles.values())
                    for roles in data["observations"].values()
                ]
                if sum(counts) < 40:
                    raise RuntimeError("pilot schema failed in over one sixth of calls")
                print("pilot schema completions", sum(counts), "/48")


if __name__ == "__main__":
    main()
