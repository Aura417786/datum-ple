"""Validation and field lookup over the actual bytes offered to the evaluator."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import stat
import unicodedata
import zipfile
from decimal import Decimal, DecimalException
from pathlib import PurePosixPath
from types import MappingProxyType
from xml.etree import ElementTree

MAX_PART = 40 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_TEXT = 10 * 1024 * 1024
MAX_UNPACKED = 100 * 1024 * 1024
ALIAS = re.compile(r"[A-Za-z][A-Za-z_0-9-]{0,47}")
RESTRICTED = frozenset(
    {
        "tests",
        "test",
        "grader",
        "graders",
        "grading",
        "verifier",
        "artifacts",
        "artifact",
        "dev_artifacts",
        "dev-artifacts",
        "devartifacts",
        "reference_solution",
        "solutions",
        "oracle",
        "__pycache__",
        "secrets",
        "proc",
        "sys",
        "dev",
        "etc",
    }
)


class FormatError(ValueError):
    pass


def _clean(path, *, absolute=False):
    if not isinstance(path, str) or not 1 <= len(path) <= 720 or path != path.strip():
        raise FormatError("need a bounded file path")
    if (
        any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in path)
        or "\\" in path
    ):
        raise FormatError("invalid file path")
    key = path.removeprefix("/") if absolute else path
    parts = key.split("/")
    if ":" in key or any(p in ("", ".", "..") or len(p.encode()) > 242 for p in parts):
        raise FormatError("noncanonical path")
    return parts


def proof_path(path, workdir):
    _clean(path, absolute=True)
    cwd = PurePosixPath(workdir)
    if not cwd.is_absolute():
        raise FormatError("invalid work directory")
    full = str(cwd / path)
    parts = _clean(full, absolute=True)
    roots = {
        "/app",
        "/filesystem",
        "/workspace",
        "/data",
        "/input",
        "/inputs",
        "/output",
        "/outputs",
        "/mnt/data",
        "/tmp",
        "/work",
    }
    if str(cwd) != "/":
        roots.add(str(cwd))
    if not any(full.startswith(root + "/") for root in roots):
        raise FormatError("use task files under the supplied project roots")
    for p in parts:
        p = p.casefold()
        if p.startswith(".") or p in RESTRICTED or p.endswith((".env", ".pem", ".key")):
            raise FormatError("private or evaluator-owned path")
    return full


def output_path(path, workdir):
    full = proof_path(path, workdir)
    if any(
        full.startswith(x)
        for x in ("/app/tools/", "/app/input/", "/input/", "/inputs/", "/tmp/")
    ):
        raise FormatError(
            "publish to a final task location, not tools, scratch or inputs"
        )
    return full


def _object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise FormatError(f"duplicate JSON key {key[:80]}")
        result[key] = value
    return result


def _reject_value(s):
    raise FormatError("non-finite JSON number")


def _structure(v, depth=0):
    if depth > 80:
        raise FormatError("document nesting too deep")
    if isinstance(v, dict):
        for k, w in v.items():
            k.encode("utf-8")
            _structure(w, depth + 1)
    elif isinstance(v, list):
        for w in v:
            _structure(w, depth + 1)
    elif isinstance(v, str):
        v.encode("utf-8")
    elif isinstance(v, float) and not math.isfinite(v):
        raise FormatError("invalid float")


def _measured(token):
    # Parse delivered numbers before any conversion to binary floating point.
    # Keep normal wire and function-argument parsing JSON-serializable.
    if len(token) > 1000:
        raise FormatError("excessive numeric literal")
    try:
        value = Decimal(token)
    except DecimalException as exc:
        raise FormatError("invalid decimal") from exc
    if not value.is_finite() or abs(value.adjusted()) > 10000:
        raise FormatError("excessive decimal exponent")
    return value


def parse_json(text, *, exact=False):
    try:
        obj = json.loads(
            text,
            object_pairs_hook=_object,
            parse_constant=_reject_value,
            parse_float=_measured if exact else float,
        )
        _structure(obj)
        return obj
    except FormatError:
        raise
    except (UnicodeError, RecursionError, ValueError, TypeError, OverflowError) as exc:
        raise FormatError("invalid JSON: " + str(exc)[:128]) from exc


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _text(data):
    if len(data) > MAX_TEXT:
        raise FormatError("text exceeds 10 MiB")
    s = data.decode("utf-8-sig")
    if "\x00" in s or not s.strip():
        raise FormatError("empty or NUL-containing text")
    return s


def _sheet(data, suffix):
    it = csv.reader(
        io.StringIO(_text(data), newline=""),
        delimiter="\t" if suffix == ".tsv" else ",",
        strict=True,
    )
    fields = next(it, [])
    if (
        not fields
        or any(not k.strip() for k in fields)
        or len(set(fields)) != len(fields)
    ):
        raise FormatError("missing or duplicate column name")
    records = []
    for row in it:
        if not row:
            continue
        if len(row) != len(fields):
            raise FormatError("ragged table at CSV line " + str(it.line_num))
        if (len(records) + 1) * len(fields) > 300000:
            raise FormatError("table exceeds cell limit")
        records.append(dict(zip(fields, row, strict=True)))
    return records


def _member_name(name):
    return unicodedata.normalize("NFC", name).casefold()


def members(z):
    """Never extract participants' archives to the local filesystem."""
    seen = set()
    dirs = set()
    leaves = set()
    size = 0
    entries = z.infolist()
    if not entries or len(entries) > 3000:
        raise FormatError("empty or very large archive")
    for info in entries:
        name = info.filename.rstrip("/") if info.is_dir() else info.filename
        if info.orig_filename != info.filename:
            raise FormatError("NUL in archive name")
        _clean(name)
        key = _member_name(name)
        if key in seen:
            raise FormatError("ambiguous archive name: " + name[:96])
        seen.add(key)
        dirs.update(str(p) for p in PurePosixPath(key).parents if str(p) != ".")
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or info.flag_bits & 1:
            raise FormatError("archive contains a link, device or encrypted part")
        if info.is_dir():
            dirs.add(key)
            continue
        leaves.add(key)
        size += info.file_size
        if info.file_size > MAX_PART or size > MAX_UNPACKED:
            raise FormatError("archive would expand too far")
        if info.file_size > 2000000 and info.file_size > 500 * max(
            info.compress_size, 1
        ):
            raise FormatError("excessive compression ratio")
    if not leaves or leaves & dirs:
        raise FormatError("archive path collision or no files")
    return [i for i in entries if not i.is_dir()]


