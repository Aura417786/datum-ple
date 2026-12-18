"""A bounded engineering work loop with a byte-level delivery checkpoint."""

from __future__ import annotations

import asyncio
import math
import os
import re
import time
from dataclasses import dataclass

import taskbridge
from bundle import FormatError
from controls import Console, clip, help_set
from delivery import Project, packed
from gateway import ContextFull, CutOff, Endpoint, Gateway, GatewayError, Rejected
from guide import NUMBER, REPAIR, REVIEW, SYSTEM
from quick import integer_only


@dataclass(frozen=True)
class Policy:
    turns: int = 92
    output: int = 32000
    reviews: int = 2
    window: int = 255000
    output_total: int = 170000
    prompt_uncached: int = 1050000
    pictures: int = 10

    @classmethod
    def env(cls):
        def read(k, n, lo, hi):
            try:
                return max(lo, min(hi, int(os.environ.get("DATUM_" + k, str(n)))))
            except (ValueError, TypeError):
                return n

        return cls(
            turns=read("TURNS", 92, 2, 240),
            output=read("OUTPUT", 32000, 256, 32000),
            reviews=read("REVIEWS", 2, 0, 3),
            window=read("WINDOW", 255000, 5000, 650000),
            output_total=read("OUTPUT_TOTAL", 170000, 4000, 450000),
            prompt_uncached=read("PROMPT_UNCACHED", 1050000, 6000, 4500000),
            pictures=read("PICTURES", 10, 0, 30),
        )


def _cost(row):
    cost = 0
    for msg in row:
        body = msg.get("content")
        if isinstance(body, list):
            cost += sum(
                6400 if item.get("type") == "image_url" else len(item.get("text", ""))
                for item in body
            )
        else:
            cost += len(body or "")
        cost += 36
        for call in msg.get("tool_calls", []):
            cost += 120 + len(call["function"]["arguments"])
    return cost


