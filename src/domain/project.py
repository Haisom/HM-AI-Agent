"""Read-only project interface shared by tools and local storage."""
from dataclasses import dataclass
from typing import Protocol

MAX_BYTES = 1024 * 1024


class ToolError(ValueError):
    """An invalid request or an inaccessible workspace item."""


class InvalidProposal(ToolError):
    """A malformed or incomplete response from local structured generation."""


@dataclass(frozen=True)
class Entry:
    name: str
    size: int
    modified_ns: int
    directory: bool


@dataclass
class Scan:
    entries: list[Entry]
    omitted: int = 0
    partial: bool = False


class Project(Protocol):
    @property
    def name(self) -> str: ...

    def scan(self, target: str = ".", recursive: bool = True) -> Scan: ...

    def entry(self, target: str) -> Entry: ...

    def read(self, target: str) -> str: ...

    def branch(self) -> str | None: ...
