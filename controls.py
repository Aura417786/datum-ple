"""Model actions. Every operation on a task uses the assigned evaluator channel."""

from __future__ import annotations

import collections
import json
import math
import re
import secrets
import shlex

import taskbridge
from bounds import compile_limits, limits
from bundle import FormatError, proof_path
from delivery import Project, packed
from documents import view
from quick import deliver, quantity


def _obj(props, req=()):
    return {
        "type": "object",
        "properties": props,
        "required": list(req),
        "additionalProperties": False,
    }


def _list(x):
    return {"type": "array", "items": x}


def _tool(name, desc, params, req=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": _obj(params, req),
        },
    }


S = {"type": "string"}
I = {"type": "integer"}
B = {"type": "boolean"}
F = {"type": "number"}


def help_set(limited=False):
    read = [
        _tool(
            "inspect",
            "Read a task path or archive.zip!exact/member. One-based PDF page, worksheet part, or slide. Request image for a PDF or raster, optionally crop [left,top,right,bottom] from 0 to 1. quote source only from visible text. Text offset counts characters. draft=true means path within DATUM.",
            {
                "path": S,
                "draft": B,
                "page": I,
                "crop": _list(F),
                "image": B,
                "offset": I,
                "query": S,
                "limit": I,
            },
            ["path"],
        ),
        _tool(
            "status",
            "See declared constraints, previous trials and exact delivery paths. verify=true rehashes live files. Set limits to brief or an observed source ID to list candidate dimensional constraints.",
            {"verify": B, "limits": S},
        ),
    ]
    read.append(
        _tool(
            "quantity",
            'Compute arithmetic with unit conversion. Example expression: (3 m - 20 cm) / 2 and unit: cm. Bare arithmetic needs no unit. Also supports Q(3,"m"), **, sqrt, min, max. Returns a decimal string.',
            {"expression": S, "unit": S},
            ["expression"],
        )
    )
    if limited:
        return read
    return read + [
        _tool(
            "deliver",
            "Publish a complete text, JSON or CSV delivery. First file uses path and exact UTF-8 content, no Markdown fences. Put ALL remaining files in also as path/content objects in the SAME call. You can add a previously omitted, explicitly named neighboring file in another call. No overwriting preexisting files.",
            {
                "path": S,
                "content": S,
                "revision": S,
                "also": _list(_obj({"path": S, "content": S}, ["path", "content"])),
            },
            ["path", "content"],
        ),
        _tool(
            "compute",
            "Provide one of python or shell for the offline TASK container. The cwd is the project. Read only project inputs, write calculation files only under $DATUM. No outside access, secrets, background jobs, grader, tests or past submissions. Check exit_code and truncation.",
            {"python": S, "shell": S, "seconds": I, "limit": I},
        ),
        _tool(
            "scratch",
            "Write or append UTF-8 text at a relative scratch path under DATUM. Nothing here is delivered.",
            {"path": S, "content": S, "append": B},
            ["path", "content"],
        ),
        _tool(
            "apps",
            "Task-local applications via MCP. Search with query, then supply server and tool to see its schema. Add args, even {}, only to actually invoke that task tool. Verify edits by reading them back.",
            {
                "query": S,
                "offset": I,
                "server": S,
                "tool": S,
                "args": {"type": "object", "additionalProperties": True},
            },
        ),
        _tool(
            "plan",
            "Declare exact final files. Keys are short aliases. Optional limits bind status receipts to fields such as list#/mass. Supply unit of bare cells if different. Optional hard rules need an exact observed quote. Optional verify script runs on evaluator with JSON alias-to-path map in sys.argv[1]. Its last stdout line must be JSON mapping each checks id to true or a failure string. Optional objective compares measured bytes. Use extend=true with new files or rules only to add missing work.",
            {
                "files": _list(_obj({"key": S, "path": S}, ["key", "path"])),
                "rules": _list(
                    _obj(
                        dict.fromkeys(["id", "test", "source", "quote"], S),
                        ["id", "test", "source", "quote"],
                    )
                ),
                "objective": _obj(
                    {"goal": {"type": "string", "enum": ["min", "max"]}, "formula": S},
                    ["goal", "formula"],
                ),
                "limits": _list(
                    _obj({"receipt": S, "field": S, "unit": S}, ["receipt", "field"])
                ),
                "script": S,
                "checks": _list(S),
                "extend": B,
            },
            ["files"],
        ),
        _tool(
            "offer",
            "Offer all planned files. Per key supply one of content (full text), draft (relative path in DATUM) or reuse=true. preview=true tests without publishing. When revising qualitative work say what improved. replace_existing is only for an assigned update to an existing file.",
            {
                "files": _list(
                    _obj({"key": S, "content": S, "draft": S, "reuse": B}, ["key"])
                ),
                "preview": B,
                "revision": S,
                "replace_existing": B,
            },
            ["files"],
        ),
    ]


def _num(v, low, high):
    if type(v) is not int or not low <= v <= high:
        raise FormatError(f"expected integer in [{low},{high}]")
    return v


