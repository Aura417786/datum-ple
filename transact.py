"""Fixed file operations transferred by the harness to the task container.

Only the task side runs this helper during a session. A validated batch uses
one rename per file. Caught errors trigger rollback. A hard stop between
renames is not a transaction across filesystems.
"""

import contextlib
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

MAX_BYTES = 40 * 1024 * 1024
PIECE = 6 * 1024 * 1024


def _plain(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("need absolute path")
    for node in [path, *path.parents]:
        if node.is_symlink():
            raise ValueError("symbolic link at " + str(node)[:96])
    if path.exists() and (not path.is_file() or path.stat().st_size > MAX_BYTES):
        raise ValueError("expected a bounded regular file")
    return path


def status(path):
    p = _plain(path)
    if not p.exists():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for data in iter(lambda: f.read(256 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def _copy(src, parent, cleanup):
    with tempfile.NamedTemporaryFile(
        dir=parent, prefix=".datum-", suffix=".tmp", delete=False
    ) as f:
        temp = Path(f.name)
        cleanup.add(temp)
        with src.open("rb") as stream:
            shutil.copyfileobj(stream, f, length=256 * 1024)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(temp, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
    return temp


def publish(items):
    if not 1 <= len(items) <= 40:
        raise ValueError("bad batch length")
    paths = [_plain(item["dst"]) for item in items]
    if len(set(paths)) != len(paths):
        raise ValueError("duplicate target")
    pending = []
    written = []
    cleanup = set()
    try:
        for item, target in zip(items, paths, strict=True):
            src = _plain(item["src"])
            wanted = item["sha256"]
            if not wanted or status(src) != wanted:
                raise ValueError("staging digest changed")
            actual = status(target)
            if actual == wanted:
                continue
            if actual != item["old"]:
                raise ValueError("another revision changed the destination")
            target.parent.mkdir(exist_ok=True, parents=True)
            _plain(target)
            temp = _copy(src, target.parent, cleanup)
            if status(temp) != wanted:
                raise ValueError("temp copy mismatch")
            backup = None
            if actual is not None:
                backup = _copy(target, target.parent, cleanup)
                if status(backup) != actual:
                    raise ValueError("backup mismatch")
            pending.append((target, temp, backup, actual))
        for target, temp, backup, actual in pending:
            if status(target) != actual:
                raise ValueError("destination changed during preparation")
            os.replace(temp, target)
            cleanup.discard(temp)
            written.append((target, backup))
        seen = [status(p) for p in paths]
        if seen != [x["sha256"] for x in items]:
            raise ValueError("delivery failed readback")
        return {"changed": len(written), "hashes": seen}
    except BaseException as error:
        lost = []
        for target, backup in reversed(written):
            try:
                if backup is None:
                    target.unlink()
                else:
                    os.replace(backup, target)
                    cleanup.discard(backup)
            except OSError:
                cleanup.discard(backup)
                lost.append(str(target))
        if lost:
            raise OSError("rollback incomplete: " + ", ".join(lost)[:500]) from error
        raise
    finally:
        for tmp in cleanup:
            with contextlib.suppress(OSError):
                tmp.unlink()


def split(path, folder):
    source = _plain(path)
    if not source.is_file():
        raise ValueError("source absent")
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=False)
    h = hashlib.sha256()
    count = 0
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(PIECE), b""):
            if count >= 7:
                raise ValueError("file size grew")
            h.update(block)
            (root / str(count)).write_bytes(block)
            count += 1
    return {"parts": count, "sha256": h.hexdigest()}


def operation(body):
    op = body["op"]
    if op == "publish":
        return publish(body["items"])
    if op == "status":
        paths = body["paths"]
        return {"hashes": [status(p) for p in paths]}
    if op == "split":
        return split(body["path"], body["folder"])
    raise ValueError("unknown operation")


if __name__ == "__main__":
    try:
        print(json.dumps(operation(json.loads(sys.argv[1]))))
    except Exception as e:
        print(json.dumps({"error": type(e).__name__ + " " + str(e)[:360]}))
        sys.exit(1)
