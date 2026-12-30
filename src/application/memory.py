"""Explicit writes, literal keyword retrieval and short, attributed model context."""
import re
import unicodedata
from dataclasses import dataclass

from src.application.tools import parse, printable
from src.domain.memory import Fragment, Notebook
from src.domain.project import Project, ToolError

COMMANDS = {"remember", "checkpoint", "learn", "recall", "memory", "forget"}
HELP = """Local memory (saved only on explicit commands)
  /remember label = value    Save or replace a project fact
  /checkpoint label = text   Save or update a task record
  /learn path [N:M]          Save a short snapshot with source lines
  /recall words              Search saved notes and excerpts
  /memory [page]             List exact labels in this project
  /forget label              Remove one exact label and its indexed text
  /forget-all                Review and confirm clearing this project's notebook
Add --private after the command for manual lookup only (never sent to AI)."""

SECRET = re.compile(
    r"(?i)(?:\b(?:password|passwd|senha|access[_ -]?token|auth[_ -]?token|api[_ -]?key|"
    r"secret|authorization|client[_ -]?secret|private[_ -]?key|token)\b\s*(?:[\"']?\s*[:=]|\s+is\b)"
    r"|-----BEGIN [^-\n]*PRIVATE KEY-----|\bbearer\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_)\S{10,}"
    r"|://[^\s/:]+:[^\s/]+@|\bAKIA[A-Z0-9]{16}\b)")
TRANSCRIPT = re.compile(r"(?im)^\s*(?:You>|hAIsom>|HM>|User:|Assistant:|PS [A-Z]:\\)")
STOP = set("""the a an this that these those is are was were be do did does can could would
will should please just reply only with and then from for by in on of my our your
we it to at as what which where when who why how me tell show about give use using
remember saved you have value exact answer return according
que qual quais onde como quando por para da do das dos com sem eu voce meu minha nosso
nossa um uma os as de em no na e o a ao ou seu sua responda apenas
lembra lembrar salvo favor diga sobre""".split())
GENERIC = {"project", "projeto", "name", "nome", "code", "codigo", "file", "arquivo",
           "test", "tests", "teste", "command", "comando", "program", "python", "run"}


def _plain(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if not unicodedata.combining(c))


def clear_request(text):
    return _plain(text.strip()).rstrip(".!?") in (
        "/forget-all", "/forget-all --private", "forget everything you remembered",
        "forget everything", "forget all memories", "esqueca tudo", "esqueca tudo que voce lembrou")


def _words(text, *, automatic=False):
    tokens = re.findall(r"[^\W_]+", _plain(text), re.UNICODE)
    if automatic:
        tokens = [t for t in tokens if t not in STOP and len(t) > 1]
    return list(dict.fromkeys(t for t in tokens if len(t) <= 80))[:16]


def _safe(text):
    if SECRET.search(text) or TRANSCRIPT.search(text):
        raise ToolError("Possible credential or transcript. Save a non-sensitive summary instead.")
    if printable(text) != text or "\r" in text:
        raise ToolError("Remove control characters before saving.")


def _format(hit):
    # Keep a fact and its label together. Smaller models can confuse metadata
    # with the answer if a date or attribution separates the two.
    if hit.kind == "snapshot":
        return f"[{hit.kind}: {hit.label} | {hit.source} | {hit.saved}]\n{hit.body}"
    return f"[{hit.kind} | {hit.source} | {hit.saved}]\n{hit.label}: {hit.body}"


@dataclass(frozen=True)
class MemoryResult:
    text: str
    evidence: str = ""
    invalidate: bool = False


def _snapshot(project, arg):
    # Reuse the Phase 3 path and line rules. No recursive or automatic import.
    req = parse("/read " + arg)
    item = project.entry(req.argument)
    lines = project.read(item.name).splitlines()
    if not req.last and len(lines) > 80:
        raise ToolError("Select at most 80 lines with /learn path N:M.")
    end = min(req.last or len(lines), len(lines))
    selected = lines[req.first-1:end]
    text = "\n".join(selected)
    if not text.strip() or len(text) > 12000 or any(len(line) > 900 for line in selected):
        raise ToolError("Choose nonempty text up to 12,000 characters and 900 per line.")
    _safe(text)
    label = "file:" + item.name
    _safe(label)
    parts = []
    start = req.first
    block = []
    for number, line in enumerate(selected, req.first):
        if block and len("\n".join(block)) + len(line) + 1 > 900:
            parts.append(Fragment(f"{item.name}:{start}-{number-1}", "\n".join(block)))
            start, block = number, []
        block.append(line)
    parts.append(Fragment(f"{item.name}:{start}-{end}", "\n".join(block)))
    return label, parts


