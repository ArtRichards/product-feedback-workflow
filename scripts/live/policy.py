"""Mode changes are persistent. An invitation to contribute is not.

Only clear cues should open playback immediately. The observer can confirm
other wording later, and the operator can explicitly replay a muted answer.
"""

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

_FILLER = (
    r"(?:(?:ok(?:ay)?|alright|all right|right|so|and|but|now|then|well|um+|uh+|hmm+|hey|"
    r"please|actually|yeah|yes|cool|great|good|fine|anyway|interviewer|assistant|gpt|gemini) )*"
)
_LEAD = _FILLER + (
    r"(?:(?:let's|lets|let us|can you|could you|would you|will you|can we|could we|shall we|"
    r"i'd like you to|i would like you to|i want you to|"
    r"we should|we can|you can|you should|you may|feel free to|just|please|go ahead and|now) )*"
)
_TAIL = (
    r"(?: mode| session)?"
    r"(?: (?:for|on|with|about|now|please|again|here|instead|then|from|if|until|while|when|whenever)\b.{0,50})?"
)
_MOVE = (
    r"(?:(?:switch|change|return|go|move|get|jump|flip|shift|come)"
    r"(?: (?:us|me|it|this|over|back|now|straight|right))* (?:in)?to|"
    r"back (?:in)?to|enter|(?:be|stay) in|put (?:us|it|this) (?:back )?in(?:to)?)"
)
_DO = r"(?:start|begin|do|have|run|try|use|resume|continue with)"
_DET = r"(?:(?:a|an|the|some|our|your) )?(?:(?:quick|short|brief|proper|full) )?"
# Full names can follow any verb. Short names need an explicit "switch to".
_TARGETS = (
    ("mode", "feedback", r"feedback capture|(?:capturing|taking|collecting|gathering) feedback"),
    ("mode", "feedback", r"feedback"),
    ("mode", "discovery", r"product discovery"),
    ("mode", "discovery", r"discovery"),
    ("mode", "design", r"design review|design critique|reviewing the design"),
    ("mode", "design", r"design"),
    ("frequency", "listen", r"listen only|listening only|only listening"),
    ("frequency", "listen", r"listening|silent|silence"),
    ("frequency", "quiet", r"quiet"),
    ("frequency", "conversational", r"conversational|conversation|chatty|talkative"),
    ("frequency", "proactive", r"proactive"),
)
_FULL = {"feedback": 0, "discovery": 2, "design": 4, "listen": 6}
_BEHAVIOUR = (
    (
        "listen",
        r"(?:just listen|only listen|listen only|listen (?:quietly|silently)|listen for (?:a|now|the)\b.{0,30}|"
        r"(?:stay|be|keep|remain|go) (?:silent|quiet|muted)|keep (?:it )?quiet|"
        r"stop (?:talking|speaking|interrupting|responding|replying|answering)|"
        r"(?:don't|do not) (?:talk|speak|interrupt|respond|reply|answer|say anything)|"
        r"no (?:more )?(?:talking|interruptions|comments)|hush|shush|shut up|mute yourself|"
        r"hold your (?:thoughts|questions|comments))",
    ),
    (
        "resume",
        r"(?:(?:talk|speak|respond|reply|chime in|jump in|interrupt|comment)(?: (?:again|now|freely|up))+|"
        r"(?:you can|you may|feel free to|it's ok(?:ay)? to) (?:talk|speak|respond|reply|chime in|jump in|interrupt|comment)"
        r"(?: (?:again|now|freely|up))*|"
        r"stop (?:just )?listening(?: only)?|start (?:talking|speaking|responding)(?: again)?|"
        r"unmute(?: yourself)?|you're unmuted|talk to me(?: again)?)",
    ),
    (
        "conversational",
        r"(?:(?:be|get) (?:(?:a bit|a little|much|far) )?more (?:conversational|chatty|talkative|engaged|involved)|"
        r"be (?:conversational|chatty|talkative)|(?:talk|speak)(?: to me| up)? more|ask (?:me )?more questions)",
    ),
    (
        "proactive",
        r"(?:be (?:(?:a bit|a little|much|far) )?(?:more )?proactive|"
        r"(?:challenge me|push back|jump in|chime in) more)",
    ),
    (
        "quiet",
        r"(?:(?:be|you're being|you are being) (?:(?:a bit|a little|much|far) )?"
        r"(?:less (?:chatty|talkative|proactive|conversational)|quieter|too (?:chatty|talkative|noisy|proactive))|"
        r"(?:talk|speak) less|fewer (?:questions|interruptions)|tone it down|dial it (?:back|down))",
    ),
)
_STRONG_LEAD = (
    r"\b(?:let's|lets|can you|could you|would you|please|i want you to|i'd like you to|"
    r"we should|shall we|can we) "
)
_CANCEL = re.compile(
    _FILLER
    + r"(?:cancel|stop|never ?mind|forget (?:that|it)|skip (?:that|it)|that's enough|enough)"
    r"(?: (?:that|it|please|thanks))*"
)