def _xml(data):
    if b"<!" in data and re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", data, re.I):
        raise FormatError("XML document types and entities are disabled")
    if b"\0" in data:
        raise FormatError("expected UTF-8 XML")
    ElementTree.fromstring(data)


def _archive(data, suffix):
    office = {
        ".docx": "word/document.xml",
        ".xlsx": "xl/workbook.xml",
        ".pptx": "ppt/presentation.xml",
    }
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = members(z)
        names = {p.filename for p in parts}
        if suffix in office:
            if not {"[Content_Types].xml", "_rels/.rels", office[suffix]} <= names:
                raise FormatError("missing Office package parts")
            for p in parts:
                body = z.read(p)
                if p.filename.endswith((".xml", ".rels")):
                    _xml(body)
        else:
            for p in parts:
                body = z.read(p)
                sub = PurePosixPath(p.filename).suffix.lower()
                if sub in (
                    ".json",
                    ".csv",
                    ".tsv",
                    ".py",
                    ".txt",
                    ".md",
                    ".pdf",
                    ".ifc",
                    ".xml",
                    ".png",
                    ".svg",
                ):
                    if not body:
                        raise FormatError("empty package member " + p.filename[:100])
                    _inspect(body, sub)
    return suffix.lstrip("."), sorted(names)


