"""Two short routes through the same units and file gates used by full plans."""

from __future__ import annotations

import re
from decimal import localcontext

from bundle import FormatError, output_path
from delivery import Project
from measure import Q, _Formula

# Literal suffixes are syntactic sugar for Q, interpreted by the same evaluator.
_SUFFIX = re.compile(
    r"(?<![\w.])((?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)\s*(?![eE][+-]?[0-9])([A-Za-zµμΩ%]+(?:\^-?[1-6]|[²³23])?(?:[/·*][A-Za-zµμΩ]+(?:\^-?[1-6]|[²³23])?)*)(?![\w.])"
)


def plain(expression):
    if not isinstance(expression, str) or len(expression) > 650:
        raise FormatError("short arithmetic expression required")
    if '"' in expression or "'" in expression:
        return expression
    cleaned = expression.replace("×", "*").replace("−", "-").replace("÷", "/")
    return _SUFFIX.sub(lambda m: "Q(" + m[1] + ',"' + m[2] + '")', cleaned)


def integer_only(brief):
    """Explicit response format, never inferred from a case or from its answer."""
    if not isinstance(brief, str) or len(brief) > 9000:
        return False
    t = " ".join(brief.lower().split())
    if not re.search(r"\binteger\b", t):
        return False
    if not re.search(r"\b(reply|report|return|respond|response|output|answer)\b", t):
        return False
    if not re.search(r"\bonly\b|\bsingle integer\b", t):
        return False
    if re.search(
        r"\b(plus|and|with|including|include|append|followed by|along with)\s+(?:(?:its|the|measurement)\s+)?units?\b",
        t,
    ):
        return False
    if re.search(
        r"/app/|\.(?:txt|json|csv|xls[xm]?|md|pdf|zip|py|docx)\b|\b(?:json|yaml|spreadsheet|table|csv|array|list|attachment|archive|download|upload|diagram|code block)\b",
        t,
    ):
        return False
    t = re.sub(
        r"(?:\bno (?:units?,? |explanations?,? |or )*|\b(?:do not|never) (?:write|create|save|generate|produce|return) (?:any |a )?|\bwithout (?:units? or )?)files?\b",
        "",
        t,
    )
    if re.search(r"\bfiles?\b", t):
        return False
    for sentence in re.split(r"[.;!?]", t):
        if "integer" in sentence and re.search(
            r"\b(reply|report|return|respond|response|output|answer)\b", sentence
        ):
            return bool(
                re.search(
                    r"\bonly\b.{0,85}\binteger\b|\binteger (?:only|alone)\b", sentence
                )
            )
    return False


def quantity(expression, unit=""):
    """Compute on explicit literals. Deliberately no file lookups or Python eval."""

    def forbidden(_):
        raise FormatError(
            "Use explicit quantities here. File references belong in the plan."
        )

    if not isinstance(unit, str) or len(unit) > 55:
        raise FormatError("supply a short output unit")
    try:
        with localcontext() as ctx:
            ctx.prec = 90
            engine = _Formula(plain(expression), forbidden)
            result = engine.numeric(engine.node)
            scale = result.same(Q(1, unit))
            y = result.value / scale.value
            # Only displayed text is rounded. State the precision explicitly.
            ctx.prec = 32
            value = format(y.normalize(), "f") if y else "0"
            if len(value) > 300:
                value = str(y.normalize())
            return dict(
                value=value,
                unit=unit,
                significant_digits_max=32,
                canonical=result.show(),
            )
    except (
        ArithmeticError,
        TypeError,
        ValueError,
        SyntaxError,
        RecursionError,
        UnicodeError,
    ) as e:
        raise FormatError(
            "quantity failed: "
            + str(e)[:190]
            + ". Example expression: (3 m - 20 cm) / 2. Set unit to cm. For unlabelled numbers leave unit empty."
        ) from e


_ABSENT = object()


async def deliver(project: Project, path, content, revision="", also=_ABSENT):
    """Short route for complete UTF-8 packages, preserving every existing gate."""
    if also is _ABSENT:
        also = []
    if not isinstance(also, list) or len(also) > 39:
        raise FormatError("also takes an array of up to 39 additional text files")
    if not isinstance(revision, str) or len(revision) > 1200:
        raise FormatError("use a short revision note")
    documents = [{"path": path, "content": content}, *also]
    absolute = {}
    for item in documents:
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise FormatError("each short file needs exactly path and content")
        target = output_path(item["path"], project.session.workdir)
        if target in absolute:
            raise FormatError("duplicate destination")
        text = item["content"]
        if not isinstance(text, str) or len(text) > 300000:
            raise FormatError(
                "each file needs UTF-8 text up to 300000 characters. Use scratch and offer for larger payloads."
            )
        absolute[target] = text
    if sum(map(len, absolute.values())) > 500000:
        raise FormatError("use scratch and offer for large files")
    if not project.contract:
        await project.plan(
            [
                {"key": "file" if not i else f"file{i + 1}", "path": full}
                for i, full in enumerate(absolute)
            ]
        )
    targets = project.contract.paths
    if set(absolute) != set(targets.values()):
        raise FormatError(
            "Another target is planned. Supply every declared file with deliver and also, or use offer."
        )
    return await project.offer(
        [{"key": key, "content": absolute[target]} for key, target in targets.items()],
        revision=revision,
    )
