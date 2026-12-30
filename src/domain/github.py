"""GitHub command allowlist. No arbitrary URL, Git command or repo-changing input."""
from dataclasses import dataclass
import re

from src.domain.project import ToolError

READS = {"repo": ("", "metadata"), "issues": ("/issues?state=open&per_page=5", "issues"),
         "pulls": ("/pulls?state=open&per_page=5", "pull_requests"),
         "commits": ("/commits?per_page=5", "contents")}
HELP = """Read: repo | issues | issue NUMBER | pulls | pull NUMBER | commits | checks REF
Write after preview: branch NAME FULL_SHA | pr HEAD BASE TITLE | comment NUMBER TEXT
Use help for commands or exit to forget the session token."""


def require(condition, message="Unexpected GitHub response."):
    if not condition:
        raise ToolError(message)


def repository(value):
    require(isinstance(value, str)
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}", value)
            and value.split("/")[1] not in (".", ".."), "Use one GitHub repository as OWNER/REPO.")
    return value


def _ref(name):
    require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,149}", name)
            and ".." not in name and name != "HEAD"
            and all(p and not p.startswith(".") and not p.endswith((".", ".lock")) for p in name.split("/")),
            "Use a simple branch name or commit ID.")
    return name


def _number(value):
    require(re.fullmatch("[1-9][0-9]{0,9}", value), "Use a positive issue or pull request number.")
    return value


@dataclass(frozen=True)
class Operation:
    action: str
    path: str
    permission: str
    payload: tuple = ()

    @property
    def write(self):
        return bool(self.payload)


def operation(text, *, read_only=False):
    require(isinstance(text, str) and text.isprintable() and len(text) <= 2000,
            "Use one printable command up to 2,000 characters.")
    parts = text.split()
    if len(parts) == 1 and text.strip() in READS:
        return Operation(parts[0], *READS[parts[0]])
    if len(parts) == 2:
        action, value = parts
        if action == "issue":
            return Operation(action, "/issues/" + _number(value), "issues")
        if action == "pull":
            return Operation(action, "/pulls/" + _number(value), "pull_requests")
        if action == "checks":
            ref = "HEAD" if value == "HEAD" else _ref(value).replace("/", "%2F")
            return Operation(action, f"/commits/{ref}/check-runs?per_page=20", "checks")
    require(not read_only, "An unattended job can run one read command only.")
    if len(parts) == 3 and parts[0] == "branch":
        _, name, sha = parts
        require(re.fullmatch("[0-9a-fA-F]{40}", sha), "Supply the full 40-character source commit SHA.")
        return Operation("branch", "/git/refs", "contents",
                         (("ref", "refs/heads/" + _ref(name)), ("sha", sha.lower())))
    if len(parts) >= 4 and parts[0] == "pr":
        _, head, base, title = text.split(maxsplit=3)
        require(head != base and len(title) <= 256, "Use different branches and a title up to 256 characters.")
        return Operation("pr", "/pulls", "pull_requests",
                         (("head", _ref(head)), ("base", _ref(base)), ("title", title)))
    if len(parts) >= 3 and parts[0] == "comment":
        _, number, body = text.split(maxsplit=2)
        return Operation("comment", f"/issues/{_number(number)}/comments", "issues", (("body", body),))
    raise ToolError("Unsupported GitHub command. Type help for syntax.")
