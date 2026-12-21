"""Mode changes are persistent. An invitation to contribute is not.

Phrase matching here is a fast path, not the authority. It errs towards letting the
interviewer answer in Quiet, where the live model still decides whether a question was
meant for it. The observer confirms missed invitations and commands a moment later, and
the browser keeps a muted reply so the operator can always hear it.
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
    r"i'd like (?:you )?to|i would like (?:you )?to|i want (?:you )?to|i think we should|"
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
    r"\b(?:let's|lets|can you|could you|would you|please|i want (?:you )?to|i'd like (?:you )?to|"
    r"we should|shall we|can we) "
)
_CANCEL = re.compile(
    _FILLER
    + r"(?:cancel|stop|never ?mind|forget (?:that|it)|skip (?:that|it)|that's enough|enough)"
    r"(?: (?:that|it|please|thanks))*"
)

# An explicit request to the interviewer, wherever it appears in the sentence.
_ADDRESS = re.compile(
    r"\b(?:what|how|why|where|which|who|when) (?:do|would|did|can|could|should|will|are|were|have|might) you\b|"
    r"\b(?:can|could|would|will|do|did|have|are|should|were|don't|wouldn't|won't|aren't|haven't|couldn't) you\b|"
    r"\bwhat(?:'s| is| are| was) your\b|"
    r"\byour (?:thoughts?|opinions?|take|views?|questions?|feedback|suggestions?|advice|ideas?|reaction|"
    r"sense|read|input|perspective|recommendations?|impression|verdict|critique)\b|"
    r"\b(?:any|got|more|other|further) (?:thoughts|questions|ideas|suggestions|concerns|feedback|opinions?|comments|objections)\b|"
    r"^thoughts$|\bthoughts on\b|\bwhat about you\b|\blet me know\b|"
    r"\b(?:i'd|i would) (?:like|love|appreciate|welcome|value) (?:your|to (?:hear|know|get))\b|"
    r"\bi (?:want|need) (?:your|to (?:hear|know) (?:what you|your))\b|"
    r"\b(?:curious|wondering|interested)(?: to (?:hear|know))? (?:what|whether|if|how) you\b|"
    r"\bwhat you (?:think|make of|reckon)\b|"
    r"(?:^|, |\band |\bso |\bthen |\bok(?:ay)? |\bplease |\bnow )(?:tell me|give me|remind me|ask me|ask away|"
    r"ask your|help me|show me|talk me through|walk me through|challenge (?:me|my|this|that)|critique|explain|"
    r"go ahead|weigh in|chime in|jump in|look up|search for|"
    r"(?:check|search|verify|consult) (?:the |our |my |that in the )?(?:docs?|spec\w*|documentation|documents?|code|"
    r"codebase|tickets?|sources?|baseline|charter|milestones?|reports?))\b|"
    r"^(?:(?:hey|ok(?:ay)?|so) )*(?:interviewer|assistant|gpt|gemini)\b"
)
_ASIDE = re.compile(r"^(?:(?:hmm+|um+|uh+|oh|so|and|well) )*(?:i wonder|i guess|i suppose|maybe|perhaps|wonder)\b")
_QUESTION = re.compile(
    r"^(?:(?:so|and|but|ok(?:ay)?|hmm+|um+|uh+|oh|well|now|wait) )*(?:"
    r"(?:what|which|where|why|how|who|when)(?:'s)? (?:is|are|was|were|do|does|did|can|could|would|should|will|about)|"
    r"(?:is|are|was|were|am|do|does|did|can|could|would|should|will|shall|has|have|isn't|doesn't|shouldn't|wouldn't) "
    r"(?:it|this|that|these|those|there|i|we|they|the))\b"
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
    """An explicit request for the interviewer to respond, in the last two sentences."""
    for sentence in sentences(text)[-2:]:
        if sentence.startswith(('"', "“", "'")):
            continue
        if _ADDRESS.search(normalise(sentence)):
            return True
    return False


def invited(text: str, strict: bool = False) -> bool:
    """A pause, a quoted question or a routine save is never an invitation.

    Listen only (strict) needs an explicit request. Quiet also lets through any direct
    question, leaving the live model to ignore one the speaker asked themselves.
    """
    if addressed(text):
        return True
    parts = sentences(text)
    if strict or not parts:
        return False
    sentence = parts[-1]
    words = normalise(sentence)
    if sentence.startswith(('"', "“", "'")) or not words or _ASIDE.match(words):
        return False
    return sentence.rstrip().endswith("?") or bool(_QUESTION.match(words))


def aside_to_interviewer(text: str) -> bool:
    """A short request with no feedback of its own, such as "What do you think?"."""
    parts = sentences(text)
    return (
        bool(parts)
        and len(text) < 90
        and all(_ADDRESS.search(normalise(part)) for part in parts)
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
