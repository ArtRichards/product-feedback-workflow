"""Correlate generated captions with the audio buffer and each attempt to play it."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field


@dataclass
class Reply:
    """One buffer can have several playback attempts. Keep its text in memory only."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    buffer_id: int | None = None
    ended: bool = False
    last_delta: float = 0.0
    start_ms: int | None = None
    chunks: list[tuple[str, int | None]] = field(default_factory=list)

    def append(self, text: str, start_ms: int | None, end_ms: int | None) -> None:
        if not self.chunks:
            self.start_ms = start_ms
        offset = None
        if self.start_ms is not None and start_ms is not None and end_ms is not None:
            if self.start_ms <= start_ms < end_ms:
                offset = end_ms - self.start_ms
        self.chunks.append((text, offset))
        self.last_delta = time.monotonic()

    @property
    def text(self) -> str:
        return "".join(text for text, _ in self.chunks).strip()

    def heard(self, played_ms: int, complete: bool) -> str:
        """Never prorate words by elapsed time. Only credit whole timed fragments."""
        if complete:
            return self.text
        heard = []
        for text, end in self.chunks:
            if end is None or end > played_ms:
                break
            heard.append(text)
        return "".join(heard).strip()


@dataclass
class Playback:
    reply: Reply
    replay: bool
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.monotonic)
    played_ms: int = 0
    from_start: bool = True

    def progress(self, played_ms: int, from_start: bool = True) -> None:
        self.played_ms = max(self.played_ms, played_ms)
        self.from_start = self.from_start and from_start

    def event(self, *, playing: bool, interrupted: bool = False) -> dict:
        return {
            "id": self.id,
            "reply_id": self.reply.id,
            "replay": self.replay,
            "playing": playing,
            "played_ms": self.played_ms,
            "from_start": self.from_start,
            "interrupted": interrupted,
        }
