"""Mode changes are persistent. An invitation to contribute is not."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

MODES = {
    "feedback": "Feedback capture",
    "discovery": "Product discovery",
    "design": "Design review",
}
FREQUENCIES = {
    "listen": "Listen only",
    "quiet": "Quiet",
    "conversational": "Conversational",
    "proactive": "Proactive",
}

_SWITCH = re.compile(
    r"^(?:(?:ok(?:ay)?|please|hey|now|let's|can you|could you|and|go) )*"
    r"(?:(?:switch|change|return|back|set|go|move) (?:us )?(?:back )?(?:in)?to |back to |enter |start )"
    r"(?:the )?(.+?)(?: mode)?(?: please)?$"
)
_DIRECT = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|so|please|now|interviewer|assistant|gpt|gemini|and|actually) )*"
    r"(?:(?:can|could|would|will|do|did|have|are|should) you\b|"
    r"(?:what|why|how|where|when|which|who) (?:do you|would you|are your|did you|can you|questions|else)\b|"
    r"(?:tell me|give me|remind me|ask me|challenge my|check the|look up|explain|any questions|your thoughts)\b)"
)


def normalise(text: str) -> str:
    return re.sub(r"[^\w']+", " ", text.lower().replace("’", "'")).strip()


def command(text: str) -> dict[str, str] | None:
    words = normalise(text)
    if re.fullmatch(
        r"(?:please )?(?:just listen|listen only|stay silent|stop talking|be silent)(?: for (?:a while|now))?(?: please)?",
        words,
    ):
        return {"frequency": "listen"}
    match = _SWITCH.fullmatch(words)
    if not match:
        return None
    target = match.group(1)
    if target in {"taking feedback", "feedback"}:
        return {"mode": "feedback"}
    for field, names in (("mode", MODES), ("frequency", FREQUENCIES)):
        for key, name in names.items():
            if target == name.lower():
                return {field: key}
    return None


def invited(text: str, strict: bool = False) -> bool:
    """A pause, a quoted question or a routine save is never an invitation."""
    sentence = re.split(r"(?<=[.!?])\s+", text.strip())[-1]
    words = normalise(sentence)
    if sentence.startswith(('"', "“", "'")) or not words:
        return False
    if _DIRECT.match(words):
        return True
    return (
        not strict
        and sentence.endswith("?")
        and bool(
            re.match(
                r"^(?:what|which|where|why|how|who|when|is|was|were|are|should|does|do|can|has|could)\b",
                words,
            )
        )
    )


@dataclass
class Policy:
    mode: str = "feedback"
    frequency: str = "quiet"
    invitation: str = ""
    deadline: float = 0

    def __post_init__(self):
        if self.mode not in MODES or self.frequency not in FREQUENCIES:
            raise ValueError("Choose a valid interview mode and speaking frequency.")

    @property
    def open(self):
        return self.frequency in ("conversational", "proactive") or (
            bool(self.invitation) and time.monotonic() < self.deadline
        )

    def grant(self, reason: str) -> None:
        self.invitation = reason
        self.deadline = time.monotonic() + 20

    def revoke(self) -> None:
        self.invitation = ""
        self.deadline = 0

    def settings(self) -> dict:
        return {"mode": self.mode, "frequency": self.frequency}

    def instruction(self) -> str:
        return f"Current mode is {MODES[self.mode]}. Speaking frequency is {FREQUENCIES[self.frequency]}."


def research_scope(text: str) -> str | None:
    """Identify a request to consult a source, independently of live model delegation."""
    words = normalise(text)
    if not (
        invited(text) or re.match(r"^(?:please )?(?:search|verify|look up|check|find)\b", words)
    ):
        return None
    if re.search(
        r"\b(?:pending|open|unanswered|outstanding|any) questions\b|\bv\d{3,}\b|questions do you",
        words,
    ):
        return "session"
    if not re.search(
        r"\b(?:look up|search|check|verify|find|consult|according to|say|require|specify)\b", words
    ):
        return None
    if re.search(r"\b(?:source code|in code|implementation|codebase)\b", words):
        return "code"
    if re.search(
        r"\b(?:tickets?|prior feedback|previous reports?|issues? tracker|fb \d+)\b", words
    ):
        return "tickets"
    if re.search(r"\b(?:specs?|specifications?|milestones?)\b", words):
        return "milestones"
    if re.search(
        r"\b(?:docs?|documentation|documents?|baseline|charter|look up|search for)\b", words
    ):
        return "all"
    return None
