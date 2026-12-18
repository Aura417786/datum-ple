"""Bounded document evidence. The native renderer runs in a separate process."""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from bundle import MAX_PART, FormatError, digest, members


def _seq(name):
    return int(re.search(r"(\d+)\.xml$", name)[1])


def _xml(data):
    if (
        len(data) > 12000000
        or b"\0" in data
        or re.search(rb"<!\s*(DOCTYPE|ENTITY)", data, re.I)
    ):
        raise FormatError("unsupported XML encoding, length or DTD")
    return ET.fromstring(data)


def _label(node):
    return node.tag.rsplit("}", 1)[-1]


def _words(node):
    return "".join((t.text or "") for t in node.iter() if _label(t) == "t")


def _office(data, kind, index):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n.filename for n in members(z)]
        if kind == ".docx":
            if index != 1:
                raise FormatError("Word extraction uses one text stream")
            root = _xml(z.read("word/document.xml"))
            lines = [_words(t) for t in root.iter() if _label(t) == "p"]
            return {
                "text": "\n".join(lines),
                "unit": "document body, no pagination or headers",
                "pages": 1,
            }
        if kind == ".pptx":
            paths = sorted(
                [s for s in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", s)],
                key=_seq,
            )
            key = paths[index - 1]
            root = _xml(z.read(key))
            lines = [_words(t) for t in root.iter() if _label(t) == "p"]
            return {
                "text": "\n".join(lines),
                "unit": key + " (numeric part order)",
                "pages": len(paths),
            }
        paths = sorted(
            [s for s in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", s)],
            key=_seq,
        )
        key = paths[index - 1]
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = [
                _words(t)
                for t in _xml(z.read("xl/sharedStrings.xml"))
                if _label(t) == "si"
            ]
        tab_names = [
            n.get("name")
            for n in _xml(z.read("xl/workbook.xml")).iter()
            if _label(n) == "sheet"
        ]
        lines = []
        for row in _xml(z.read(key)).iter():
            if _label(row) != "row":
                continue
            cells = []
            for c in row:
                if _label(c) != "c":
                    continue
                record = {_label(n): n.text or "" for n in c}
                val = record.get("v", "")
                if c.get("t") == "s" and val.isdigit():
                    val = shared[int(val)]
                elif c.get("t") == "inlineStr":
                    val = _words(c)
                if "f" in record:
                    val = "=" + record["f"] + " [cached " + val + "]"
                cells.append(c.get("r", "?") + "=" + val)
            lines.append(" | ".join(cells))
        return {
            "text": "\n".join(lines),
            "unit": key + " (numeric part order, values unformatted, no recalculation)",
            "pages": len(paths),
            "tab_names": tab_names[:100],
        }


async def _render(data, kind, page, crop, image):
    # No model credentials or task directory are inherited by the rendering process.
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "WINDIR",
            "SYSTEMROOT",
            "PATH",
            "LANG",
            "TMP",
            "TEMP",
            "TMPDIR",
            "PYTHONPATH",
        }
    }
    argv = [
        sys.executable,
        "-B",
        "-s",
        str(Path(__file__).with_name("render.py")),
        json.dumps([kind, page, crop, image]),
    ]
    if os.name == "nt":
        import subprocess

        flags = {"creationflags": subprocess.CREATE_NO_WINDOW}
    else:
        flags = {}
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
        **flags,
    )
    try:
        raw, _ = await asyncio.wait_for(proc.communicate(data), timeout=23)
        if proc.returncode or len(raw) > 5000000:
            raise FormatError("unsupported, oversized or unreadable sheet")
        obj = json.loads(raw)
        if "error" in obj:
            raise FormatError("render failed (" + obj["error"] + ")")
        return obj, obj.pop("jpeg", None)
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()


async def view(data, name, page=1, crop=None, image=False):
    if type(page) is not int or not 1 <= page <= 5000 or type(image) is not bool:
        raise FormatError("page is one-based")
    crop = [0.0, 0.0, 1.0, 1.0] if crop is None else crop
    if (
        not isinstance(crop, list)
        or len(crop) != 4
        or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in crop)
        or crop[2] - crop[0] < 0.008
        or crop[3] - crop[1] < 0.008
    ):
        raise FormatError(
            "crop needs normalized top-left x1,y1,x2,y2 with positive area"
        )
    if len(data) > MAX_PART:
        raise FormatError("document exceeds 40 MiB")
    try:
        key, sep, member = name.partition("!")
        if sep:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                valid = {p.filename for p in members(z)}
                if member not in valid:
                    raise FormatError("archive member not found")
                data = z.read(member)
            key = member
        suffix = PurePosixPath(key).suffix.lower()
        picture = None
        if suffix in (
            ".pdf",
            ".jpg",
            ".jpeg",
            ".png",
            ".webp",
            ".tif",
            ".tiff",
            ".bmp",
        ):
            info, picture = await _render(data, suffix, page, crop, image)
        elif suffix in (".docx", ".pptx", ".xlsx"):
            info = _office(data, suffix, page)
        elif suffix == ".zip":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                info = {
                    "text": "\n".join(
                        f"{p.filename}  {p.file_size}" for p in members(z)
                    ),
                    "unit": "archive members",
                }
        else:
            if len(data) > 12 * 1024 * 1024 or b"\0" in data:
                raise FormatError("use a task tool for large or binary files")
            info = {"text": data.decode("utf-8-sig"), "unit": "text"}
        info.update(sha256=digest(data), page=page, bytes=len(data))
        return info, picture
    except FormatError:
        raise
    except (
        ValueError,
        RuntimeError,
        KeyError,
        OSError,
        TimeoutError,
        OverflowError,
        IndexError,
        ET.ParseError,
        zipfile.BadZipFile,
    ) as exc:
        raise FormatError(
            "cannot decode this file or page: " + type(exc).__name__
        ) from exc
