"""Local desktop policy, approvals and read-back. No model or shell dispatch."""
import math
import os
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass

from src.domain.project import ToolError
from src.domain.windows import APPS, PRIORITIES, READ, SCHEMES, Change, ElevationRequired, Placement, Rect

TTL = 90
HELP = """Windows controls (normal Windows user)
  /win system | power              System, battery and power plans
  /win windows | processes         Eligible app windows or grouped processes
  /win foreground | inspect ID     Window state and native control classes
  /win minimize|maximize|restore ID
  /win left|right|center ID        Arrange a window in its current work area
  /win split LEFT_ID RIGHT_ID      Arrange two windows side by side
  /win priority ID normal|below-normal|idle   Affects the entire app process
  /win awake MINUTES [display]     Prevent idle sleep for 1-240 minutes
  /win awake off                   Release this session's request
  /win plan balanced|saver|performance    Select an installed plan
  /win open charmap|mixer          Launch a fixed Windows utility
  /win approve CODE                Approve one current preview within 90s
  /win undo | cancel | history     Preview reversal, discard or show outcomes
Use IDs from /win windows. Desktop changes require a local interactive terminal."""
SINGLE = {"minimize", "maximize", "restore", "left", "right", "center", "inspect"}
OBSERVATIONS = {
    "windows status": "system", "system status": "system", "status do windows": "system",
    "how much ram is available": "system", "quanta ram está disponível": "system",
    "list windows": "windows", "liste as janelas": "windows",
    "battery status": "power", "status da bateria": "power", "qual o status da bateria": "power",
    "list app processes": "processes", "active window": "foreground",
}


def observation(text):
    return OBSERVATIONS.get(text.strip().casefold().removesuffix("?"))


def _id(value):
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value) or int(value) > 0xffffffff:
        raise ToolError("Use the numeric window ID from /win windows.")
    return int(value)


def parse_windows(text):
    if not text.strip() or not text.isprintable() or len(text) > 100:
        raise ToolError("Enter a single Windows operation. See /win help.")
    action, *args = text.lower().split()
    if action in SINGLE and len(args) == 1:
        return action, (_id(args[0]),)
    if action == "split" and len(args) == 2:
        ids = tuple(map(_id, args))
        if ids[0] == ids[1]:
            raise ToolError("Choose two distinct windows.")
        return action, ids
    if action == "priority" and len(args) == 2 and args[1] in PRIORITIES:
        return action, (_id(args[0]), args[1])
    if action in (READ | {"undo"}) - {"inspect"} and not args:
        return action, ()
    if action == "plan" and len(args) == 1 and args[0] in SCHEMES:
        return action, (SCHEMES[args[0]],)
    if action == "open" and len(args) == 1 and args[0] in APPS:
        return action, (args[0],)
    if action == "awake":
        if args == ["off"]:
            return action, (0, False)
        if (args and args[1:] in ([], ["display"]) and re.fullmatch(r"[1-9][0-9]{0,2}", args[0])
                and int(args[0]) <= 240):
            return action, (int(args[0]), len(args) == 2)
    raise ToolError("Unsupported Windows operation or arguments. See /win help.")


def _scheme(value):
    return next((key for key, guid in SCHEMES.items() if guid == value), f"custom ({value})")


def _priority(value):
    return next((key for key, level in PRIORITIES.items() if level == value), "other")


def _place(win, action):
    original = win.placement
    area = win.area
    rect = original.rect
    mode = {"minimize": "minimized", "maximize": "maximized"}.get(action, "normal")
    half = (area.left + area.right) // 2
    if action == "left":
        rect = area._replace(right=half)
    elif action == "right":
        rect = area._replace(left=half)
    elif action == "center":
        width = min(rect.right - rect.left, area.right - area.left)
        height = min(rect.bottom - rect.top, area.bottom - area.top)
        left = (area.left + area.right - width) // 2
        top = (area.top + area.bottom - height) // 2
        rect = Rect(left, top, left + width, top + height)
    target = Placement(mode, rect, mode == "minimized" and original.state == "maximized")
    if mode == "minimized" and original.state == mode:
        target = original
    return Change("placement", original, target, win)


def _label(value):
    rect = value.rect
    return (f"{value.state} | normal bounds {rect.left},{rect.top} "
            f"{rect.right-rect.left}x{rect.bottom-rect.top}")