# Match the beginning of a request, never just a noun inside a statement.
# In particular, "your feedback" is also the name of a common UI control.
_DIRECT = re.compile(
    _FILLER + r"(?:"
    r"(?:(?:can|could|would|will) you (?:please )?)?(?:check|verify|look at|inspect|search) "
    r".{1,160}?\band (?:please )?(?:tell me|show me|explain|help me understand)|"
    r"(?:what|how|why|where|which|who|when) (?:do|would|did|can|could|should|will|are|were|have|might) you \w+|"
    r"(?:what(?:'s| is| are| was)|i'd like|i want|i need|i would like) your (?:opinion|take|thoughts|advice|view|verdict)|"
    r"(?:(?:can|could|would|will) you (?:please )?)?(?:tell me|give me|remind me|ask me|help me|show me|"
    r"walk me through|review|challenge me|challenge my|critique|explain|look up|search for|"
    r"(?:check|search|verify|consult) (?:the |our |my )?(?:docs?|specs?|documentation|documents?|code|tickets?|sources?|milestones?))|"
    r"(?:do|did|can|could|would) you (?:think|recommend|suggest|mean|agree|remember|see|hear|understand)|"
    r"(?:any|your) (?:thoughts|questions|ideas|suggestions|comments|feedback)(?: on .+| about .+)?$|"
    r"what questions (?:do you|are)|(?:do you have|have you got) (?:any )?questions|"
    r"go ahead and ask|ask away|weigh in|chime in|thoughts$|what about you$"
    r")\b"
)
_QUESTION = re.compile(
    _FILLER
    + r"(?:(?:would|should|could|can|is|are|am|does|do) (?:it|this|that|these|those|i|we|the)|"
    r"(?:what|how|when|which|why|where|who) (?:is|are|does|should|would|can|could))\b"
)
# Recognition of an invitation and discarding an input are separate decisions.
_PURE_CUE = re.compile(
    _FILLER + r"(?:what do you think|what(?:'s| is) your take|your thoughts|any thoughts|"
    r"any questions|go ahead and ask|ask away|your opinion|thoughts)"
)


def normalise(text: str) -> str:
    return re.sub(r"[^\w']+", " ", text.lower().replace("’", "'")).strip()


def sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?…])\s+", text.strip()) if part.strip()]


def _choice(words: str, anywhere: bool = False) -> dict[str, str] | None:
    def found(core: str) -> bool:
        if re.fullmatch(_LEAD + core + _TAIL, words):
            return True
        # Unpunctuated dictation. Accept a command that ends the utterance after a clear lead.
        return anywhere and bool(re.search(_STRONG_LEAD + _LEAD + core + _TAIL + "$", words))

    for number, (field, key, names) in enumerate(_TARGETS):
        named = f"{_DET}(?:{names})"
        if found(f"{_MOVE} {named}"):
            return {field: key}
        if number == _FULL.get(key):
            if found(f"{_DO} {named}") or re.fullmatch(
                _FILLER + f"(?:{names})(?: mode| please| now)+", words
            ):
                return {field: key}
    for key, core in _BEHAVIOUR:
        if found(core):
            return {"frequency": key}
    return None


