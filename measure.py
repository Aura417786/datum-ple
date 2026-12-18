"""Small, closed expression language over dimensioned values extracted from deliveries."""

from __future__ import annotations

import ast
import operator
import re
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from typing import Any, Callable


class MeasureError(ValueError):
    """An invalid or incomplete quantitative check."""


# Dimensions are length, mass, time, electric current, temperature difference,
# and currency. All factors below are relative to m, kg, s, A, K and USD.
_DIMLESS = (0, 0, 0, 0, 0, 0)
_LIMIT = 100
_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_SCALE: dict[str, tuple[Decimal, tuple[int, ...]]] = {}


def _register(code, dimension, **aliases):
    _SCALE[code] = (Decimal(1), dimension)
    for k, v in aliases.items():
        _SCALE[k] = (Decimal(str(v)), dimension)


_register("1", _DIMLESS, **{"%": "0.01", "ppm": "1e-6"})
_register(
    "m",
    (1, 0, 0, 0, 0, 0),
    cm="1e-2",
    mm="1e-3",
    um="1e-6",
    nm="1e-9",
    km=1000,
    ft="0.3048",
    yd="0.9144",
    mi="1609.344",
    **{"in": "0.0254"},
)
_register(
    "kg",
    (0, 1, 0, 0, 0, 0),
    g="0.001",
    mg="1e-6",
    t=1000,
    lb="0.45359237",
    lbm="0.45359237",
)
_register(
    "s", (0, 0, 1, 0, 0, 0), ms="1e-3", us="1e-6", min=60, h=3600, hr=3600, d=86400
)
_register("A", (0, 0, 0, 1, 0, 0), mA="1e-3", kA=1000)
_register("K", (0, 0, 0, 0, 1, 0), deltaC=1)
_register("USD", (0, 0, 0, 0, 0, 1), cent="0.01", kUSD=1000)
_register("Hz", (0, 0, -1, 0, 0, 0), kHz=1000, MHz="1e6")
_register(
    "N",
    (1, 1, -2, 0, 0, 0),
    kN=1000,
    MN="1e6",
    lbf="4.4482216152605",
    kip="4448.2216152605",
)
_register(
    "Pa",
    (-1, 1, -2, 0, 0, 0),
    kPa=1000,
    MPa="1e6",
    GPa="1e9",
    bar="1e5",
    psi="6894.757293168361",
    ksi="6894757.293168361",
)
_register(
    "J",
    (2, 1, -2, 0, 0, 0),
    kJ=1000,
    MJ="1e6",
    GJ="1e9",
    Wh=3600,
    kWh="3.6e6",
    MWh="3.6e9",
)
_register("W", (2, 1, -3, 0, 0, 0), mW="1e-3", kW=1000, MW="1e6")
_register("V", (2, 1, -3, -1, 0, 0), mV="1e-3", kV=1000)
_register("ohm", (2, 1, -3, -2, 0, 0), mohm="1e-3", kohm=1000, Mohm="1e6")
_register("C", (0, 0, 1, 1, 0, 0), Ah=3600, mAh="3.6")
_SCALE["L"] = (Decimal("0.001"), (3, 0, 0, 0, 0, 0))
_SCALE["mL"] = (Decimal("1e-6"), (3, 0, 0, 0, 0, 0))
_SCALE["USgal"] = (Decimal("0.003785411784"), (3, 0, 0, 0, 0, 0))


def _bounded(v):
    if not v.is_finite() or abs(v.adjusted()) > _LIMIT:
        raise MeasureError("non-finite or excessive magnitude")
    return v


def _decimal(v):
    if type(v) not in {Decimal, int, float, str}:
        raise MeasureError("expected a decimal number")
    text = str(v).strip()
    if len(text) > 90 or not re.fullmatch(_NUMBER, text):
        raise MeasureError("invalid numeric text")
    try:
        return _bounded(Decimal(text))
    except DecimalException as exc:
        raise MeasureError("invalid decimal") from exc


def _dims(a, b, sign=1):
    ds = tuple(x + sign * y for x, y in zip(a, b, strict=True))
    if max(map(abs, ds)) > 36:
        raise MeasureError("excessive dimensional power")
    return ds