def _inspect(data, suffix):
    if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_PART:
        raise FormatError("invalid file length")
    if suffix in (".zip", ".docx", ".xlsx", ".pptx"):
        return _archive(data, suffix)
    if suffix == ".json":
        return "json", parse_json(_text(data), exact=True)
    if suffix in (".csv", ".tsv"):
        return "table", _sheet(data, suffix)
    if suffix in (".jsonl", ".ndjson"):
        return "rows", [
            parse_json(line, exact=True)
            for line in _text(data).splitlines()
            if line.strip()
        ]
    if suffix == ".pdf":
        if not (data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]):
            raise FormatError("PDF header or trailer missing")
        return "pdf", None
    if suffix == ".png":
        if not (
            data.startswith(b"\x89PNG\r\n\x1a\n")
            and b"IHDR" in data[:20]
            and b"IEND" in data[-16:]
        ):
            raise FormatError("PNG structural markers missing")
        return "png", None
    if suffix in (".jpg", ".jpeg"):
        if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise FormatError("JPEG structural markers missing")
        return "jpeg", None
    if suffix in (".xml", ".svg"):
        _xml(data)
        return "xml", _text(data)
    if suffix == ".py":
        code = _text(data)
        compile(code, "delivery.py", "exec", dont_inherit=True)
        return "python", code
    if suffix == ".ifc":
        if not (
            data.lstrip().startswith(b"ISO-10303-21;")
            and b"DATA;" in data
            and b"IFCPROJECT(" in data.upper()
            and b"END-ISO-10303-21;" in data[-512:]
        ):
            raise FormatError("incomplete IFC exchange structure")
        return "ifc", None
    if suffix in (
        ".md",
        ".txt",
        ".htm",
        ".html",
        ".js",
        ".yml",
        ".yaml",
        ".rst",
        ".tex",
        ".log",
        ".sql",
    ):
        return "text", _text(data)
    return "binary", None


def inspect_file(raw, name):
    try:
        return _inspect(raw, PurePosixPath(name).suffix.casefold())
    except FormatError:
        raise
    except Exception as exc:
        raise FormatError(
            f"invalid {PurePosixPath(name).name[:70]} ({type(exc).__name__})"
        ) from exc


def _token(s):
    if re.search(r"~(?![01])", s):
        raise FormatError("malformed JSON pointer")
    return s.replace("~1", "/").replace("~0", "~")


def lookup(document, path, kind):
    if path == "":
        return document
    if not path.startswith("/"):
        raise FormatError("a selector starts with #/")
    items = [_token(x) for x in path[1:].split("/")]
    if kind == "table" and len(items) == 1 and document and items[0] in document[0]:
        return [r[items[0]] for r in document]
    obj = document
    for part in items:
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        elif (
            isinstance(obj, list)
            and re.fullmatch("0|[1-9][0-9]{0,7}", part)
            and int(part) < len(obj)
        ):
            obj = obj[int(part)]
        else:
            raise FormatError(f"field not found {part[:100]!r}")
    return obj


class Files:
    """Bytes bound to aliases and exact evaluator destinations."""

    def __init__(self, paths, payloads):
        if (
            not 1 <= len(paths) <= 40
            or set(paths) != set(payloads)
            or len(set(paths.values())) != len(paths)
        ):
            raise FormatError("supply every destination exactly once")
        self.paths = MappingProxyType(dict(paths))
        self.payloads = MappingProxyType(dict(payloads))
        if sum(len(v) for v in self.payloads.values()) > MAX_TOTAL:
            raise FormatError("candidate exceeds byte limit")
        self.kind = {}
        self._memo = {}
        self._cached_bytes = 0
        self.hashes = {}
        proof = []
        for name, path in sorted(self.paths.items()):
            if not isinstance(name, str) or not ALIAS.fullmatch(name):
                raise FormatError("use a short alphanumeric file alias")
            _clean(path, absolute=True)
            if not path.startswith("/"):
                raise FormatError("use absolute paths")
            raw = self.payloads[name]
            try:
                kind, document = inspect_file(raw, path)
            except FormatError as exc:
                raise FormatError(f"{name}: {exc}") from exc
            self.kind[name] = kind
            self._memo[name] = (kind, document)
            self.hashes[name] = digest(raw)
            proof.append((name, path, self.hashes[name]))
        self.digest = digest(json.dumps(proof, separators=(",", ":")).encode())

    def fetch(self, address):
        if not isinstance(address, str) or len(address) > 600:
            raise FormatError("expected short field address")
        key, _, pointer = address.partition("#")
        if key not in self._memo:
            name, bang, member = key.partition("!")
            if not bang or name not in self.paths or self.kind[name] != "zip":
                raise FormatError("unknown file or archive alias " + key[:65])
            if member not in self._memo[name][1]:
                raise FormatError("missing exact archive member " + member[:65])
            with zipfile.ZipFile(io.BytesIO(self.payloads[name])) as z:
                part = z.read(member)
                self._cached_bytes += len(part)
                if self._cached_bytes > MAX_UNPACKED:
                    raise FormatError("too many expanded bytes")
                self._memo[key] = inspect_file(part, member)
        kind, document = self._memo[key]
        return lookup(document, pointer, kind)
