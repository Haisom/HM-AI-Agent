"""Data exchanged between the project memory service and its local store."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Fragment:
    source: str
    body: str


@dataclass(frozen=True)
class Match:
    label: str
    kind: str
    saved: str
    source: str
    body: str


class Notebook(Protocol):
    def revision(self) -> str: ...

    def save(self, label: str, kind: str, parts: list[Fragment]) -> bool: ...

    def forget(self, label: str) -> None: ...

    def inventory(self) -> tuple[int, str]: ...

    def clear(self, expected: tuple[int, str]) -> None: ...

    def task_record(self, label: str) -> str | None: ...

    def list_page(self, page: int) -> list[Match]: ...

    def search(self, words: list[str], limit: int) -> list[Match]: ...