def _unit(unit):
    if not isinstance(unit, str) or len(unit) > 72:
        raise MeasureError("unit must be short text")
    word = (
        unit.strip()
        .replace("Ω", "ohm")
        .replace("µ", "u")
        .replace("μ", "u")
        .replace("·", "*")
        .replace("²", "^2")
        .replace("³", "^3")
    )
    if not word:
        return Decimal(1), _DIMLESS
    factor = Decimal(1)
    dim = _DIMLESS
    sign = 1
    for i, t in enumerate(re.split(r"([*/])", word)):
        if i % 2:
            sign = -1 if t == "/" else 1
            continue
        part = re.fullmatch(r"([a-zA-Z%]+|1)(?:\^(-?[0-9])|([23]))?", t.strip())
        if not part or part[1] not in _SCALE:
            raise MeasureError(f"unrecognized unit {t[:32]!r}")
        exp = int(part[2] or part[3] or "1") * sign
        if exp == 0 or abs(exp) > 6:
            raise MeasureError("unit exponent must be in ±1…6")
        scale, power = _SCALE[part[1]]
        factor = _bounded(factor * scale**exp)
        dim = _dims(dim, power, exp)
    return factor, dim


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    dim: tuple[int, ...]

    def __post_init__(self):
        _bounded(self.value)
        if max(map(abs, self.dim)) > 36:
            raise MeasureError("excessive dimensional power")

    def same(self, other):
        if not isinstance(other, Quantity) or self.dim != other.dim:
            raise MeasureError(
                f"incompatible dimensions {self.dim} and {getattr(other, 'dim', None)}"
            )
        return other

    def __mul__(self, other):
        return Quantity(self.value * other.value, _dims(self.dim, other.dim))

    def __truediv__(self, other):
        if not other.value:
            raise MeasureError("division by zero")
        return Quantity(self.value / other.value, _dims(self.dim, other.dim, -1))

    def __add__(self, other):
        return Quantity(self.value + self.same(other).value, self.dim)

    def __sub__(self, other):
        return Quantity(self.value - self.same(other).value, self.dim)

    def __lt__(self, other):
        return self.value < self.same(other).value

    def __neg__(self):
        return Quantity(-self.value, self.dim)

    def power(self, exp):
        if (
            exp.dim != _DIMLESS
            or exp.value != int(exp.value)
            or not 0 < abs(exp.value) <= 6
        ):
            raise MeasureError("integer power must be in ±1…6")
        if not self.value and exp.value < 0:
            raise MeasureError("division by zero")
        n = int(exp.value)
        return Quantity(self.value**n, tuple(x * n for x in self.dim))

    def sqrt(self):
        if self.value < 0 or any(x % 2 for x in self.dim):
            raise MeasureError("invalid square root")
        return Quantity(self.value.sqrt(), tuple(x // 2 for x in self.dim))

    def show(self):
        units = "*".join(
            f"{u}^{d}" if d != 1 else u
            for u, d in zip(["m", "kg", "s", "A", "K", "USD"], self.dim, strict=True)
            if d
        )
        return f"{self.value.normalize()} {units}".strip()


def Q(value, unit=""):
    factor, dim = _unit(unit)
    return Quantity(_decimal(value) * factor, dim)


def number(cell, unit=None):
    """An explicit unit in the file wins. A requested unit must still be compatible."""
    declared = None
    if isinstance(cell, dict) and "value" in cell and "unit" in cell:
        declared = cell["unit"]
        if not isinstance(declared, str) or not declared.strip():
            raise MeasureError("empty unit")
        value = cell["value"]
    elif isinstance(cell, str):
        if len(cell) > 170:
            raise MeasureError("numeric field is too long")
        part = re.fullmatch(r"(" + _NUMBER + r")\s*(.*)", cell.strip())
        if not part:
            raise MeasureError("expected a numeric field")
        value, declared = part[1], part[2] or None
    else:
        value = cell
    v = Q(value, declared or unit or "")
    if unit is not None:
        v.same(Q(1, unit))
    return v


_MATH = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: Quantity.power,
}
_COMPARE = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.Gt: operator.gt,
    ast.LtE: operator.le,
    ast.GtE: operator.ge,
}