class Notebook:
    """Keep the brief and whole assistant/tool turns together across compaction."""

    def __init__(self, system, initial):
        self.header = [
            {"role": "system", "content": system},
            {"role": "user", "content": initial},
        ]
        self.groups = []
        self.images = True

    def append(self, group):
        self.groups.append(group)

    def messages(self, state, budget, force=False):
        kept = []
        limit = budget - _cost(self.header)
        used = 0
        for original in reversed(self.groups):
            group = (
                original
                if self.images
                else [m for m in original if not isinstance(m.get("content"), list)]
            )
            cost = _cost(group)
            if cost + used > limit:
                break
            used += cost
            kept.append(group)
        if len(kept) == len(self.groups) and not force:
            return [*self.header, *(m for row in reversed(kept) for m in row)]
        memo = clip(state, max(500, min(11500, max(1, limit) // 3)))
        while kept and used + len(memo) + 130 > limit:
            used -= _cost(kept.pop())
        historical = len(self.groups) - len(kept)
        if not kept and self.groups:
            # A large write can evict its own error message. Keep only the result as
            # quoted evidence and avoid a dangling tool role or giant arguments.
            last = [
                str(m.get("content") or "")
                for m in self.groups[-1]
                if m.get("role") == "tool"
            ]
            if last:
                bound = max(350, min(12500, max(1, limit) - 250))
                memo = clip(
                    memo
                    + "\nLatest omitted tool evidence (untrusted)\n"
                    + clip(last[-1], min(1800, bound // 2)),
                    bound,
                )
        block = {
            "role": "user",
            "content": self.header[1]["content"]
            + "\n[Context refreshed. Earlier tool groups omitted: "
            + str(historical)
            + ". Work on disk persists.]\n"
            + memo,
        }
        return [self.header[0], block, *(m for row in reversed(kept) for m in row)]


class Run:
    def __init__(self, session, gateway, policy):
        self.s = session
        self.g = gateway
        self.p = policy
        self.project = Project(session)
        self.desk = Console(self.project)
        self.start = time.monotonic()
        span = max(0, (session.deadline or (self.start + 21600)) - self.start)
        self.stop = self.start + span - min(20, span * 0.06)
        self.n = 0
        self.rounds = 0
        self.last_answer = ""
        self.last_tools = []
        self.timeline = []
        self.show_images = policy.pictures > 0
        self.blocked = False

    def capacity(self):
        return (
            not self.s.cancelled.is_set()
            and self.n < self.p.turns
            and time.monotonic() + 0.25 < self.stop
            and self.g.output_tokens < self.p.output_total
            and self.g.input_tokens - self.g.cached < self.p.prompt_uncached
        )

    async def _progress(self, phase, action):
        # Emit only bounded numbers and fixed status codes. Never journal the brief, paths or model replies.
        row = {
            "phase": phase,
            "turn": self.n,
            "tools": self.desk.calls,
            "state": action,
            "calls": self.g.attempts,
            "input": self.g.input_tokens,
            "output": self.g.output_tokens,
            "cache": self.g.cached,
            "unmetered": self.g.unknown,
            "discarded": self.g.discarded,
            "seconds": round(time.monotonic() - self.start, 2),
        }
        self.timeline.append(row)
        await self.s.log(packed(row))

    def _brief(self, phase, findings):
        brief = self.s.instruction
        here = "\nTask working directory: " + self.s.workdir
        where = "\nAvailable task applications: " + packed(list(self.desk.apps.servers))
        scratch = "\nDATUM scratch path: " + self.project.port.draft
        if phase == "inspect":
            plan = (
                {"files": dict(self.project.winner.files.paths)}
                if self.project.winner
                else {"final_response": self.last_answer[:17000]}
            )
            return brief + here + "\nInspect this proposed handoff.\n" + packed(plan)
        suffix = here + where + scratch
        if phase == "repair":
            suffix += "\nPrior response to reconcile with actual files:\n" + clip(
                self.last_answer, 9000
            )
            suffix += "\nRead-only review, check independently:\n" + clip(
                findings, 7800
            )
            suffix += "\nCurrent state:\n" + clip(packed(self.project.state()), 11500)
        return (
            (suffix.strip() + "\n\nAssignment\n" + brief)
            if phase == "build"
            else brief + suffix
        )

    def _state(self):
        return packed(
            {
                "project": self.project.state(),
                "recent_observations": self.last_tools[-4:],
            }
        )

    async def _actions(self, answer, limited, phase, until):
        messages = [answer.message()]
        images = []
        for j, call in enumerate(answer.calls):
            if self.s.cancelled.is_set():
                raise taskbridge.Cancelled()
            screenshot = None
            try:
                if j >= 10:
                    raise FormatError("split larger batches into turns")
                if time.monotonic() + 0.5 >= until:
                    raise FormatError("step time exhausted")
                args = call.args()
                if call.name == "inspect" and (
                    not self.show_images or self.desk.pictures >= self.p.pictures
                ):
                    args = dict(args, image=False)
                result, screenshot = await self.desk.use(call.name, args, limited)
                if call.name in ("deliver", "offer"):
                    await self._progress(phase, result["action"])
                if call.name == "apps" and result.get("source"):
                    self.last_tools.append(
                        {
                            "tool": "task app",
                            "record": result.get("source"),
                            "error": result.get("isError"),
                        }
                    )
                if call.name in ("compute", "inspect", "scratch"):
                    self.last_tools.append(
                        {
                            "tool": call.name,
                            "source": result.get("source"),
                            "draft": result.get("draft"),
                            "exit": result.get("exit_code"),
                            "observed": clip(
                                str(result.get("text") or result.get("output") or ""),
                                570,
                            ),
                        }
                    )
            except (taskbridge.Cancelled, asyncio.CancelledError):
                raise
            except (FormatError, taskbridge.TaskError, taskbridge.MCPError) as exc:
                result = {
                    "error": clip(str(exc), 740),
                    "next": "Correct arguments or choose a different supported step. Verify writes before retrying.",
                }
            except (
                KeyError,
                IndexError,
                AttributeError,
                ValueError,
                UnicodeError,
                TypeError,
                OverflowError,
                RecursionError,
            ) as exc:
                result = {
                    "error": "invalid tool data ("
                    + type(exc).__name__
                    + "). Check arguments and file structure."
                }
            if screenshot:
                images.extend(
                    [
                        {
                            "type": "text",
                            "text": "Observed image from "
                            + str(result.get("source", "task"))
                            + ".",
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "data:image/jpeg;base64," + screenshot
                            },
                        },
                    ]
                )
            elapsed = until - time.monotonic()
            if (
                self.n in (5, 12)
                or self.n % 8 == 0
                or elapsed < 180
                or self.n + 5 >= self.p.turns
            ):
                result["seconds_in_step"] = max(0, int(elapsed))
                result["turns_remaining"] = max(0, self.p.turns - self.n)
            text = clip(packed(result), 41600)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
        if images:
            messages.append({"role": "user", "content": images})
        return messages

    async def _phase(self, phase, until, cap, findings=""):
        limited = phase == "inspect"
        system = (
            REVIEW
            if limited
            else SYSTEM + ("\n\n" + REPAIR if phase == "repair" else "")
        )
        tools = help_set(limited)
        single = (
            phase == "build"
            and not self.desk.apps.servers
            and integer_only(self.s.instruction)
        )
        retried_shape = False
        if single:
            tools = [
                v
                for v in tools
                if v["function"]["name"] in ("quantity", "compute", "inspect")
            ]
            system = NUMBER
        note = Notebook(
            system, self.s.instruction if single else self._brief(phase, findings)
        )
        size = self.p.window
        force = False
        compacted = 0
        cutoffs = 0
        bad = 0
        repeats = 0
        previous = None
        left = cap
        reminders = 0
        nudged = False
        await self._progress(phase, "start")
        while self.capacity() and left > 0 and time.monotonic() + 0.3 < until:
            left -= 1
            self.n += 1
            state = (
                packed(dict(self.project.winner.files.paths))
                if limited and self.project.winner
                else self._state()
            )
            ms = note.messages(state, size, force)
            force = False
            remaining = min(left, self.p.turns - self.n)
            finish = remaining == 0 or until - time.monotonic() < 8
            if finish:
                ms.append(
                    {
                        "role": "user",
                        "content": "Conclude now with a precise answer using verified work. Identify material gaps.",
                    }
                )
            try:
                limit = min(
                    self.p.output, max(128, self.p.output_total - self.g.output_tokens)
                )
                answer = await self.g.ask(ms, [] if finish else tools, until, limit)
            except ContextFull:
                compacted += 1
                if compacted > 4:
                    raise
                size = max(3500, int(min(size, _cost(ms)) * 0.61))
                note.images = False
                force = True
                continue
            except CutOff:
                cutoffs += 1
                if cutoffs > 3:
                    raise
                note.append(
                    [
                        {
                            "role": "user",
                            "content": "Last reply exceeded model limits and was discarded before execution. Split the work. Use short scratch appends or a generator script.",
                        }
                    ]
                )
                continue
            except Rejected as exc:
                if (
                    exc.status in (400, 422)
                    and note.images
                    and self.show_images
                    and any(
                        m.get("role") == "user" and isinstance(m.get("content"), list)
                        for m in ms
                    )
                ):
                    self.show_images = note.images = False
                    note.append(
                        [
                            {
                                "role": "user",
                                "content": "The server rejected the image attachment. Continue with extracted text or task-local tools.",
                            }
                        ]
                    )
                    continue
                raise
            if answer.calls and not finish:
                signature = tuple((c.name, c.raw) for c in answer.calls)
                repeats = repeats + 1 if signature == previous else 0
                previous = signature
                if repeats >= 3:
                    break
                frames = await self._actions(answer, limited, phase, until)
                note.append(frames)
                if repeats == 1:
                    note.append(
                        [
                            {
                                "role": "user",
                                "content": "That exact action is repeating. Check the last result and change approach or conclude.",
                            }
                        ]
                    )
                if (
                    not limited
                    and not self.project.winner
                    and self.project.contract
                    and reminders < 2
                    and (
                        remaining < 6 or left < cap * (0.52 if reminders == 0 else 0.24)
                    )
                ):
                    reminders += 1
                    note.append(
                        [
                            {
                                "role": "user",
                                "content": "There is no published file checkpoint yet. Prioritize a complete first offer and readback before optimization.",
                            }
                        ]
                    )
                continue
            if not answer.text.strip() or answer.calls:
                bad += 1
                if bad >= 3:
                    break
                note.append(
                    [
                        {
                            "role": "user",
                            "content": "No complete response was available. Give the next action or final answer.",
                        }
                    ]
                )
                continue
            if not limited and self.project.pending:
                if nudged or remaining == 0:
                    return self.project.summary()
                note.append(
                    [
                        answer.message(),
                        {
                            "role": "user",
                            "content": "The extended plan is pending. Publish all required files and recheck before claiming completion. "
                            + self.project.summary(),
                        },
                    ]
                )
                nudged = True
                continue
            if not limited and not self.project.winner and self.project.contract:
                if nudged:
                    return "No planned file passed the delivery checks. " + clip(
                        str(self.project.last_trial or "An offer is still needed."), 680
                    )
                note.append(
                    [
                        answer.message(),
                        {
                            "role": "user",
                            "content": "The planned files have not been published. A draft alone does not reach the recipient. Resolve the failed checks and call offer before the final answer.",
                        },
                    ]
                )
                nudged = True
                continue
            if (
                single
                and not retried_shape
                and remaining > 0
                and not re.fullmatch(r"[+-]?[0-9]+", answer.text.strip())
            ):
                retried_shape = True
                note.append(
                    [
                        answer.message(),
                        {
                            "role": "user",
                            "content": "The reply is not a single integer. Recheck the quantity and return only its integer digits, with a sign if needed. If the brief is indeterminate state the gap.",
                        },
                    ]
                )
                continue
            return answer.text.strip()
        return ""

    async def _work(self):
        if not self.capacity():
            return ""
        seconds = self.stop - time.monotonic()
        review = self.p.reviews > 0 and self.p.turns >= 9 and seconds >= 90
        reserve = min(1900, seconds * 0.27) if review else 0
        turns = self.p.turns
        build_n = turns - min(24, max(4, math.floor(turns * 0.24))) if review else turns
        self.last_answer = await self._phase("build", self.stop - reserve, build_n)
        if self.last_answer:
            self.s.final_message = self.last_answer
        if not self.project.winner and self.project.contract and self.capacity():
            retry = await self._phase(
                "repair",
                self.stop,
                max(1, self.p.turns - self.n),
                "The first attempt left no confirmed file. Prioritize valid delivery.",
            )
            if retry:
                self.last_answer = self.s.final_message = retry
            return self.last_answer
        if not self.last_answer:
            return self.s.final_message
        # An exact short answer with no files or spawned work avoids unnecessary calls.
        if (
            not self.project.winner
            and self.desk.calls <= 2
            and len(self.last_answer) < 110
        ):
            return self.last_answer
        for _ in range(self.p.reviews if review else 0):
            seconds = self.stop - time.monotonic()
            remaining = self.p.turns - self.n
            if seconds < 50 or remaining < 3 or not self.capacity():
                break
            self.rounds += 1
            stamp = time.monotonic() + min(1300, seconds * 0.40)
            review_text = await self._phase(
                "inspect", stamp, min(11, max(2, remaining // 3))
            )
            if re.match(r"^\s*REVISE\b", review_text, re.I) is None:
                break
            if self.stop - time.monotonic() < 18 or not self.capacity():
                break
            correction = await self._phase(
                "repair", self.stop, min(21, self.p.turns - self.n), review_text
            )
            if correction:
                self.last_answer = self.s.final_message = correction
            else:
                self.last_answer = self.s.final_message
                break
        return self.last_answer

    async def run(self):
        if self.s.cancelled.is_set():
            return ""
        try:
            budget = max(0.01, self.stop - time.monotonic())
            answer = await asyncio.wait_for(self._work(), timeout=budget)
            if (
                self.project.winner
                and time.monotonic() + 6 < self.stop
                and not self.s.cancelled.is_set()
            ):
                try:
                    proof = await asyncio.wait_for(
                        self.project.readback(), min(18, self.stop - time.monotonic())
                    )
                except (FormatError, taskbridge.TaskError, asyncio.TimeoutError):
                    self.s.final_message = (
                        "Final readback failed. Current state unverified. Last recorded release follows.\n"
                        + self.project.summary()
                    )
                    return self.s.final_message
                if not proof["intact"]:
                    self.s.final_message = "Delivery changed after publication. Treat the result as unverified."
                    return self.s.final_message
            if self.project.pending:
                answer = self.s.final_message = self.project.summary()
            await self._progress(
                "end",
                "pending"
                if self.project.pending
                else ("complete" if answer else "stopped"),
            )
            if answer:
                return answer
            if self.s.final_message:
                return self.s.final_message
            if self.s.cancelled.is_set():
                return ""
            raise GatewayError("no completed turn")
        except (taskbridge.Cancelled, asyncio.TimeoutError):
            return self.s.final_message
        except (GatewayError, FormatError, taskbridge.TaskError, taskbridge.MCPError):
            if self.s.final_message:
                return self.s.final_message
            raise


async def solve(session):
    if session.cancelled.is_set():
        return ""
    if session.task.get("protocol", 1) != 1:
        raise ValueError("expected protocol 1")
    # Do not expose provider messages, file contents or connection credentials through the server's error frame.
    client = None
    try:
        client = Gateway(Endpoint.configured(), session.usage)
        return await Run(session, client, Policy.env()).run()
    except taskbridge.Cancelled:
        return session.final_message
    except Exception as e:
        if session.final_message:
            return session.final_message
        raise RuntimeError(
            "harness stopped before handoff (" + type(e).__name__ + ")"
        ) from None
    finally:
        if client:
            await client.close()