def _describe(change):
    start, end = change.before, change.after
    if change.operation == "plan":
        return f"Active Windows power plan: {_scheme(start)} -> {_scheme(end)}"
    if change.operation == "open":
        return f"Launch Windows System32\\{APPS[end]} without arguments. Close it manually."
    if change.operation == "awake":
        if not end[0]:
            return "Release this session's idle-sleep request."
        mode = "system and display" if end[1] else "system"
        return f"Keep {mode} awake for {end[0]} min. Windows security timeouts still apply."
    if change.operation == "priority":
        return f"{change.target.label()} | process priority {_priority(start)} -> {_priority(end)}"
    return f"{change.target.label()} | {_label(start)} -> {_label(end)}"


@dataclass(frozen=True)
class Preview:
    changes: tuple[Change, ...]
    token: str
    expires: float
    undo: bool = False
    elevated: bool = False


class WindowsControls:
    def __init__(self, backend=None, *, interactive=False):
        self._backend = backend
        self.interactive = interactive
        self.pending = None
        self.previous = ()
        self.history = deque(maxlen=20)
        self._lock = threading.RLock()
        self._request = None
        self._timer = None
        self._until = 0
        self._awake = (0, False)

    @property
    def os(self):
        if self._backend is None:
            if os.name != "nt":
                raise ToolError("Windows controls require a local Windows session.")
            from src.infrastructure.tools.win32 import Windows
            self._backend = Windows()
        return self._backend

    def _stop(self):
        with self._lock:
            if self._timer:
                self._timer.cancel()
            request = self._request
            self._request, self._timer, self._awake = None, None, (0, False)
            if request is not None:
                self.os.release(request)

    def _expire(self, request):
        with self._lock:
            if self._request is request:
                self._stop()

    def keep_awake(self, minutes, display=False):
        if type(minutes) is not int or not 1 <= minutes <= 240 or type(display) is not bool:
            raise ToolError("Choose 1 to 240 minutes.")
        with self._lock:
            if self._request is not None:
                raise ToolError("Release the current request first with /win awake off.")
            self._request = self.os.hold(display)
            try:
                self._awake = minutes, display
                self._until = time.monotonic() + minutes*60
                self._timer = threading.Timer(minutes*60, self._expire, args=(self._request,))
                self._timer.daemon = True
                self._timer.start()
            except BaseException:
                self._stop()
                raise

    def close(self):
        self.pending = None
        self.previous = ()
        self.history.clear()
        self._stop()

    def _observe(self, action, args):
        if action == "system":
            return self.os.system()
        if action == "power":
            available = self.os.schemes()
            names = ", ".join(k for k, v in SCHEMES.items() if v in available)
            with self._lock:
                left = max(0, math.ceil((self._until - time.monotonic())/60)) if self._request else 0
                mode = "system + display" if self._awake[1] else "system"
            return (f"{self.os.battery()}\nActive plan: {_scheme(self.os.scheme())}\n"
                    f"Selectable plans: {names or 'none'}\nThis session's awake request: "
                    + (f"{mode}, {left} min remaining" if left else "off"))
        if action in ("windows", "processes"):
            items = self.os.windows()
            if not items:
                return "No eligible application windows on this desktop."
            if action == "windows":
                rows = [f"{item.label()} | {item.placement.state}" for item in items]
            else:
                unique = {item.pid: item for item in items}
                rows = [f"PID {pid} | {item.image} | priority {_priority(item.priority)} | "
                        f"window ID {item.hwnd}" for pid, item in unique.items()]
            return "\n".join(rows[:40] + (["[First 40 entries shown.]"] if len(rows) > 40 else []))
        win = self.os.foreground() if action == "foreground" else self.os.window(args[0])
        counts = self.os.controls(win.hwnd)
        classes = ", ".join(f"{k} ({v})" for k, v in list(counts.items())[:16])
        return (f"{win.label()} | {_label(win.placement)} | priority {_priority(win.priority)}\n"
                f"Native controls (up to 128): {classes or 'none exposed'}")

    def _changes(self, action, args):
        if action == "undo":
            if not self.previous:
                raise ToolError("No reversible Windows change in this session.")
            return tuple(item.reverse() for item in reversed(self.previous))
        if action == "open":
            return (Change("open", None, args[0]),)
        if action == "plan":
            if args[0] not in self.os.schemes():
                raise ToolError("Plan not installed. Check /win power.")
            return (Change("plan", self.os.scheme(), args[0]),)
        if action == "awake":
            if self._request is not None and args[0]:
                raise ToolError("Release the current request first with /win awake off.")
            return (Change("awake", self._awake, args),)
        win = self.os.window(args[0])
        if action == "priority":
            if win.priority not in PRIORITIES.values() or win.image.casefold() == "explorer.exe":
                raise ToolError("Priority control is unavailable for this process.")
            return (Change("priority", win.priority, PRIORITIES[args[1]], win),)
        if action == "split":
            other = self.os.window(args[1])
            if win.area != other.area:
                raise ToolError("Select windows on the same monitor.")
            return _place(win, "left"), _place(other, "right")
        return (_place(win, action),)

    def _current(self, change):
        if change.operation == "awake":
            return self._awake
        if change.operation == "plan":
            return self.os.scheme()
        item = self.os.window(change.target.hwnd)
        if item.identity() != change.target.identity() or item.area != change.target.area:
            raise ToolError("Window identity or monitor changed. Preview again.")
        return getattr(item, change.operation)

    def _check(self, changes):
        for item in changes:
            if item.operation != "open" and self._current(item) != item.before:
                raise ToolError("Target changed. Inspect its state and preview again.")

    def _preview(self, changes, undo=False, elevated=False):
        self._check(changes)
        self.pending = Preview(changes, secrets.token_hex(4), time.monotonic()+TTL, undo, elevated)
        lines = ["Windows undo preview" if undo else "Windows preview"]
        if elevated:
            lines.append("Requires Windows UAC: System32\\powercfg.exe /setactive " + changes[0].after)
        lines.extend(_describe(item) for item in changes)
        return "\n".join(lines)

    def prompt(self):
        if not self.interactive:
            return "Preview only. Use chat or --tools in a local terminal to approve."
        if not self.pending or self.pending.expires <= time.monotonic():
            return "Preview expired. Request a new preview."
        return f"Review, then type /win approve {self.pending.token} within 90s or /win cancel."

    def prepare(self, text):
        self.pending = None
        action, args = parse_windows(text)
        if action in READ:
            return self._observe(action, args)
        # Fail before preview if the adapter is unavailable or the caller is elevated.
        if not self.os:
            raise ToolError("Windows controls unavailable.")
        changes = self._changes(action, args)
        if all(c.before == c.after for c in changes):
            return "Already in the requested state. No change."
        return self._preview(changes, undo=action == "undo")

    def _apply(self, item, elevated=False):
        if item.operation == "awake":
            if item.after[0]:
                self.keep_awake(*item.after)
            else:
                self._stop()
        elif item.operation == "plan":
            self.os.activate(item.before, item.after, elevated)
        else:
            self.os.mutate(item)
        deadline = time.monotonic() + 2
        while self._current(item) != item.after:
            if time.monotonic() >= deadline:
                raise ToolError("Windows did not confirm the exact requested state.")
            time.sleep(.04)

    def _commit(self, preview):
        changes = preview.changes
        self._check(changes)
        if changes[0].operation == "open":
            app = changes[0].after
            pid = self.os.launch(app)
            return f"Verified new {APPS[app]} window | PID {pid}. Close it manually."
        attempted = []
        try:
            for item in changes:
                self._check((item,))
                if item.before == item.after:
                    continue
                attempted.append(item)
                self._apply(item, preview.elevated)
            self._check(tuple(item.reverse() for item in changes))
        except ElevationRequired:
            if preview.elevated or len(changes) != 1 or item.operation != "plan":
                raise
            return self._preview(changes, preview.undo, True)
        except (ToolError, OSError, KeyboardInterrupt) as exc:
            uncertain = False
            for item in reversed(attempted):
                try:
                    current = self._current(item)
                    if current == item.after and not preview.elevated:
                        self._apply(item.reverse())
                    elif current != item.before:
                        uncertain = True
                except (ToolError, OSError):
                    uncertain = True
            result = ("State uncertain. Inspect the target before continuing." if uncertain
                      else "Original state verified.")
            raise ToolError(f"Windows change failed. {exc} {result}") from exc
        reversible = not preview.undo and not (item.operation == "awake" and not item.after[0])
        self.previous = changes if reversible else ()
        return "Verified Windows change\n" + "\n".join(_describe(c) for c in changes)

    def approve(self, code):
        preview, self.pending = self.pending, None  # single use even on denial
        if not self.interactive or not preview or not re.fullmatch("[0-9a-f]{8}", code):
            raise ToolError("No valid local approval. Request a fresh preview.")
        if not secrets.compare_digest(preview.token, code) or time.monotonic() >= preview.expires:
            raise ToolError("Approval incorrect or expired. Request a fresh preview.")
        kind = "+".join(item.operation for item in preview.changes)
        try:
            result = self._commit(preview)
        except (ToolError, OSError, KeyboardInterrupt):
            self.history.append(kind + " failed")
            raise
        self.history.append(kind + (" awaiting UAC approval" if self.pending else " verified"))
        return result
