from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Chapter:
    index: int  # 1-based reading order
    title: str  # may be empty
    text: str  # paragraphs separated by blank lines

    @property
    def paragraphs(self) -> list[str]:
        return [p.strip() for p in self.text.split("\n\n") if p.strip()]


@dataclass
class Book:
    title: str
    author: str
    cover: bytes | None = None
    chapters: list[Chapter] = field(default_factory=list)
