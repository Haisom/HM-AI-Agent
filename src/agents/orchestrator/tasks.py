"""Session-only, sequential tasks. New actions come from validated plans or typed hits."""
import re
from http.client import HTTPException
from pathlib import PurePath

from src.agents.coder.edits import diff, propose
from src.agents.coder.repair import repair
from src.agents.orchestrator.recovery import (
    MissingSymbol, ShortAnswer, VerificationError, alternative, explain, transient,
)
from src.agents.planner.goals import MAX_STEPS, Step, plan
from src.agents.reviewer.checks import check
from src.application.chat import Conversation
from src.application.tools import Request, parse, printable
from src.application.windows import HELP as WINDOWS_HELP, WindowsControls, observation
from src.domain.project import InvalidProposal, ToolError
from src.infrastructure.ai.local import CONTEXT

MAX_PYTHON = 128
ERRORS = (ValueError, OSError, RuntimeError, HTTPException, KeyError, TypeError, IndexError)
HELP = """Offline tasks
  /plan GOAL      Preview a bounded plan without running it
  /task GOAL      Plan and run, e.g. trace Conversation then check main.py
  /step           Run just the next step
  /run or /resume Continue from the last completed step (Ctrl+C pauses)
  /tasks          Show the plan, progress and last error
  /recovery       Show attempted corrections and the current outcome
  /cancel         Drop the current task and any unapplied preview
  /save-task NAME Explicitly save a checkpoint in project memory
  /restore-task NAME  Replan a saved goal without running it
  /task replace "old" with "new" in path   Preview one exact change
  /task edit path [N:M]: instruction       Ask the local model for a patch
  Append 'and expect "text"' to require new text in either kind of patch
  /task repair path     Diagnose and repair Python, JSON or TOML syntax
  /apply          Write the current verified preview after review
  /undo           Restore the last applied version in this session
  /recomp help    PS2-to-Wii-Recomp reports and source locations
  /rea help       Offline REA headers, comparisons and address maps for DOL files
  /win help       Windows status, app layout and power controls"""


