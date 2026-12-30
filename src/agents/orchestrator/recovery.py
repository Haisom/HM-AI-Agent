"""Small, explicit recovery strategies. No generated commands or write retries."""
import errno
import re
from http.client import IncompleteRead, RemoteDisconnected
from pathlib import PurePosixPath
from time import sleep

from src.agents.coder.edits import ProposalError
from src.agents.coder.repair import MAX_REPAIRS
from src.agents.planner.goals import Step
from src.application.tools import parse
from src.domain.project import InvalidProposal, ToolError

MAX_RECOVERIES = 3
EDITS = {"replace", "draft", "redraft", "repair", "verify"}


class MissingSymbol(ToolError):
    pass


class ShortAnswer(ToolError):
    pass


class VerificationError(ToolError):
    pass


def transient(exc):
    cause = exc.__cause__ if isinstance(exc, ToolError) and exc.__cause__ else exc
    return (isinstance(cause, (ConnectionError, TimeoutError, IncompleteRead, RemoteDisconnected))
            or isinstance(cause, OSError) and (cause.errno in (errno.EAGAIN, errno.EBUSY, errno.EINTR)
                                               or getattr(cause, "winerror", None) in (32, 33)))


def explain(exc):
    if getattr(exc, "winerror", None) in (32, 33):
        return "Another process has locked this file."
    if isinstance(exc, FileNotFoundError):
        return "No such file in the selected project."
    if isinstance(exc, PermissionError) and not transient(exc):
        return "Permission denied for this project item."
    return str(exc).strip() or type(exc).__name__


def _missing_file(task, step):
    """Follow only one exact, visible basename. Never redirect an edit."""
    if any(s.action in EDITS or s.action == "compare" for s in task.steps):
        return None
    if step.action not in ("check", "info", "read", "outline", "sample"):
        return None
    name, suffix = step.arg, ""
    if step.action == "read":
        req = parse("/read " + name)
        name = req.argument
        if req.last:
            suffix = f" {req.first}:{req.last}"
    if not name or any(c in name for c in "/\\:") or name.startswith("."):
        return None
    scan = task.workspace.scan()
    if scan.partial:
        raise ToolError("Incomplete scan. Supply the exact relative path.")
    matched = [i.name for i in scan.entries if not i.directory
               and PurePosixPath(i.name).name.casefold() == name.casefold()]
    if len(matched) > 1:
        raise ToolError("Ambiguous filename. Specify one of " + ", ".join(matched[:4]))
    if not matched or matched[0] == name:
        return None
    path = matched[0]
    if step.action == "info" and task.cursor+1 < len(task.steps):
        if task.steps[task.cursor+1] == Step("sample", name):
            task.steps[task.cursor+1] = Step("sample", path)
    arg = f'"{path}"{suffix}' if step.action == "read" else path
    return f"Unique visible match for {name}: {path}", [Step(step.action, arg)]


def alternative(task, step, exc):
    """Return a recovery description and its bounded next steps, or decline."""
    if len(task.recoveries) >= MAX_RECOVERIES:
        return None
    action = step.action
    if isinstance(exc, VerificationError) and task.patch:
        previous = task.steps[task.cursor-1]
        if task.workspace.read_bytes(step.arg) != task.patch.before:
            return None
        if previous.action == "repair" and len(task.attempted) < MAX_REPAIRS:
            return "Recheck the next diagnostic on the working copy", [previous]
        if previous.action == "draft":
            reason = f"{str(exc)[:145]}\nRejected diff (data only):\n{task.patch.preview[:145]}"
            return "Request a corrected draft", [Step("redraft", step.arg, (*previous.extra, reason)), step]
    if action == "draft" and task.draft_source is not None and (
            isinstance(exc, (ProposalError, InvalidProposal)) or transient(exc)):
        return "Regenerate the replacement against the original", [
            Step("redraft", step.arg, (*step.extra, str(exc)))]
    # Remaining strategies get one attempt. Never repeat an unchanged failing step.
    if (task.cursor and task.cursor-1 in task.recoveries) or task.failures:
        return None
    if isinstance(exc, FileNotFoundError) or isinstance(exc.__cause__, FileNotFoundError):
        return _missing_file(task, step)
    if isinstance(exc, MissingSymbol):
        match = re.fullmatch(r"(?:[a-zA-Z_]\w*(?:::|\.))*([a-zA-Z_]\w*)(?:\(\))?", step.arg)
        if match and match[1] != step.arg:
            return "Look up the unqualified symbol only", [Step("trace", match[1])]
    if isinstance(exc, ShortAnswer) and action == "answer":
        return "Request a shorter summary", [Step("brief")]
    if action not in EDITS and transient(exc):
        # Give the other process time to release a short-lived Windows file lock.
        sleep(0.25)
        return "Retry a transient read failure once", [step]
    return None