def split_command(text: str) -> tuple[dict[str, str] | None, str]:
    """Find a spoken setting change. Return it with the remaining feedback."""
    parts = sentences(text)
    for number, part in enumerate(parts):
        if part.startswith(('"', "“", "'")):
            continue
        choice = _choice(normalise(part))
        if choice:
            return choice, " ".join(parts[:number] + parts[number + 1 :])
    if parts and not parts[-1].startswith(('"', "“", "'")):
        choice = _choice(normalise(parts[-1]), anywhere=True)
        if choice:
            words = parts[-1]
            lead = re.search(_STRONG_LEAD, words.lower().replace("’", "'"))
            head = words[: lead.start()].strip(" ,;-") if lead else ""
            return choice, " ".join(parts[:-1] + ([head] if head else []))
    return None, text.strip()


def command(text: str) -> dict[str, str] | None:
    return split_command(text)[0]


def cancelled(text: str) -> bool:
    return bool(_CANCEL.fullmatch(normalise(text)))


def addressed(text: str) -> bool:
    """A direct request can follow feedback in the same spoken sentence."""
    for sentence in sentences(text)[-2:]:
        if sentence.startswith(('"', "“", "'")):
            continue
        for clause in re.split(r"[,;—]\s*", sentence):
            if not clause.startswith(('"', "“", "'")) and _DIRECT.match(normalise(clause)):
                return True
    return False


def invited(text: str, strict: bool = False) -> bool:
    """Let ambiguous speech settle before deciding that a reply was requested."""
    if addressed(text):
        return True
    parts = sentences(text)
    if strict or not parts:
        return False
    last = parts[-1]
    return (
        last.endswith("?")
        and not last.startswith(('"', "“", "'"))
        and bool(_QUESTION.match(normalise(last)))
    )


def aside_to_interviewer(text: str) -> bool:
    """Only omit a standalone conversational cue from verbatim voice notes."""
    return not text.startswith(('"', "“", "'")) and bool(_PURE_CUE.fullmatch(normalise(text)))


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


_SESSION = r"\b(?:pending|open|unanswered|outstanding|any|more|other) questions\b|\bv\d{3,}\b|questions do you"
_CONSULT = (
    r"\b(?:look(?:ed)? up|search(?:ed)?|check(?:ed)?|verify|find|consult|according to|says?|"
    r"requires?|specif(?:y|ies|ied)|covered|mentions?|mentioned|documented|written|defined|described|"
    r"planned|promised|logged|reported|raised|do we have|is there|are there|have we)\b"
)


def research_scope(text: str) -> str | None:
    """Identify a request to consult a source, independently of live model delegation."""
    words = normalise(text)
    if not (
        invited(text) or re.match(r"^(?:please )?(?:search|verify|look up|check|find)\b", words)
    ):
        return None
    if re.search(_SESSION, words):
        return "session"
    if not re.search(_CONSULT, words):
        return None
    if re.search(r"\b(?:source code|in code|in the code|implementation|codebase)\b", words):
        return "code"
    if re.search(
        r"\b(?:tickets?|prior feedback|previous (?:reports?|feedback)|issues? tracker|fb \d+)\b",
        words,
    ):
        return "tickets"
    if re.search(r"\b(?:specs?|specifications?|milestones?|roadmap)\b", words):
        return "milestones"
    if re.search(
        r"\b(?:docs?|documentation|documents?|baseline|charter|look up|search for)\b", words
    ):
        return "all"
    return None
