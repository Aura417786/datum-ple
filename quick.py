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


def named_neighbor(project, target):
    """Only an explicitly mentioned peer of an existing short-route file.

    No discovery of missing paths. The model must ask for the exact name.
    A manual plan or an unrelated directory never changes through this path.
    """
    parent, name = target.rsplit("/", 1)
    if any(p.rsplit("/", 1)[0] != parent for p in project.contract.paths.values()):
        return False
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}\.[A-Za-z0-9]{1,10}", name):
        return False
    instruction = project.session.instruction
    if not isinstance(instruction, str) or len(instruction) > 36000:
        return False
    choices = [target, name]
    start = project.session.workdir.rstrip("/") + "/"
    if target.startswith(start):
        choices.append(target[len(start) :])
    expr = (
        r"(?<![\w./-])(?:"
        + "|".join(re.escape(v) for v in choices)
        + r")(?![\w/-]|\.\w)"
    )
    match = False
    for line in re.split(r"(?<=[.!?;])\s+|\n+", instruction):
        if not re.search(expr, line):
            continue
        if re.search(
            r"\b(omit|avoid|not|except|without|exclude|never|forbid|forbidden|don't|obsolete|deprecated|previous|formerly|example|discard|skip|input|original|instead|optional)\b",
            line,
            re.I,
        ):
            return False
        match = True
    return match


async def supplement(project, extra):
    old = project.contract
    if not (
        project.winner
        and not project.pending
        and old.mark == getattr(project, "quick_mark", None)
        and not old.rules
        and not old.goal
        and not old.script
        and len(old.paths) + len(extra) <= 40
        and all(named_neighbor(project, p) for p in extra)
    ):
        raise FormatError(
            "Use plan(extend=true) to add explicit output files, then offer all files. Use reuse=true on unchanged ones."
        )
    files = [
        dict(key=f"file{i}", path=p) for i, p in enumerate(extra, len(old.paths) + 1)
    ]
    batch = [dict(key=k, reuse=True) for k in old.paths]
    batch.extend({"key": v["key"], "content": extra[v["path"]]} for v in files)
    # Extend and recheck as one operation for this caller. A failed proposal
    # cannot loosen an existing constraint or silently change a prior handoff.
    previous = project.winner
    answer = project.session.final_message
    await project.plan(files, extend=True)
    try:
        result = await project.offer(batch)
        if result["action"] == "publish":
            project.quick_mark = project.contract.mark
            result["reused"] = list(old.paths.values())
        return result
    finally:
        if project.winner is previous:
            project.contract = old
            project.quick_mark = old.mark
            if not project.issue:
                project.session.final_message = answer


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
    automatic = not project.contract
    if not project.contract:
        await project.plan(
            [
                {"key": "file" if not i else f"file{i + 1}", "path": full}
                for i, full in enumerate(absolute)
            ]
        )
    targets = project.contract.paths
    if set(absolute).isdisjoint(targets.values()) and project.winner:
        return await supplement(project, absolute)
    if set(absolute) != set(targets.values()):
        raise FormatError(
            "Another target is planned. Supply every declared file with deliver and also, or use offer."
        )
    result = await project.offer(
        [{"key": key, "content": absolute[target]} for key, target in targets.items()],
        revision=revision,
    )
    if automatic and result["action"] == "publish":
        project.quick_mark = project.contract.mark
    return result
