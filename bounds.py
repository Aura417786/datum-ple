"""Translate a narrow family of observed dimensional clauses into checks.

A selection chooses only an observation and a file field. The value, unit,
relation and aggregation cannot be edited through this route. It does not
decide authority, which rows belong to a concept, or whether a rule is
complete. It is never used to guess a task identity.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext

from bundle import FormatError, digest
from measure import MeasureError, Q

_SCOPE = {
    "each": "each",
    "every": "each",
    "total": "sum",
    "combined": "sum",
    "reported": "value",
    "final": "value",
}
_RELATIONS = {
    "<=": "<=",
    "≤": "<=",
    ">=": ">=",
    "≥": ">=",
    "=": "==",
    ">": ">",
    "<": "<",
    "at least": ">=",
    "no less than": ">=",
    "not less than": ">=",
    "at most": "<=",
    "no more than": "<=",
    "not more than": "<=",
    "not exceed": "<=",
    "not fall below": ">=",
    "strictly less than": "<",
    "less than": "<",
    "below": "<",
    "greater than": ">",
    "strictly greater than": ">",
    "above": ">",
    "exactly": "==",
}
_NUM = r"[+-]?(?:[0-9]{1,26}(?:\.[0-9]{1,26})?|\.[0-9]{1,26})(?:[Ee][+-]?[0-9]{1,2})?"
_UNIT = r"[A-Za-zµμΩ%][A-Za-z0-9/µμΩ%*^·²³-]{0,31}"
# The adjective phrase is separated by an explicit relation. Never split until
# the relation is located, so 'total display time' is one concept.
_REL = r"(?:must|shall) (?:be )?|(?:is )?(?=[≤≥<>=])"
_CMP = re.compile(
    r"(?:(?:the )?(total|each|every|combined|reported|final)) "
    r"([a-z][a-z0-9_-]*(?: [a-z][a-z0-9_-]*){0,5}?) "
    r"(" + _REL + r")(.+)",
    re.I | re.ASCII,
)
_ONE = re.compile(
    r"("
    + "|".join(re.escape(k) for k in _RELATIONS)
    + r")\s*("
    + _NUM
    + r")\s*("
    + _UNIT
    + r")",
    re.I | re.ASCII,
)
_BOTH = re.compile(
    r"between ("
    + _NUM
    + r")\s*("
    + _UNIT
    + r") and ("
    + _NUM
    + r")\s*("
    + _UNIT
    + r") inclusive",
    re.I | re.ASCII,
)
_SKIP = re.compile(
    r"\b(if|or|not|and|no|unless|except|either|historical|previous|old|approximate|estimated|must|should|shall|may|might|usually|never|could|would|suggested|proposed|depending|excluding|per|optional|target|combined|total|each|every|average|maximum|minimum|draft|obsolete|deprecated|former|superseded|hypothetical|example|recommended|preferred)\b",
    re.I,
)
_DEPRECATED = re.compile(
    r"\b(obsolete|void|superseded|deprecated|withdrawn|cancelled|draft|illustrative|example|historical)\b",
    re.I,
)
_LIVE = re.compile(
    r"^(?:revision|issue|version) [-a-z0-9_]+ (?:is )?(?:controlling|current|active|in force)[.!]?$",
    re.I,
)


@dataclass(frozen=True)
class Bound:
    name: str
    scope: str
    op: str
    original: str
    unit: str
    quote: str

    @property
    def reducer(self):
        if self.scope == "sum":
            return "Sum"
        if self.scope == "value":
            return "V"
        return "Min" if self.op[0] == ">" else "Max"

    @property
    def q(self):
        return Q(self.original, self.unit)

    def identify(self, source, j):
        raw = source.fingerprint + "|" + str(j) + "|" + self.quote
        return source.code + "." + str(j) + "." + digest(raw.encode())[:8]

    def data(self, source, j):
        return dict(
            receipt=self.identify(source, j),
            subject=self.name,
            scope=self.scope,
            reduce=self.reducer,
            operator=self.op,
            value=self.original,
            unit=self.unit,
            quote=self.quote,
        )


def clause(sentence):
    if not 6 <= len(sentence) <= 380 or sentence.endswith(("!", "?")):
        return []
    raw = sentence.removesuffix(".").removesuffix(";").strip()
    m = _CMP.fullmatch(raw)
    if not m or _SKIP.search(m[2]):
        return []
    prefix, name, modal, tail = m.groups()
    name = name.casefold()
    scope = _SCOPE[prefix.casefold()]
    one = _ONE.fullmatch(tail)
    multiple = _BOTH.fullmatch(tail)
    if one:
        rel, v, u = one.groups()
        rel = rel.casefold()
        if rel.isalpha() or " " in rel:
            if rel in ("not exceed", "not fall below"):
                if modal.casefold() not in ("shall ", "must "):
                    return []
            elif modal.casefold() not in ("shall be ", "must be "):
                return []
        elif modal.casefold() not in ("", "is "):
            return []
        op = _RELATIONS[rel]
        if op == "==" and scope == "each":
            return []
        result = [Bound(name, scope, op, v, u, sentence)]
    elif multiple and modal.casefold() in ("must be ", "shall be "):
        a, u, b, v = multiple.groups()
        result = [
            Bound(name, scope, ">=", a, u, sentence),
            Bound(name, scope, "<=", b, v, sentence),
        ]
    else:
        return []
    for item in result:
        # The unit vocabulary is case-sensitive. Reject invalid and huge scalars.
        _ = item.q
    return result


def coherent(span):
    if len({x.q.dim for x in span}) != 1:
        return False
    lo, hi = None, None
    for b in span:
        v = b.q.value
        if b.op[0] in ">=":
            if lo is not None:
                return False
            lo = (v, b.op != ">")
        if b.op[0] in "<=":
            if hi is not None:
                return False
            hi = (v, b.op != "<")
    if lo is None or hi is None:
        return True
    return lo[0] < hi[0] or (lo[0] == hi[0] and lo[1] and hi[1])


def limits(book, source):
    if not isinstance(source, str) or source not in book.items:
        raise FormatError("read this source before requesting limits")
    src = book.items[source]
    raw = src.body
    observed = []
    old = False
    over = False
    ignored = 0
    with localcontext() as c:
        c.prec = 120
        for sentence in re.split(r"(?<=[.!?;])\s+", raw):
            if _DEPRECATED.search(sentence):
                old = True
            if _LIVE.fullmatch(sentence):
                old = False
            if old:
                continue
            try:
                matches = clause(sentence)
            except (MeasureError, ArithmeticError, ValueError):
                ignored += 1
                continue
            observed.extend(matches)
            if len(observed) > 144:
                over = True
                break
        groups = {}
        for b in observed:
            groups.setdefault((b.scope, b.name), []).append(b)
        conflicts = {k for k, v in groups.items() if not coherent(v)}
        found = [
            b.data(src, i)
            for i, b in enumerate(observed)
            if (b.scope, b.name) not in conflicts
        ]
    return dict(
        found=[] if over else found[:48],
        conflicts=len(conflicts),
        unsupported_units=ignored,
        truncated=over or len(found) > 48,
        warning="Partial dimensional clauses only. Check controlling edition, applicability, exceptions, fields and omissions before binding.",
    )


def compile_limits(book, bindings):
    if not isinstance(bindings, list) or not 1 <= len(bindings) <= 48:
        raise FormatError("select one to 48 limits")
    refs = {}
    out = []
    used = set()
    for link in bindings:
        if not isinstance(link, dict) or set(link) - {"receipt", "field", "unit"}:
            raise FormatError("choose a receipt and a field. Unit is optional.")
        code = link.get("receipt")
        field = link.get("field")
        if not isinstance(code, str) or len(code) > 42 or code in used:
            raise FormatError("invalid or repeated limit receipt")
        if not isinstance(field, str) or not field.strip() or len(field) > 240:
            raise FormatError("need a short field address")
        if any(ord(c) < 32 for c in field):
            raise FormatError("invalid field address")
        used.add(code)
        key = code.partition(".")[0]
        if key not in refs:
            refs[key] = {x["receipt"]: x for x in limits(book, key)["found"]}
        if code not in refs[key]:
            raise FormatError("no matching constraint in this observation")
        row = refs[key][code]
        unit = link.get("unit", row["unit"])
        if not isinstance(unit, str) or not unit.strip() or len(unit) > 72:
            raise FormatError("expected unit for the output field")
        try:
            Q(1, row["unit"]).same(Q(1, unit))
        except (MeasureError, ArithmeticError) as e:
            raise FormatError("output unit and source differ in dimension") from e
        left = row["reduce"] + "(" + json.dumps(field) + "," + json.dumps(unit) + ")"
        # Decimal canonicalization avoids octal-looking integers or binary float conversion.
        right = "Q(" + str(Decimal(row["value"])) + "," + json.dumps(row["unit"]) + ")"
        out.append(
            dict(
                id="bound_" + code.replace(".", "_"),
                test=left + " " + row["operator"] + " " + right,
                source=key,
                quote=row["quote"],
            )
        )
    return out
