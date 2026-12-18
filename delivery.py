"""A single custody path from candidate bytes to a verified task-side handoff."""

from __future__ import annotations

import base64
import binascii
import json
import secrets
import shlex
from dataclasses import replace
from pathlib import Path, PurePosixPath

import taskbridge
from bundle import (
    MAX_PART,
    MAX_TOTAL,
    Files,
    FormatError,
    digest,
    parse_json,
    proof_path,
)
from verify import Contract, Decision, SourceBook, compare

_HELPER = Path(__file__).with_name("transact.py").read_bytes()
_HELPER_SHA = digest(_HELPER)


def packed(x):
    return json.dumps(x, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def command(path, data):
    return "python3 -I -B " + shlex.quote(path) + " " + shlex.quote(packed(data))


def _body(msg, limit):
    if not msg.get("ok") or msg.get("truncated"):
        raise FormatError(
            "read failed: "
            + str(msg.get("error", "missing or truncated document"))[:180]
        )
    try:
        data = base64.b64decode(msg["content_b64"], validate=True)
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise FormatError("invalid file transport") from exc
    if len(data) > limit or msg.get("size", len(data)) != len(data):
        raise FormatError("inconsistent file size")
    return data


class Port:
    """All task I/O goes through Session. Never run task commands on the server."""

    def __init__(self, session):
        self.session = session
        self.base = "/tmp/datum-" + secrets.token_hex(10)
        self.draft = self.base + "/work"
        self.ready = False

    def path(self, name):
        if not isinstance(name, str):
            raise FormatError("draft path required")
        name = name.removeprefix(self.draft + "/")
        if name.startswith("/"):
            raise FormatError("draft must be relative to DATUM")
        return proof_path(name, self.draft)

    async def put(self, target, content):
        data = content.encode() if isinstance(content, str) else content
        if not isinstance(data, bytes) or len(data) > MAX_PART:
            raise FormatError("too many bytes")
        try:
            size = await self.session.write_file(target, data)
        except taskbridge.TaskError as exc:
            raise FormatError("task write failed") from exc
        if size != len(data):
            raise FormatError("short write")
        return size

    async def prepare(self):
        if self.ready:
            return
        await self.put(self.base + "/transact.py", _HELPER)
        await self.put(
            self.draft + "/WORKSPACE.txt",
            "Temporary work only. Publish named files through the offer tool.\n",
        )
        if (
            digest(
                _body(
                    await self.session.read_result(self.base + "/transact.py"), MAX_PART
                )
            )
            != _HELPER_SHA
        ):
            raise FormatError("task helper transfer failed")
        self.ready = True

    async def operation(self, op, **params):
        await self.prepare()
        cmd = command(self.base + "/transact.py", dict(op=op, **params))
        r = await self.session.exec(cmd, timeout_sec=120)
        if r.get("timed_out") or r.get("truncated"):
            raise FormatError("file operation incomplete")
        answer = parse_json(r.get("output", ""))
        if not isinstance(answer, dict):
            raise FormatError("bad file operation reply")
        if r.get("exit_code") != 0 or "error" in answer:
            raise FormatError(str(answer.get("error", "task operation failed"))[:320])
        return answer

    async def fetch(self, path):
        raw = await self.session.read_result(path)
        if not raw.get("truncated"):
            return _body(raw, MAX_PART)
        n = raw.get("size")
        if type(n) != int or n > MAX_PART or n < 1:
            raise FormatError("maximum file size is 40 MiB")
        folder = self.base + "/chunks-" + secrets.token_hex(6)
        parts = await self.operation("split", path=path, folder=folder)
        if type(parts.get("parts")) != int or not 1 <= parts["parts"] <= 7:
            raise FormatError("invalid chunk count")
        out = []
        for i in range(parts["parts"]):
            block = await self.session.read_result(folder + "/" + str(i))
            out.append(_body(block, 6 * 1024 * 1024))
        data = b"".join(out)
        if len(data) != n or digest(data) != parts.get("sha256"):
            raise FormatError("file changed while reading")
        return data

    async def status(self, targets):
        names = list(targets)
        result = await self.operation("status", paths=[targets[k] for k in names])
        rows = result.get("hashes")
        if not isinstance(rows, list) or len(rows) != len(names):
            raise FormatError("missing file status")
        return dict(zip(names, rows, strict=True))

    async def prepare_batch(self, files):
        staged = {}
        for key, target in files.paths.items():
            name = key + PurePosixPath(target).suffix
            staged[key] = self.base + "/pending/" + name
            await self.put(staged[key], files.payloads[key])
        return staged

    async def check_program(self, contract, staged):
        path = self.base + "/validate.py"
        await self.put(path, contract.script)
        response = await self.session.exec(command(path, staged), timeout_sec=260)
        preview = response.get("output", "")[-720:]
        if (
            response.get("exit_code") != 0
            or response.get("timed_out")
            or response.get("truncated")
        ):
            return {}, preview or "verifier did not complete"
        try:
            r = parse_json(response["output"].strip().splitlines()[-1])
        except (FormatError, IndexError, KeyError):
            return {}, preview or "no verifier response"
        if not isinstance(r, dict):
            return {}, "verifier must print a JSON object as its last line"
        return r, ""

    async def publish(self, files, staged, before):
        rows = [
            dict(src=staged[k], dst=v, old=before[k], sha256=files.hashes[k])
            for k, v in files.paths.items()
        ]
        desired = [a["sha256"] for a in rows]
        try:
            data = await self.operation("publish", items=rows)
            if data.get("hashes") != desired:
                raise FormatError("write readback mismatch")
        except (taskbridge.TaskError, FormatError):
            # A lost acknowledgement is not proof the write failed. Check before retrying.
            if await self.status(files.paths) != files.hashes:
                raise


class Project:
    def __init__(self, session):
        self.session = session
        self.port = Port(session)
        self.book = SourceBook(session.instruction)
        self.winner = None
        self.contract = None
        self.quick_mark = None
        self.history = []
        self.issue = ""
        self.last_trial = None

    async def plan(
        self, files, rules=None, objective=None, script="", checks=None, extend=False
    ):
        if type(extend) is not bool:
            raise FormatError("extend is a boolean")
        if extend:
            old = self.contract
            if (
                not old
                or objective is not None
                or script
                or checks
                or not isinstance(files, list)
                or not (files or rules)
            ):
                raise FormatError(
                    "extend adds files or anchored rules to the current plan only"
                )
            prior = [{"key": k, "path": v} for k, v in old.paths.items()]
            goal = {"goal": old.goal, "formula": old.formula} if old.goal else None
            new = Contract.create(
                self.session.workdir,
                self.book,
                prior + files,
                rules,
                goal,
                old.script,
                list(old.checks),
            )
            if (
                set(r.key for r in new.rules) & set(r.key for r in old.rules)
                or len(old.rules) + len(new.rules) > 48
            ):
                raise FormatError("extend can only add new checks within the limit")
            new = replace(new, rules=old.rules + new.rules)
        else:
            new = Contract.create(
                self.session.workdir, self.book, files, rules, objective, script, checks
            )
            if self.winner and new.mark != self.winner.contract.mark:
                raise FormatError(
                    "existing targets and checks are frozen. Use extend to add missing files or checks."
                )
        self.contract = new
        self.quick_mark = None
        if self.winner:
            self.session.final_message = self.summary()
        return {"contract": new.mark[:16], **new.describe()}

    @property
    def pending(self):
        return bool(
            self.winner
            and self.contract
            and self.contract.mark != self.winner.contract.mark
        )

    async def readback(self):
        if not self.winner:
            return {"intact": False, "status": "no managed files published"}
        observed = await self.port.status(self.winner.files.paths)
        changed = [
            k for k, v in self.winner.files.hashes.items() if observed.get(k) != v
        ]
        return {
            "intact": not changed,
            "pending": self.pending,
            "changed": changed,
            **self.winner.result(),
        }

    async def _load(self, items):
        if not isinstance(items, list) or not 1 <= len(items) <= 40:
            raise FormatError("offer files as a list")
        payloads = {}
        size = 0
        for entry in items:
            if not isinstance(entry, dict):
                raise FormatError("expected a file entry")
            key = entry.get("key")
            if (
                not isinstance(key, str)
                or key not in self.contract.paths
                or key in payloads
            ):
                raise FormatError("need a unique declared file key")
            options = [
                f for f in ("draft", "content", "reuse") if entry.get(f) is not None
            ]
            if len(options) != 1:
                raise FormatError("give precisely one of draft, content, reuse")
            if options[0] == "draft":
                body = await self.port.fetch(self.port.path(entry["draft"]))
            elif options[0] == "content":
                if not isinstance(entry["content"], str):
                    raise FormatError("content must be UTF-8 text")
                body = entry["content"].encode()
            elif (
                self.winner
                and key in self.winner.files.paths
                and entry["reuse"] is True
            ):
                body = self.winner.files.payloads[key]
            else:
                raise FormatError("no published bytes to reuse")
            size += len(body)
            if size > MAX_TOTAL:
                raise FormatError("batch too large")
            payloads[key] = body
        return Files(self.contract.paths, payloads)

    async def offer(self, files, revision="", preview=False, replace_existing=False):
        if not self.contract:
            raise FormatError("declare paths once with plan before offering files")
        if any(type(v) is not bool for v in (preview, replace_existing)):
            raise FormatError("flags must be booleans")
        packed_files = await self._load(files)
        checked, why = {}, None
        staged = None
        if self.contract.script:
            staged = await self.port.prepare_batch(packed_files)
            checked, why = await self.port.check_program(self.contract, staged)
        trial = self.contract.rate(packed_files, checked)
        if self.winner and self.contract.mark != self.winner.contract.mark:
            base = self.winner.contract
            oldfiles = Files(
                base.paths, {k: packed_files.payloads[k] for k in base.paths}
            )
            oldscore = base.rate(oldfiles, checked)
            protection = compare(
                self.winner,
                oldscore,
                revision or "Additional work required by extended contract",
            )
            if protection.action == "hold":
                choice = protection
            elif not trial.passes:
                choice = Decision("hold", "added requirement not yet met")
            else:
                choice = Decision(
                    "publish", "all previous and added constraints preserved"
                )
        else:
            choice = compare(self.winner, trial, revision)
        result = {
            "action": "preview" if preview else choice.action,
            "reason": choice.reason,
            **trial.result(),
        }
        if preview:
            result["would"] = choice.action
        if why:
            result["verifier_message"] = why
        self.last_trial = result
        if not preview:
            if choice.action != "hold":
                previous = await self.port.status(self.contract.paths)
                if self.winner and any(
                    previous[k] != v for k, v in self.winner.files.hashes.items()
                ):
                    self.issue = "delivery externally changed"
                    self.session.final_message = (
                        "Previously recorded files differ on disk. Recheck required."
                    )
                    raise FormatError(
                        "published bytes changed outside offer, stopped to avoid overwriting them"
                    )
                if not replace_existing and any(
                    v and (not self.winner or k not in self.winner.files.paths)
                    for k, v in previous.items()
                ):
                    raise FormatError(
                        "target exists. Inspect it. Set replace_existing only if the assignment asks to update it."
                    )
                if choice.action == "publish":
                    if staged is None:
                        staged = await self.port.prepare_batch(packed_files)
                    await self.port.publish(packed_files, staged, previous)
                    self.winner = trial
                    self.issue = ""
                    self.session.final_message = self.summary()
                    result["published"] = dict(self.contract.paths)
        self.history.append(
            {
                k: v
                for k, v in result.items()
                if k in ("candidate", "action", "value_SI", "fail")
            }
        )
        self.history = self.history[-12:]
        return result

    def summary(self):
        if not self.winner:
            return "No managed files have been published."
        if self.issue:
            return self.issue
        pieces = [
            f"{path} (SHA-256 {self.winner.files.hashes[k][:16]}…)"
            for k, path in self.winner.files.paths.items()
        ]
        status = (
            f"{len(self.winner.outcomes)} declared checks passed"
            if self.winner.outcomes
            else "basic format check only"
        )
        note = ""
        if self.pending:
            remaining = [
                p
                for k, p in self.contract.paths.items()
                if k not in self.winner.files.paths
            ]
            note = "Additional requirements pending. "
            if remaining:
                note += "Missing " + ", ".join(remaining) + ". "
            note += "Prior release only.\n"
        return (
            note + "Files written and read back. " + status + ".\n" + "\n".join(pieces)
        )

    def state(self):
        return {
            "draft": self.port.draft,
            "contract": self.contract.describe() if self.contract else None,
            "published": self.winner.result() if self.winner else None,
            "issue": self.issue,
            "pending": self.pending,
            "recent": self.history[-3:],
        }
