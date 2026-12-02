"""From raw model deltas to the text a manager may see while it is being written.

Two steps, both incremental:

1. ``AnswerExtractor``: ``generate_answer`` asks the model for JSON
   ``{"respuesta": "...", "propuesta_memoria": ...}``. Only the decoded value of
   ``respuesta`` is answer text; the JSON around it (and the memory proposal) is
   never shown. A plain-text answer (small talk, a model that ignored the JSON
   format) is passed through as is.
2. ``LiveGuard``: the output guardrail (``check_output``) is applied to the text
   BEFORE each token leaves the server, not only at the end. The trailing word
   and any trailing run of digits are held back until they are complete, so an
   email or a phone number is redacted before it is shown. If the guard would
   block the answer (leaked instructions, a recipe with quantities, supplier or
   payroll data), the stream stops there: the final, guarded answer of the agent
   replaces the message in ``generation_completed``.
"""

from __future__ import annotations

import json
import re

from services.agent.guardrails.output_guard import check_output

ANSWER_KEY = re.compile(r'"respuesta"\s*:\s*"')
ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
TRAILING_DIGITS = re.compile(r"[\d\s().+-]*$")


class AnswerExtractor:
    """Feed raw deltas; get the answer text decoded so far."""

    def __init__(self) -> None:
        self.raw = ""
        self.mode: str | None = None  # "json" | "plain"
        self.text = ""
        self._start: int | None = None  # index in raw where the respuesta string starts
        self._pos = 0
        self._done = False

    def feed(self, delta: str) -> str:
        self.raw += delta
        if self.mode is None:
            head = self.raw.lstrip()
            if not head:
                return self.text
            self.mode = "json" if head[0] in "{`" else "plain"
        if self.mode == "plain":
            self.text = self.raw.lstrip()
            return self.text
        self._decode()
        return self.text

    def _decode(self) -> None:
        if self._done:
            return
        if self._start is None:
            match = ANSWER_KEY.search(self.raw)
            if match is None:
                return
            self._start = self._pos = match.end()
        raw, pos, out = self.raw, self._pos, []
        while pos < len(raw):
            char = raw[pos]
            if char == '"':
                self._done = True
                break
            if char != "\\":
                out.append(char)
                pos += 1
                continue
            if pos + 1 >= len(raw):
                break  # escape split between deltas: wait for the next one
            code = raw[pos + 1]
            if code == "u":
                if pos + 6 > len(raw):
                    break
                try:
                    out.append(json.loads(f'"{raw[pos:pos + 6]}"'))
                except ValueError:
                    pass
                pos += 6
                continue
            out.append(ESCAPES.get(code, code))
            pos += 2
        self._pos = pos
        self.text += "".join(out)


def safe_cut(text: str) -> int:
    """How much of ``text`` is complete enough to be checked and shown."""
    cut = max(text.rfind(" "), text.rfind("\n")) + 1  # hold the word being written
    trailing = TRAILING_DIGITS.search(text[:cut])
    if trailing and re.search(r"\d", trailing.group()):
        cut = trailing.start()  # a number may still grow into a phone number
    return cut


class LiveGuard:
    """Output guardrail applied while streaming; returns only the new visible text."""

    def __init__(self) -> None:
        self.sent = ""
        self.blocked = False

    def feed(self, text: str, *, final: bool = False) -> str:
        if self.blocked:
            return ""
        candidate = text if final else text[: safe_cut(text)]
        if not candidate.strip():
            return ""
        # Default scope: the small-talk redirect is added once, at the end, by guard_output.
        verdict = check_output(candidate)
        if any(finding["action"] == "blocked" for finding in verdict.findings):
            self.blocked = True  # nothing else of this generation is shown live
            return ""
        visible = verdict.answer
        if not visible.startswith(self.sent):
            return ""  # a redaction changed what was already shown: wait for the final text
        delta, self.sent = visible[len(self.sent):], visible
        return delta
