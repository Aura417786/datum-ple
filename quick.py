"""Two short routes through the same units and file gates used by full plans."""

from __future__ import annotations

from decimal import localcontext

from bundle import FormatError, output_path
from delivery import Project
from measure import Q, _Formula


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
            engine = _Formula(expression, forbidden)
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
        raise FormatError("quantity failed: " + str(e)[:190]) from e


async def deliver(project: Project, path, content, revision=""):
    """Publish one text file. No replacement permission or weakening of a plan."""
    if not isinstance(content, str) or len(content) > 300000:
        raise FormatError(
            "Single file needs UTF-8 text up to 300000 characters. Use scratch and offer for larger payloads."
        )
    if not isinstance(revision, str) or len(revision) > 1200:
        raise FormatError("use a short revision note")
    full = output_path(path, project.session.workdir)
    if not project.contract:
        await project.plan([{"key": "file", "path": full}])
    only = project.contract.paths
    if len(only) != 1 or next(iter(only.values())) != full:
        raise FormatError(
            "Another target is planned. Supply every declared file with offer."
        )
    key = next(iter(only))
    return await project.offer([{"key": key, "content": content}], revision=revision)
