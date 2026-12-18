"""OpenAI-compatible Chat Completions transport for the one configured endpoint."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from bundle import FormatError, parse_json


class GatewayError(Exception):
    pass


class Rejected(GatewayError):
    def __init__(self, code):
        self.status = code
        super().__init__("gateway rejected request (status " + str(code) + ")")


class ContextFull(Rejected):
    pass


class CutOff(GatewayError):
    pass


class Interrupted(GatewayError):
    pass


class Timeout(GatewayError):
    pass


@dataclass(frozen=True)
class Endpoint:
    name: str
    base: str
    key: str = field(repr=False)

    def __post_init__(self):
        site = urlsplit(self.base)
        if (
            not self.name
            or not site.hostname
            or site.username
            or site.password
            or site.scheme not in ("http", "https")
            or site.query
            or site.fragment
        ):
            raise ValueError("need a model name and the supplied gateway URL")

    @classmethod
    def configured(cls):
        return cls(
            os.environ["MODEL_NAME"],
            os.environ.get("MODEL_BASE_URL") or os.environ["OPENAI_BASE_URL"],
            os.environ.get("MODEL_API_KEY") or os.environ["OPENAI_API_KEY"],
        )


@dataclass(frozen=True)
class Function:
    id: str
    name: str
    raw: str

    def args(self):
        values = parse_json(self.raw or "{}")
        if not isinstance(values, dict):
            raise FormatError("tool arguments must be a JSON object")
        return values

    def message(self):
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.raw or "{}"},
        }


@dataclass(frozen=True)
class Answer:
    text: str
    calls: tuple[Function, ...]
    end: str

    def message(self):
        d = {"role": "assistant", "content": self.text or None}
        if self.calls:
            d["tool_calls"] = [c.message() for c in self.calls]
        return d


def _safe(n):
    return n if type(n) is int and 0 <= n < 2**53 else 0


def _mapping(v):
    return v if isinstance(v, dict) else {}


def _usage(info):
    details = _mapping(
        info.get("prompt_tokens_details") or info.get("input_tokens_details")
    )
    reused = _safe(details.get("cached_tokens", info.get("cache_read_input_tokens")))
    total = _safe(info.get("prompt_tokens", info.get("input_tokens")))
    return (
        total,
        _safe(info.get("completion_tokens", info.get("output_tokens"))),
        min(total, reused),
    )


def marked(messages, claude):
    if not claude:
        return messages
    # Breakpoints make repeated prefixes eligible for Claude prompt caching.
    out = list(messages)
    for i in {0, len(out) - 1}:
        body = out[i].get("content")
        if isinstance(body, str) and body:
            out[i] = {
                **out[i],
                "content": [
                    {
                        "type": "text",
                        "text": body,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            }
    return out


class Assembly:
    """Build one turn. A truncated stream cannot leak a partial tool call."""

    def __init__(self):
        self.fragments = []
        self.functions = {}
        self.finish = ""
        self.usage = None

    def accept(self, row):
        if not isinstance(row, dict) or row.get("error") or row.get("type") == "error":
            raise Interrupted("model stream error")
        if isinstance(row.get("usage"), dict):
            self.usage = _usage(row["usage"])
        for choice in row.get("choices") or []:
            if choice.get("index", 0) != 0:
                continue
            delta = choice.get("delta") or choice.get("message") or {}
            text = delta.get("content")
            if isinstance(text, str):
                self.fragments.append(text)
            if isinstance(text, list):
                for item in text:
                    if isinstance(item, dict) and item.get("type") == "text":
                        self.fragments.append(str(item.get("text") or ""))
            for order, t in enumerate(delta.get("tool_calls") or []):
                pos = t.get("index", order)
                if type(pos) != int or not 0 <= pos < 64:
                    raise Interrupted("bad tool index")
                func = self.functions.setdefault(pos, ["", "", ""])
                part = _mapping(t.get("function"))
                if t.get("id"):
                    if func[0] and func[0] != t["id"]:
                        raise Interrupted("inconsistent tool id")
                    func[0] = t["id"]
                func[1] += part.get("name") or ""
                func[2] += part.get("arguments") or ""
            if choice.get("finish_reason"):
                self.finish = choice["finish_reason"]

    def build(self):
        if self.finish in ("length", "max_tokens"):
            raise CutOff("response cut off")
        if self.finish in ("content_filter", "refusal", "safety"):
            raise Rejected("filtered")
        if self.finish not in ("stop", "tool_calls", "end_turn", "tool_use"):
            raise Interrupted("model response missing normal termination")
        calls = []
        ids = set()
        for i in sorted(self.functions):
            uid, name, raw = self.functions[i]
            if (
                not isinstance(uid, str)
                or not 0 < len(uid) <= 300
                or uid in ids
                or re.fullmatch(r"[a-zA-Z_0-9.-]{1,95}", name) is None
                or len(raw) > 500000
            ):
                raise Interrupted("malformed tool envelope")
            ids.add(uid)
            calls.append(Function(uid, name, raw))
        if not calls and self.finish in ("tool_calls", "tool_use"):
            raise Interrupted("empty tool turn")
        text = "".join(self.fragments)
        return Answer(text, tuple(calls), self.finish)


def _decide(code, body):
    if code in (408, 409, 425, 429) or code >= 500:
        raise Interrupted("temporary model error " + str(code))
    if code in (400, 413, 422) and (
        code == 413
        or re.search(
            r"(context.{0,8}(?:window|length|full)|prompt.{0,15}too long|exceed.{0,40}(?:tokens|context)|too many (?:input )?tokens)",
            body,
            re.I,
        )
    ):
        raise ContextFull(code)
    raise Rejected(code)


async def _rows(response):
    """Some compatible proxies respond with a nonstreamed JSON object."""
    if "json" in response.headers.get("content-type", "").lower():
        body = await response.aread()
        if len(body) > 8_000_000:
            raise Interrupted("oversized model reply")
        yield json.loads(body)
        return
    lines = []
    n = 0
    async for line in response.aiter_lines():
        n += len(line) + 1
        if n > 8_000_000:
            raise Interrupted("oversized model stream")
        if line.startswith("data:"):
            lines.append(line[5:].lstrip())
        elif line.startswith("{") and not lines:
            yield json.loads(line)
        elif not line.strip() and lines:
            content = "\n".join(lines).strip()
            lines = []
            if content == "[DONE]":
                return
            if content:
                yield json.loads(content)
    if lines:
        content = "\n".join(lines).strip()
        if content and content != "[DONE]":
            yield json.loads(content)


class Gateway:
    def __init__(self, endpoint, onuse, *, transport=None, waits=(2, 6, 18, 45, 90)):
        self.endpoint = endpoint
        self.onuse = onuse
        self.waits = waits
        self.attempts = 0
        self.discarded = 0
        self.input_tokens = self.output_tokens = self.cached = 0
        self.unknown = 0
        self.client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(1670, connect=30),
            follow_redirects=False,
            limits=httpx.Limits(
                max_connections=2, max_keepalive_connections=1, keepalive_expiry=45
            ),
            headers={
                "Authorization": "Bearer " + endpoint.key,
                "Accept": "text/event-stream, application/json",
            },
        )

    async def close(self):
        await self.client.aclose()

    def payload(self, messages, tools, limit):
        d = {
            "model": self.endpoint.name,
            "messages": marked(messages, "claude" in self.endpoint.name.lower()),
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": int(limit),
        }
        if tools:
            d["tools"] = tools
        return d

    async def _once(self, body):
        stream = Assembly()
        self.attempts += 1
        try:
            async with self.client.stream(
                "POST", self.endpoint.base.rstrip("/") + "/chat/completions", json=body
            ) as response:
                if not 200 <= response.status_code < 300:
                    part = bytearray()
                    async for chunk in response.aiter_bytes():
                        part += chunk[:8000]
                        if len(part) >= 8000:
                            break
                    _decide(response.status_code, part.decode(errors="replace"))
                async for row in _rows(response):
                    stream.accept(row)
            return stream.build()
        except (
            httpx.TransportError,
            httpx.StreamError,
            UnicodeError,
            TypeError,
            KeyError,
            AttributeError,
            ValueError,
            RecursionError,
        ):
            raise Interrupted("model delivery or framing error") from None
        finally:
            if stream.usage is not None:
                a, b, c = stream.usage
                self.input_tokens += a
                self.output_tokens += b
                self.cached += c
                await self.onuse(self.endpoint.name, a, b, c)
            else:
                self.unknown += 1

    async def ask(self, messages, tools, until, limit=32000):
        body = self.payload(messages, tools, limit)
        for index in range(len(self.waits) + 1):
            left = until - time.monotonic()
            if left < 0.2:
                raise Timeout("no turn budget")
            try:
                return await asyncio.wait_for(self._once(body), timeout=left)
            except asyncio.TimeoutError:
                self.discarded += 1
                raise Timeout("turn deadline") from None
            except Interrupted:
                self.discarded += 1
                if index == len(self.waits):
                    raise
                pause = self.waits[index]
                if time.monotonic() + pause + 0.5 >= until:
                    raise Timeout("retry would miss deadline") from None
                await asyncio.sleep(pause)