def clip(s, n):
    if len(s) <= n:
        return s
    if n < 100:
        return s[:n]
    return s[: n * 2 // 3 - 20] + "\n[excerpt shortened]\n" + s[-(n // 3 - 10) :]


def _rank(query, catalog):
    tokens = lambda t: re.findall(
        r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", t).casefold()
    )
    needle = set(tokens(query))
    if not needle:
        return sorted(catalog, key=lambda item: (item[0], item[1]["name"]))
    count = collections.Counter()
    prepared = []
    for server, row in catalog:
        name = set(tokens(row["name"]))
        desc = set(tokens(str(row.get("description", ""))[:1800]))
        keys = set(
            tokens(
                " ".join((row.get("inputSchema", {}).get("properties") or {}).keys())
            )
        )
        count.update(name | desc | keys)
        prepared.append((server, row, name, desc, keys))
    pairs = []
    for server, row, name, desc, keys in prepared:
        score = sum(
            math.log(1 + (len(catalog) + 1) / (count[t] + 1))
            * (6 * (t in name) + 2 * (t in keys) + (t in desc))
            for t in sorted(needle)
        )
        if needle <= name:
            score += 10
        if query.lower() == row["name"].lower():
            score += 100
        if score:
            pairs.append((-score, server, row["name"], row))
    return [(s, r) for _, s, _, r in sorted(pairs, key=lambda x: x[:3])]


class Applications:
    def __init__(self, session):
        self.session = session
        self.clients = {}
        self.servers = {
            str(d["name"]): d["url"]
            for d in session.mcp_servers
            if d.get("name") and d.get("url")
        }
        self.rows = {}
        self.actions = 0

    async def connect(self, server):
        if server not in self.servers:
            raise FormatError("unknown task server")
        if server not in self.clients:
            client = taskbridge.MCPClient(
                self.session, self.servers[server], client="datum", timeout_sec=170
            )
            await client.initialize()
            tools = await client.list_tools()
            self.rows[server] = {r["name"]: r for r in tools}
            self.clients[server] = client
        return self.clients[server]

    async def act(self, project, server="", tool="", args=None, query="", offset=0):
        if not self.servers:
            return {"matches": [], "info": "no task applications"}
        if server and server not in self.servers:
            raise FormatError("use a declared task server")
        if not isinstance(query, str) or len(query) > 320:
            raise FormatError("short query required")
        if not tool:
            if args is not None:
                raise FormatError("give a tool before args")
            rows = []
            for name in [server] if server else self.servers:
                await self.connect(name)
                rows.extend((name, r) for r in self.rows[name].values())
            ranked = _rank(query, rows)
            pos = _num(offset, 0, 100000)
            return {
                "available": len(rows),
                "matching": len(ranked),
                "offset": pos,
                "matches": [
                    {
                        "server": s,
                        "name": r["name"],
                        "summary": clip(r["description"], 230),
                    }
                    for s, r in ranked[pos : pos + 16]
                ],
            }
        client = await self.connect(server)
        row = self.rows[server].get(tool)
        if row is None:
            raise FormatError("tool not in this server's catalog")
        if args is None:
            return {
                "name": tool,
                "schema": clip(packed(row["inputSchema"]), 15500),
                "description": clip(row["description"], 3200),
            }
        if not isinstance(args, dict):
            raise FormatError("app args must be a JSON object")
        if len(packed(args)) > 3_000_000:
            raise FormatError("task application request too large")
        res = await client.call_tool(tool, args)
        self.actions += 1
        lines = []
        for item in res.get("content", []):
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("text"), str):
                lines.append(item["text"])
            elif item.get("type") == "image":
                lines.append("[image omitted. Use the task file export, then inspect.]")
            elif isinstance(item.get("resource"), dict):
                lines.append(str(item["resource"].get("text", "")))
        if res.get("structuredContent") is not None:
            lines.append(json.dumps(res["structuredContent"], ensure_ascii=False))
        text = clip("\n".join(lines), 16500)
        src = project.book.add("task application", server + "/" + tool, text)
        return {"source": src, "isError": bool(res.get("isError")), "text": text}


# A secondary guard against common agent mistakes. The actual isolation is the
# evaluator's task container, network policy and separation of the grading code.
_FORBIDDEN = re.compile(
    r"(?:^|[/\s'\x22])(?:\.env(?:\.\w+)?|\.git|\.ssh|tests?|graders?|grading|verifiers?|artifacts?|dev[-_]?artifacts?|reference_solution|oracle|\.apps_data)(?=$|[/\s'\x22])"
    r"|/(?:proc|sys|etc|root)(?=$|[/\s'\x22])"
    r"|(?:^|[\n;|&])\s*(?:env|printenv|curl|wget|ssh|scp|nc|sudo|nohup|nmap|chroot|mount|pkill|killall)\b"
    r"|(?:find|ls|du)\s+(?:-[^\s]+\s+)*/\s*(?:$|[-;&|])"
    r"|(?:https?|ftp)://|(?:^|\W)(?:requests|urllib|socket|httpx|ftplib|paramiko|aiohttp|websockets)\b"
    r"|(?:MODEL|OPENAI|ANTHROPIC|GEMINI)_API_KEY|os\.environ\.(?:values|items|copy)\(|(?:^|\s)\.\./",
    re.I | re.M,
)


