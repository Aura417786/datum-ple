"""Ground a check in an observed source, then measure the delivered bytes."""

from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass
from types import MappingProxyType

from bundle import ALIAS, Files, FormatError, digest, output_path
from measure import MeasureError, Quantity, evaluate, review


def _words(text):
    return " ".join(text.split())


def _short(value, n, label):
    if not isinstance(value, str) or not value.strip() or len(value) > n:
        raise FormatError(f"need nonempty {label}, at most {n} characters")
    return value.strip()


@dataclass(frozen=True)
class Source:
    code: str
    mode: str
    origin: str
    fingerprint: str
    body: str

    def where(self):
        return {
            "source": self.code,
            "observed": self.mode,
            "origin": self.origin[:260],
            "sha256": self.fingerprint[:16],
        }


class SourceBook:
    """Ephemeral receipts. A matching quote proves observation, never the truth of a claim."""

    def __init__(self, brief):
        self.items = OrderedDict()
        self.serial = 0
        self.add("brief", "task", brief)

    def add(self, mode, origin, body):
        key = "brief" if not self.items else "s" + str(self.serial)
        self.serial += 1
        self.items[key] = Source(
            key, mode, origin, digest(body.encode()), _words(body[:300000])
        )
        if len(self.items) > 192:
            del self.items[next(iter(list(self.items)[1:]))]
        return key

    def confirm(self, code, quote):
        if code not in self.items:
            raise FormatError(f"unknown observation {code}! read the source again")
        src = self.items[code]
        if len(_words(quote)) < 4 or _words(quote) not in src.body:
            raise FormatError("quotation is absent in the cited observation " + code)
        return src.where()


@dataclass(frozen=True)
class Rule:
    key: str
    test: str
    where: dict
    quote: str

    def describe(self):
        return {"id": self.key, "test": self.test, **self.where, "quote": self.quote}


@dataclass(frozen=True)
class Contract:
    paths: dict
    rules: tuple[Rule, ...]
    goal: str
    formula: str
    script: str = ""
    checks: tuple[str, ...] = ()

    @classmethod
    def create(
        cls, cwd, book, files, rules=None, objective=None, script="", checks=None
    ):
        if not isinstance(files, list) or not 1 <= len(files) <= 40:
            raise FormatError("declare 1 to 40 files")
        paths = {}
        for item in files:
            if not isinstance(item, dict):
                raise FormatError("expected file objects")
            key = item.get("key")
            path = output_path(item.get("path"), cwd)
            if (
                not isinstance(key, str)
                or not ALIAS.fullmatch(key)
                or key in paths
                or path in paths.values()
            ):
                raise FormatError("need unique short file keys and unique target paths")
            paths[key] = path
        goal = formula = ""
        if objective is not None:
            if not isinstance(objective, dict) or objective.get("goal") not in (
                "min",
                "max",
            ):
                raise FormatError("objective needs goal min or max")
            goal = objective["goal"]
            formula = _short(objective.get("formula"), 650, "objective expression")
        if rules is None:
            rules = []
        if not isinstance(rules, list) or len(rules) > 48:
            raise FormatError("at most 48 rules")
        out = []
        ids = set()
        for r in rules:
            if not isinstance(r, dict):
                raise FormatError("expected rule objects")
            name = _short(r.get("id"), 48, "check name")
            if not ALIAS.fullmatch(name) or name in ids:
                raise FormatError("give each check a unique short id")
            ids.add(name)
            text = _short(r.get("quote"), 420, "verbatim requirement")
            key = _short(r.get("source"), 24, "source id")
            where = book.confirm(key, text)
            out.append(
                Rule(name, _short(r.get("test"), 650, "test expression"), where, text)
            )
        if checks is None:
            checks = []
        if (
            not isinstance(checks, list)
            or len(checks) > 40
            or not isinstance(script, str)
            or len(script) > 26000
            or bool(checks) != bool(script.strip())
        ):
            raise FormatError(
                "bind a python verifier to 1 to 40 check ids, or omit both"
            )
        for key in checks:
            if not isinstance(key, str) or not ALIAS.fullmatch(key) or key in ids:
                raise FormatError("invalid verifier check id")
            ids.add(key)
        if script:
            try:
                compile(script, "check_delivery.py", "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as exc:
                raise FormatError("invalid check script: " + str(exc)[:150]) from exc
        return cls(
            MappingProxyType(paths), tuple(out), goal, formula, script, tuple(checks)
        )

    def describe(self):
        return {
            "targets": dict(self.paths),
            "rules": [r.describe() for r in self.rules],
            "goal": self.goal,
            "formula": self.formula,
            "checks": list(self.checks),
            "program_sha256": digest(self.script.encode()) if self.script else None,
            "format_only": not self.rules and not self.script,
        }

    @property
    def mark(self):
        return digest(
            json.dumps(self.describe(), sort_keys=True, separators=(",", ":")).encode()
        )

    def rate(self, files: Files, external=None):
        if files.paths != self.paths:
            raise FormatError("wrong targets for this revision")
        outcomes = {}
        for rule in self.rules:
            try:
                okay, notes = review(rule.test, files.fetch)
                outcomes[rule.key] = (
                    "" if okay else ("; ".join(notes) or "test returned false")[:260]
                )
            except MeasureError as exc:
                outcomes[rule.key] = str(exc)[:260]
        if self.checks:
            if not isinstance(external, dict):
                external = {}
            for key in self.checks:
                v = external.get(key)
                if v is True:
                    outcomes[key] = ""
                elif isinstance(v, str) and v.strip():
                    outcomes[key] = v[:260]
                else:
                    outcomes[key] = "no positive verifier result"
        value = None
        if self.goal:
            try:
                value = evaluate(self.formula, files.fetch)
            except MeasureError as exc:
                outcomes["@objective"] = str(exc)[:260]
        return Record(self, files, MappingProxyType(outcomes), value)


@dataclass(frozen=True)
class Record:
    contract: Contract
    files: Files
    outcomes: dict
    value: Quantity | None

    @property
    def failures(self):
        return {k for k, v in self.outcomes.items() if v}

    @property
    def passes(self):
        return not self.failures

    def result(self):
        return {
            "candidate": self.files.digest[:16],
            "contract": self.contract.mark[:16],
            "ok": [k for k, v in self.outcomes.items() if not v],
            "fail": {k: v for k, v in self.outcomes.items() if v},
            "value_SI": self.value.show() if self.value is not None else None,
            "scope": "declared checks"
            if self.contract.rules or self.contract.checks
            else "format only",
        }


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str


def compare(now: Record | None, offer: Record, revision="") -> Decision:
    if now and now.contract.mark != offer.contract.mark:
        return Decision("hold", "different verification contract")
    if not offer.passes:
        return Decision("hold", "failed a required check")
    if now is None or not now.passes:
        return Decision("publish", "first candidate passing declared checks")
    if now.files.digest == offer.files.digest:
        return Decision("unchanged", "byte-identical")
    if offer.contract.goal:
        if now.value is None or offer.value is None or now.value.dim != offer.value.dim:
            return Decision("hold", "incomparable objective units")
        a = now.value.value
        b = offer.value.value
        if a != b:
            improved = (b < a) if offer.contract.goal == "min" else (b > a)
            return (
                Decision("publish", "improved objective")
                if improved
                else Decision("hold", "worse objective")
            )
    if isinstance(revision, str) and len(_words(revision)) >= 12:
        return Decision(
            "publish", "stated qualitative correction, quantitative checks preserved"
        )
    return Decision(
        "hold",
        "no improvement established, give a concrete revision reason if fixing a qualitative gap",
    )
