"""Typed desktop state. Only the CLI may approve a proposed change."""
from dataclasses import dataclass
from typing import NamedTuple

from src.domain.project import ToolError

SCHEMES = {
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "saver": "a1841308-3541-4fab-bc81-f71556f20b4a",
    "performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
}
PRIORITIES = {"idle": 64, "below-normal": 16384, "normal": 32}
APPS = {"charmap": "charmap.exe", "mixer": "SndVol.exe"}
READ = {"system", "power", "windows", "inspect", "processes", "foreground"}


class ElevationRequired(ToolError):
    pass


class Rect(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class Placement:
    state: str
    rect: Rect
    restore_max: bool = False


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    started: int
    thread: int
    image: str
    kind: str
    placement: Placement
    area: Rect
    priority: int

    def identity(self):
        return self.hwnd, self.pid, self.started, self.thread, self.image, self.kind

    def label(self):
        return f"{self.hwnd} | {self.image} | PID {self.pid}"


@dataclass(frozen=True)
class Change:
    operation: str
    before: object
    after: object
    target: Window | None = None

    def reverse(self):
        return Change(self.operation, self.after, self.before, self.target)