def allow(source):
    if (
        not isinstance(source, str)
        or not source.strip()
        or len(source.encode()) > 350000
        or "\0" in source
    ):
        raise FormatError("provide a bounded calculation")
    if _FORBIDDEN.search(source):
        raise FormatError(
            "use only supplied engineering files and local calculations, no evaluator, network, secret or system access"
        )


class Console:
    def __init__(self, project: Project):
        self.project = project
        self.port = project.port
        self.session = project.session
        self.apps = Applications(self.session)
        self.calls = 0
        self.pictures = 0

    async def _inspect(
        self,
        path,
        draft=False,
        page=1,
        crop=None,
        image=False,
        offset=0,
        query="",
        limit=12000,
    ):
        if (
            not isinstance(path, str)
            or type(draft) is not bool
            or not isinstance(query, str)
            or len(query) > 360
        ):
            raise FormatError("invalid file request")
        base, sep, member = path.partition("!")
        target = (
            self.port.path(base) if draft else proof_path(base, self.session.workdir)
        )
        data = await self.port.fetch(target)
        info, pic = await view(data, target + sep + member, page, crop, image)
        text = info.pop("text", "")
        pos = _num(offset, 0, max(0, len(text)))
        n = _num(limit, 80, 36000)
        if query:
            matches = [m.start() for m in re.finditer(re.escape(query), text, re.I)]
            info.update(matches=len(matches), first_offsets=matches[:18])
            hit = next((p for p in matches if p >= pos), None)
            if hit is not None:
                pos = max(0, hit - n // 4)
        sub = text[pos : pos + n]
        info.update(
            text=sub, offset=pos, total_chars=len(text), more=len(text) > pos + n
        )
        ref = f"{target}{sep}{member} p{page} at {pos}"
        info["source"] = self.project.book.add("draft" if draft else "file", ref, sub)
        if pic:
            self.pictures += 1
        return info, pic

    async def _calculate(self, python=None, shell=None, seconds=120, limit=15360):
        if (python is None) == (shell is None):
            raise FormatError("give python or shell, not both")
        code = python if python is not None else shell
        allow(code)
        sec = _num(seconds, 1, 600)
        n = _num(limit, 80, 36000)
        await self.port.prepare()
        pre = (
            "set -o pipefail\nexport DATUM="
            + shlex.quote(self.port.draft)
            + "\nexport PYTHONDONTWRITEBYTECODE=1\n"
        )
        if python is not None:
            marker = "DATUM_" + secrets.token_hex(8)
            cmd = pre + "python3 - <<'" + marker + "'\n" + code + "\n" + marker + "\n"
        else:
            cmd = pre + code
        r = await self.session.exec(cmd, timeout_sec=sec)
        body = r.get("output", "")
        observed = clip(body, n)
        uid = self.project.book.add(
            "task computation", "calculation " + str(self.calls), observed
        )
        return {
            "source": uid,
            "exit_code": r.get("exit_code"),
            "timed_out": r.get("timed_out", False),
            "truncated": r.get("truncated", False) or len(body) > n,
            "output": observed,
        }

    async def _scratch(self, path, content, append=False):
        if (
            not isinstance(content, str)
            or len(content) > 300000
            or type(append) is not bool
        ):
            raise FormatError("expected UTF-8 content")
        dest = self.port.path(path)
        await self.port.prepare()
        size = await self.session.write_file(dest, content, append=append)
        return {"draft": path, "size": size, "live": False}

    async def use(self, name, args, limited=False):
        self.calls += 1
        if not isinstance(args, dict):
            raise FormatError("expected object arguments")
        if name == "quantity":
            return quantity(**args), None
        if name == "inspect":
            return await self._inspect(**args)
        if name == "status":
            data = self.project.state()
            if "limits" in args:
                data["limits"] = limits(self.project.book, args["limits"])
            if args.get("verify"):
                data["disk"] = await self.project.readback()
            return data, None
        if limited:
            raise FormatError("the reviewer can only inspect the existing handoff")
        if name == "deliver":
            return await deliver(self.project, **args), None
        if name == "plan":
            if args.get("script"):
                allow(args["script"])
            if "limits" in args:
                args = args.copy()
                ordinary = args.pop("rules", [])
                if not isinstance(ordinary, list):
                    raise FormatError("rules must be a list")
                args["rules"] = ordinary + compile_limits(
                    self.project.book, args.pop("limits")
                )
            return await self.project.plan(**args), None
        if name == "offer":
            return await self.project.offer(**args), None
        if name == "scratch":
            return await self._scratch(**args), None
        if name == "compute":
            return await self._calculate(**args), None
        if name == "apps":
            return await self.apps.act(self.project, **args), None
        raise FormatError("unknown tool")