class _Formula:
    def __init__(self, expression, lookup):
        if not isinstance(expression, str) or len(expression) > 650:
            raise MeasureError("bad rule length")
        self.source = expression.strip()
        self.lookup = lookup
        self.node = ast.parse(self.source, mode="eval").body
        if sum(1 for _ in ast.walk(self.node)) > 94:
            raise MeasureError("too many rule nodes")
        self.reads = 0
        self.notes = []

    @staticmethod
    def text(node):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            raise MeasureError("expected quoted text")
        return node.value

    def field(self, node):
        if self.reads >= 16:
            raise MeasureError("too many file selectors")
        self.reads += 1
        return self.lookup(self.text(node))

    def numeric(self, node):
        if isinstance(node, ast.Constant) and type(node.value) in {float, int}:
            return Q(ast.get_source_segment(self.source, node))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            q = self.numeric(node.operand)
            return -q if isinstance(node.op, ast.USub) else q
        if isinstance(node, ast.BinOp) and type(node.op) in _MATH:
            return _MATH[type(node.op)](
                self.numeric(node.left), self.numeric(node.right)
            )
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
        ):
            name, args = node.func.id, node.args
            if name == "Q" and len(args) == 2:
                v = self.numeric(args[0])
                if v.dim != _DIMLESS:
                    raise MeasureError("Q can only label a bare scalar")
                return Q(v.value, self.text(args[1]))
            if name in ("V", "Sum", "Min", "Max") and len(args) in (1, 2):
                val = self.field(args[0])
                unit = self.text(args[1]) if len(args) > 1 else None
                if name == "V":
                    return number(val, unit)
                if not isinstance(val, list) or not 1 <= len(val) <= 20000:
                    raise MeasureError(f"{name} needs a nonempty bounded array")
                values = [number(v, unit) for v in val]
                if name == "Sum":
                    return sum(values[1:], values[0])
                return (min if name == "Min" else max)(values)
            if name == "Count" and len(args) == 1:
                val = self.field(args[0])
                if not isinstance(val, list):
                    raise MeasureError("Count needs an array")
                return Q(len(val))
            if name in ("abs", "sqrt") and len(args) == 1:
                q = self.numeric(args[0])
                if name == "abs":
                    return -q if q.value < 0 else q
                return q.sqrt()
            if name in ("min", "max") and len(args) >= 2:
                return (min if name == "min" else max)(self.numeric(a) for a in args)
        raise MeasureError("unsupported arithmetic expression")

    def predicate(self, node):
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
            return all([self.predicate(v) for v in node.values])
        start = self.reads
        if isinstance(node, ast.Compare) and all(
            type(op) in _COMPARE for op in node.ops
        ):
            prev = self.numeric(node.left)
            result = True
            for op, expr in zip(node.ops, node.comparators, strict=True):
                value = prev.same(self.numeric(expr))
                if not _COMPARE[type(op)](prev.value, value.value):
                    result = False
                    self.notes.append(
                        f"values in canonical units: {prev.show()} vs {value.show()}"
                    )
                prev = value
            if start == self.reads:
                raise MeasureError("each check must read the proposed work")
            return result
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
            and len(node.args) == 2
        ):
            name = node.func.id
            if name in ("Text", "Contains"):
                val = self.field(node.args[0])
                arg = self.text(node.args[1])
                if not isinstance(val, str) or not arg:
                    raise MeasureError("expected nonempty text comparison")
                return val == arg if name == "Text" else arg in val
        raise MeasureError("expected a comparison or text test")


def _run(expression, lookup: Callable[[str], Any], check):
    try:
        with localcontext() as context:
            context.prec = 120
            f = _Formula(expression, lookup)
            if check:
                return f.predicate(f.node), f.notes
            v = f.numeric(f.node)
            if not f.reads:
                raise MeasureError("objective must be measured on output")
            return v, []
    except MeasureError:
        raise
    except (
        ArithmeticError,
        KeyError,
        IndexError,
        SyntaxError,
        RecursionError,
        TypeError,
        UnicodeError,
        ValueError,
    ) as e:
        raise MeasureError("unreadable rule or field: " + str(e)[:160]) from e


def review(expression, lookup):
    return _run(expression, lookup, True)


def prove(expression, lookup):
    return review(expression, lookup)[0]


def evaluate(expression, lookup):
    return _run(expression, lookup, False)[0]