class Memory:
    def __init__(self, project: Project, public: Notebook, private: Notebook):
        self.project = project
        self.public = public
        self.private = private
        self._revision = None

    def changed(self):
        revision = self.public.revision()
        changed = self._revision is not None and revision != self._revision
        self._revision = revision
        return changed

    def save_task(self, label, goal, summary):
        label = " ".join(label.split())
        if (not re.fullmatch(r"[\w][\w .-]{0,71}", label) or not _words(label)
                or not goal.isprintable() or not goal.strip() or len(goal) > 500):
            raise ToolError("Use a short checkpoint label, up to 72 characters.")
        # Keep one exact goal separate from the human-readable status. No serialized actions.
        body = goal + "\n" + summary[:990]
        _safe(label)
        _safe(body)
        replaced = self.public.save(label, "checkpoint", [Fragment("task", body)])
        return f"{'Updated' if replaced else 'Saved'} task checkpoint {label}."

    def task_goal(self, label):
        record = self.public.task_record(" ".join(label.split()))
        if not record or "\n" not in record:
            raise ToolError("No such saved task. Use the exact label from /save-task.")
        goal = record.split("\n", 1)[0]
        _safe(goal)
        return goal

    def command(self, text, *, strict=False, confirm=None):
        text = text.strip()
        if clear_request(text):
            private = text.casefold().rstrip(".!?").endswith("--private")
            store = self.private if private else self.public
            scope = "private" if private else "project"
            snapshot = store.inventory()
            count = snapshot[0]
            if not count:
                return MemoryResult(f"No {scope} memories saved for {self.project.name}.")
            if confirm is None:
                raise ToolError("Nothing deleted. Use /forget-all in chat or --tools to confirm.")
            phrase = f"FORGET {scope.upper()} {count}"
            prompt = (f"Delete {count} saved {scope} records in {self.project.name}? "
                      f"Other notebooks and project files stay unchanged. "
                      f"Type {phrase} to confirm or Enter to cancel: ")
            if confirm(prompt) != phrase:
                return MemoryResult("Cancelled. Nothing deleted.")
            store.clear(snapshot)
            return MemoryResult(f"Removed {count} {scope} records.", invalidate=not private)
        if not text.startswith("/") and not strict:
            return None
        name, _, arg = text.removeprefix("/").partition(" ")
        name = name.casefold()
        if name not in COMMANDS:
            return None
        if len(arg) > 1800 or not text.isprintable():
            raise ToolError("Use a single short memory command without control characters.")
        arg = arg.strip()
        private = arg.split(" ", 1)[0] == "--private"
        if private:
            arg = arg[len("--private"):].strip()
        if arg.startswith("--"):
            raise ToolError("Unknown memory option.")
        store = self.private if private else self.public
        scope = f"{self.project.name} / {'private' if private else 'project'}"
        if name == "memory":
            if arg and not re.fullmatch("[1-9][0-9]{0,5}", arg):
                raise ToolError("Usage: /memory [--private] [page number]")
            page = int(arg or "1")
            rows = store.list_page(page)
            lines = [f"{scope} | page {page}"]
            lines += [f"{r.label}  ({r.kind}, {r.saved})" for r in rows[:20]]
            if not rows:
                lines.append("No memories on this page.")
            if len(rows) > 20:
                lines.append(f"Next page: {page+1}")
            return MemoryResult("\n".join(lines))
        if not arg:
            raise ToolError(f"/{name} needs an argument. See /help.")
        if name == "recall":
            words = _words(arg)
            if not words:
                raise ToolError("Use one or more search words.")
            hits = store.search(words, 6)
            if not hits:
                return MemoryResult(f"{scope} | No matching memories.")
            report = scope + "\n" + "\n".join(_format(hit) for hit in hits)
            return MemoryResult(report, "" if private else report)
        if name == "forget":
            store.forget(arg)
            return MemoryResult(f"{scope} | Removed {arg}.", invalidate=not private)
        if name == "learn":
            try:
                label, parts = _snapshot(self.project, arg)
            except OSError:
                raise ToolError("Cannot read that project excerpt.") from None
            kind = "snapshot"
        else:
            label, sep, body = arg.partition("=")
            label, body = " ".join(label.split()), body.strip()
            if (not sep or not re.fullmatch(r"[\w][\w .-]{0,71}", label)
                    or not _words(label) or not body or len(body) > 1500):
                raise ToolError(f"Use /{name} label = text (72 label and 1,500 text characters max).")
            _safe(arg)
            _safe(body)
            kind = "checkpoint" if name == "checkpoint" else "note"
            parts = [Fragment("user", body)]
        replaced = store.save(label, kind, parts)
        verb = "Updated" if replaced else "Saved"
        return MemoryResult(f"{scope} | {verb} {label}.", invalidate=replaced and not private)

    def suggest(self, question):
        words = _words(question, automatic=True)
        if not words:
            return ""
        # Keep automatic context lean. Exact labels and multiple matches beat weak hits.
        candidates = []
        for hit in self.public.search(words, 12):
            keys = set(_words(hit.label))
            body = set(re.findall(r"[^\W_]+", _plain(hit.body)))
            matches = (keys | body).intersection(words)
            if not matches:
                continue
            if len(matches) == 1 and not keys.issubset(matches):
                if matches <= GENERIC or (not keys.intersection(words)
                                          and max(map(len, matches)) < 5):
                    continue
            score = 2*len(keys.intersection(words)) + len(matches) + 3*keys.issubset(matches)
            candidates.append((score, hit))
        candidates.sort(key=lambda pair: -pair[0])
        if not candidates:
            return ""
        # The existing chat budget clips again if this still exceeds model capacity.
        top = candidates[0][0]
        return "Project memory: " + self.project.name + "\n" + "\n".join(
            _format(hit) for score, hit in candidates[:2] if score >= top / 2)
