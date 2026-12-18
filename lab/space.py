import base64
import json
import re
import shlex

from bundle import digest


class Space:
    """Non-executing stand-in for the evaluator. No shell or dynamic code runs here."""

    def __init__(self):
        self.files = {}
        self.commands = []
        self.writes = []
        self.scans = []
        self.fx = None

    def request(self, frame):
        k = frame["type"]
        if k == "write_file":
            return self.write(
                frame["path"],
                base64.b64decode(frame["content_b64"]),
                frame.get("append", False),
            )
        if k == "read_file":
            return self.read(frame["path"])
        if k == "exec":
            return self.command(frame["command"])
        raise ValueError("unexpected request " + k)

    def write(self, path, data, append=False):
        self.writes.append(path)
        self.files[path] = (self.files.get(path, b"") if append else b"") + data
        return {"ok": True, "size": len(self.files[path])}

    def read(self, path):
        self.scans.append(path)
        if path not in self.files:
            return {"ok": False, "error": "missing"}
        value = self.files[path]
        return {
            "ok": True,
            "truncated": len(value) > 10_000_000,
            "size": len(value),
            "content_b64": base64.b64encode(value[:10_000_000]).decode(),
        }

    def command(self, cmd):
        self.commands.append(cmd)
        args = shlex.split(cmd) if cmd.startswith("python3 -I -B /tmp/datum-") else []

        def response(obj, status=0):
            return {
                "exit_code": status,
                "truncated": False,
                "timed_out": False,
                "output": json.dumps(obj),
            }

        if len(args) == 5 and re.fullmatch(
            r"/tmp/datum-[a-f0-9]+/transact\.py", args[3]
        ):
            q = json.loads(args[-1])
            if q["op"] == "status":
                return response(
                    {
                        "hashes": [
                            digest(self.files[p]) if p in self.files else None
                            for p in q["paths"]
                        ]
                    }
                )
            if q["op"] == "split":
                data = self.files[q["path"]]
                n = 6 * 1024 * 1024
                parts = 0
                for i in range(0, len(data), n):
                    self.files[q["folder"] + "/" + str(parts)] = data[i : i + n]
                    parts += 1
                return response({"parts": parts, "sha256": digest(data)})
            if q["op"] == "publish":
                hashes = []
                incoming = {}
                for item in q["items"]:
                    path = item["dst"]
                    old = digest(self.files[path]) if path in self.files else None
                    if (
                        old not in [item["old"], item["sha256"]]
                        or digest(self.files[item["src"]]) != item["sha256"]
                    ):
                        return response({"error": "unexpected revision"}, 1)
                    incoming[path] = self.files[item["src"]]
                    hashes.append(digest(incoming[path]))
                self.files.update(incoming)
                return response({"hashes": hashes, "changed": len(incoming)})
        if self.fx:
            return self.fx(cmd)
        return {
            "exit_code": 126,
            "truncated": False,
            "timed_out": False,
            "output": "This local test cannot execute shells.",
        }