class Tasks:
    def __init__(self, tools, model=None, emit=print, *, windows=None):
        self.windows = windows if windows is not None else WindowsControls()
        self.tools = tools
        self.workspace = tools.workspace
        self.model = model
        self.emit = emit
        self.undo = None
        self.clear()

    def clear(self):
        self.windows.pending = None
        self.goal = ""
        self.steps = []
        self.results = []
        self.state = "idle"
        self.error = ""
        self.failures = 0
        self.patch = None
        self.draft_source = None
        self.attempted = set()
        self.recoveries = {}

    @property
    def cursor(self):
        return len(self.results)

    def show(self, message):
        self.emit(printable(message))

    def status(self):
        if not self.goal:
            return "No current task."
        lines = [f"Task {self.state} ({self.cursor}/{len(self.steps)}) | {self.goal}"]
        for i, step in enumerate(self.steps):
            mark = "done" if i < self.cursor else "next" if i == self.cursor else "pending"
            if i in self.recoveries:
                mark = "superseded"
            lines.append(f"  {i+1}. {step.title()} [{mark}]")
        lines.extend(self.recoveries.values())
        if self.error:
            lines.append(self.error)
        if self.state == "review":
            lines += [self.patch.preview, "Verified preview only. Use /apply or /cancel."]
        if self.state == "win-review":
            lines += [self.results[-1], self.windows.prompt()]
        return "\n".join(lines)

    def evidence(self):
        pairs = [(s.title(), result) for i, (s, result) in enumerate(zip(self.steps, self.results))
                 if i not in self.recoveries and s.action not in (
                     "info", "discover", "answer", "brief", "draft", "redraft", "replace", "verify", "repair",
                     "win-preview") and (s.action != "windows" or s.arg.lower() in ("power", "system"))]
        if not pairs:
            return ""
        share = 1350 // len(pairs)
        return "\n".join((title + "\n" + result)[:share] for title, result in pairs)

    def start(self, goal):
        self.clear()
        try:
            self._plan(goal)
        except ERRORS as exc:
            if goal.strip() and len(goal) <= 500 and goal.isprintable():
                self.goal = goal
                self.state = "stopped"
                self.error = "Planning failed: " + explain(exc)
            raise

    def _plan(self, goal):
        try:
            steps, ai = plan(goal, self.model)
        except ERRORS as exc:
            if not self.model or not (isinstance(exc, InvalidProposal) or transient(exc)):
                raise
            self.recoveries[-1] = f"[Recovery] Planning failed: {explain(exc)}. Replanning once."
            self.show(self.recoveries[-1])
            steps, ai = plan(goal, self.model, correction=True)
        if self.model and (ai or any(s.action in ("sample", "discover", "trace") for s in steps)):
            if len(steps) >= MAX_STEPS:
                raise ToolError("Leave room for a summary. Split the goal.")
            steps.append(Step("answer"))
        self.goal = goal
        self.steps = steps
        self.state = "planned"
        self.show(self.status())

    def _trace(self, term):
        matches = []
        symbol = re.compile(r"\b(?:class|def|struct|function|enum|fn)\s+" + re.escape(term) + r"\b", re.I)

        def collect(path, number, line):
            source = PurePath(path).suffix.lower() in (
                ".py", ".js", ".ts", ".cpp", ".h", ".c", ".hpp", ".rs", ".java")
            declaration = source and bool(symbol.search(line))
            rank = (not declaration, not source, path.startswith(("tests/", "scripts/")))
            matches.append((rank, path, number))

        report = self.tools.search(term, collect)
        if not matches:
            raise MissingSymbol(f"No local hits for {term}. Try a smaller literal. {report}")
        reads = {}
        for _, path, number in sorted(matches):
            if path not in reads:
                reads[path] = Step("excerpt", path, (str(max(1, number-2)), str(number+8)))
            if len(reads) == 2:
                break
        return report, list(reads.values())

    def _discover(self):
        scan = self.workspace.scan()
        visible = {item.name for item in scan.entries if not item.directory}
        choices = ["README.md", "pyproject.toml", "main.py", "package.json", "CMakeLists.txt",
                   "Cargo.toml", "Makefile", "AGENTS.md"]
        picked = [name for name in choices if name in visible][:3]
        if not picked:
            picked = sorted(name for name in visible if name.endswith((".md", ".py", ".txt")))[:2]
        return ("Selected " + ", ".join(picked) if picked else "No entry points found.",
                [Step("sample", name) for name in picked])

    def _python_files(self):
        scan = self.workspace.scan()
        paths = [i.name for i in scan.entries if not i.directory and i.name.lower().endswith(".py")]
        if not paths or scan.partial or len(paths) > MAX_PYTHON:
            raise ToolError(f"Need a complete scan of 1 to {MAX_PYTHON} visible Python files. "
                            "Narrow --root or check one file.")
        for idx, path in enumerate(paths, 1):
            self.show(f"  python-compile {idx}/{len(paths)} {path}")
            check(path, self.workspace.read(path))
        return (f"PASS python-compile for {len(paths)} visible files. "
                f"Excluded or unavailable entries: {scan.omitted}.")

    def _execute(self, step):
        action, arg = step.action, step.arg
        if action in ("windows", "win-preview"):
            return self.windows.prepare(arg), []
        if action == "discover":
            return self._discover()
        if action == "trace":
            return self._trace(arg)
        if action == "locate":
            report = self.tools.execute(Request("find", arg))
            return report, [Step("trace", arg)]
        if action == "python-files":
            result = self._python_files()
        elif action == "check":
            result = f"PASS {check(arg, self.workspace.read(arg))} {arg}"
        elif action == "compare":
            other, = step.extra
            result = diff(arg, self.workspace.read(arg), other, self.workspace.read(other))
        elif action in ("sample", "excerpt"):
            first, last = (1, 30) if action == "sample" else map(int, step.extra)
            result = self.tools.execute(Request("read", arg, first, last))
        elif action == "repair":
            patch, detail, candidate = repair(self.workspace, arg, self.model, self.patch, self.attempted)
            if patch is None:
                return detail, []
            self.patch = patch
            self.attempted.add(candidate)
            return detail + "\nCumulative preview only\n" + patch.preview, [Step("verify", arg)]
        elif action in ("replace", "draft", "redraft"):
            if action == "draft":
                self.draft_source = self.workspace.read_bytes(arg)
            if action == "redraft" and self.workspace.read_bytes(arg) != self.draft_source:
                raise ToolError("File changed before correction. Start a new task.")
            self.patch = propose(self.workspace, step, self.model)
            if action != "replace" and self.patch.before != self.draft_source:
                raise ToolError("File changed during the draft. Start a new task.")
            result = "Preview only\n" + self.patch.preview
        elif action == "verify":
            if self.workspace.read_bytes(arg) != self.patch.before:
                raise ToolError("File changed since preview. Start a new task.")
            try:
                test = self.patch.verify()
            except ToolError as exc:
                raise VerificationError(str(exc)) from exc
            result = f"PASS {test} on the isolated copy. Original unchanged."
        elif action in ("answer", "brief"):
            prompt = ("Give one sentence, under 40 words. Cite one source. " if action == "brief" else
                      "Answer briefly from these results. Cite sources. State any gaps. ")
            turn = Conversation(self.model, CONTEXT, limit=128).send(
                prompt + self.goal,
                lambda chunk: None, evidence=self.evidence())
            if turn.truncated:
                raise ShortAnswer("Incomplete local summary. Use a more focused goal.")
            result = "Model interpretation (check against the results above)\n" + turn.answer
        else:
            result = self.tools.execute(parse("/" + action + " " + arg))
        return result, []

    def _advance(self, step):
        # Stage all queue changes until the result (especially a diff) has been displayed.
        cursor = self.cursor
        before = (self.steps.copy(), self.patch, self.draft_source,
                  self.attempted.copy(), self.recoveries.copy())
        try:
            self.show(f"[{cursor+1}/{len(self.steps)}] {step.title()}")
            try:
                result, more = self._execute(step)
            except ERRORS as exc:
                recovery = alternative(self, step, exc)
                if not recovery:
                    raise
                reason, more = recovery
                result = f"[Recovery] Step {cursor+1}: {explain(exc)[:320]}\n{reason}."
                self.recoveries[cursor] = result
            if len(self.steps) + len(more) > MAX_STEPS:
                raise ToolError("Step limit reached. Split this goal.")
            self.show(result if len(result) <= 2400 or step.action in ("replace", "draft", "redraft", "repair")
                      else result[:2400] + "\n[Output clipped. Narrow this task.]")
            if more:
                self.show("Next from local results: " + ", ".join(s.title() for s in more))
            self.steps[cursor+1:cursor+1] = more
            self.results.append(result[:4000])
            self.error, self.failures = "", 0
        finally:
            if self.cursor == cursor:
                self.steps, self.patch, self.draft_source, self.attempted, self.recoveries = before
                self.windows.pending = None

    def run(self, one=False):
        if self.state not in ("planned", "paused", "retry"):
            raise ToolError("No runnable task. Use /tasks or start a new /plan.")
        self.state = "running"
        try:
            while self.cursor < len(self.steps):
                step = self.steps[self.cursor]
                self._advance(step)
                if one and self.cursor < len(self.steps):
                    self.state = "paused"
                    self.show("Paused. Use /step, /resume or /cancel.")
                    return
        except KeyboardInterrupt:
            self.state = "paused"
            self.show("Paused. Use /resume or /cancel.")
            return
        except ERRORS as exc:
            self.failures += 1
            retry = (self.failures < 2 and step.action not in ("verify", "redraft", "repair", "brief")
                     and (not self.cursor or self.cursor-1 not in self.recoveries))
            self.state = "retry" if retry else "stopped"
            hint = "Correct the issue and /resume once." if retry else "Start a new /plan."
            self.error = f"Step {self.cursor+1} failed ({step.title()}): {explain(exc).rstrip('.')}. {hint}"
            raise ToolError(self.error) from exc
        if self.patch and (self.steps[-1].action != "verify" or self.cursor-1 in self.recoveries):
            self.state = "stopped"
            self.error = "Missing final verification. Start a new plan."
            raise ToolError(self.error)
        if self.windows.pending:
            self.state = "win-review"
            self.show(self.windows.prompt())
            return
        self.state = "review" if self.patch else "completed"
        self.show("Verified preview only. Use /apply or /cancel." if self.patch
                  else f"Completed {self.cursor} local steps.")

    def _save(self, memory, name):
        if (self.goal.casefold().lstrip("/").startswith("win ")
                or any(s.action in ("windows", "win-preview") for s in self.steps)):
            raise ToolError("Windows targets and approvals are session-only.")
        if not memory or not self.goal or "=" in name or name.startswith("-"):
            raise ToolError("Use /save-task NAME with an active task and project memory enabled.")
        text = f"{self.state} {self.cursor}/{len(self.steps)} | recoveries {len(self.recoveries)}"
        checks = [result.splitlines()[0] for step, result in zip(self.steps, self.results)
                  if step.action in ("verify", "check", "python-files", "repair") and result.startswith("PASS ")]
        if checks:
            text += " | last check " + checks[-1].partition(" on the isolated copy")[0][:150]
        if self.cursor < len(self.steps):
            text += " | next " + self.steps[self.cursor].title()
        if self.error:
            text += " | " + self.error.splitlines()[0][:180]
        self.show(memory.save_task(name, self.goal, text))

    def _windows(self, arg):
        action, _, value = arg.partition(" ")
        if arg.lower() in ("", "help"):
            self.show(WINDOWS_HELP)
        elif arg.lower() == "history":
            self.show("\n".join(self.windows.history) or "No Windows changes recorded.")
        elif arg.lower() == "cancel":
            if self.state == "win-review":
                self.clear()
            self.show("No pending Windows change.")
        elif action.lower() == "approve":
            if self.state != "win-review":
                raise ToolError("No Windows change awaiting approval.")
            try:
                result = self.windows.approve(value)
            except (ToolError, OSError, KeyboardInterrupt) as exc:
                self.state = "stopped"
                self.error = f"Windows action stopped. {exc}"
                raise ToolError(self.error) from exc
            self.results[-1] = result
            self.state = "win-review" if self.windows.pending else "applied"
            self.show(result)
            if self.windows.pending:
                self.show(self.windows.prompt())
        else:
            if arg.lower() == "undo":
                self.clear()
                self.goal, self.state = "win undo", "planned"
                self.steps = [Step("win-preview", "undo")]
            else:
                self.start("win " + arg)
            self.run()

    def command(self, text, memory=None):
        if observed := observation(text):
            text = "/win " + observed
        cmd, _, arg = text.strip().partition(" ")
        cmd, arg = cmd.casefold(), arg.strip()
        if cmd not in ("/win", "/task", "/plan", "/step", "/run", "/resume", "/tasks",
                       "/cancel", "/save-task", "/restore-task", "/apply", "/undo", "/recovery"):
            return False
        if arg and cmd not in ("/win", "/task", "/plan", "/save-task", "/restore-task"):
            raise ToolError(f"{cmd} takes no arguments.")
        try:
            if cmd == "/win":
                self._windows(arg)
            elif cmd in ("/task", "/plan"):
                self.start(arg)
                if cmd == "/task":
                    self.run()
            elif cmd in ("/run", "/resume", "/step"):
                self.run(one=cmd == "/step")
            elif cmd == "/tasks":
                self.show(self.status())
            elif cmd == "/recovery":
                self.show("\n".join([f"Task {self.state}. Automatic recoveries: {len(self.recoveries)}",
                                     *self.recoveries.values(), self.error]).rstrip())
            elif cmd == "/cancel":
                self.clear()
                self.show("Task cleared. Applied files unchanged.")
            elif cmd == "/save-task":
                self._save(memory, arg)
            elif cmd == "/restore-task":
                if not memory or not arg:
                    raise ToolError("Use /restore-task NAME with project memory enabled.")
                self.start(memory.task_goal(arg))
                self.show("Replanned from the saved goal. Review the plan before /run.")
            elif cmd == "/apply":
                if self.state != "review":
                    raise ToolError("No verified patch. Use /task replace or /task edit first.")
                try:
                    self.patch.install(self.workspace)
                except ERRORS as exc:
                    self.state = "stopped"
                    self.error = f"Apply failed: {exc}. Inspect the target and start a fresh preview."
                    raise ToolError(self.error) from exc
                self.undo, self.patch = self.patch, None
                self.state = "applied"
                self.show(f"Applied and verified {self.undo.name}. Use /undo in this session.")
            elif cmd == "/undo":
                if not self.undo:
                    raise ToolError("No applied edit in this session.")
                try:
                    self.undo.install(self.workspace, undo=True)
                except ERRORS as exc:
                    self.error = f"Undo failed: {exc}. Inspect the target before trying again."
                    raise ToolError(self.error) from exc
                self.show(f"Restored and verified {self.undo.name}.")
                self.undo = None
                self.clear()
        except KeyboardInterrupt:
            self.show("Interrupted. Use /tasks to check progress.")
        except ERRORS as exc:
            raise ToolError(printable(str(exc))) from exc
        return True
