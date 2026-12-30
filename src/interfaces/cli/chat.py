"""Interactive terminal front end. Only explicit memory commands persist data."""
import sys
from contextlib import closing
from http.client import HTTPException
from time import perf_counter

from src.agents.orchestrator.tasks import HELP as TASK_HELP, Tasks
from src.application.chat import Conversation
from src.application.collaboration import Coordinator
from src.application.memory import HELP as MEMORY_HELP, Memory, clear_request
from src.application.tools import HELP as TOOL_HELP, LocalTools, parse, printable
from src.application.windows import WindowsControls, observation
from src.domain.project import ToolError
from src.domain.web import WebExcerpt
from src.infrastructure.ai.local import CONTEXT, inference
from src.infrastructure.ai.session import supervised
from src.infrastructure.persistence.notebook import SQLiteNotebook
from src.infrastructure.tools.workspace import Workspace
from src.interfaces.cli.recomp import handle as recomp
from src.application.rea import handle as rea

HELP = """Enter a message or use these commands
  /paste    Enter multiple lines, then /end on its own line
  /status   Show the model, process and retained turns
  /reset    Clear chat, task and undo history. Keep saved memories
  /explain path [N:M]  Ask the model to explain a file excerpt
  /fetch URL  Preview a public HTTPS read. Approval requires --online
  /collaborate QUESTION  Local first, optional peer for public questions
  /help     List commands
  /exit     Close the chat and unload the model
""" + TOOL_HELP + "\n" + TASK_HELP


def memory_for(workspace):
    return Memory(workspace, SQLiteNotebook(workspace), SQLiteNotebook(workspace, private=True))


def _paste():
    print("Paste text now. Finish with /end on a line by itself.")
    lines = []
    while (line := input()) != "/end":
        lines.append(line)
    return "\n".join(lines)


def _emit(chunk):
    print(printable(chunk), end="", flush=True)


def _source(result):
    if isinstance(result, WebExcerpt):
        print(f"[{result.citation}]")
        return
    print(f"[Local evidence: {result.splitlines()[0][:180]}]")
    if len(result) > 1400:
        print("[Using the beginning of the result. Use /read with a line range to focus.]")


def ask_once(size, workspace, text, *, enabled=True):
    if rea(workspace, text) or recomp(workspace, text):
        return
    if text.strip().casefold().partition(" ")[0] == "/win" or observation(text):
        Tasks(LocalTools(workspace)).command(text)
        return
    memory = memory_for(workspace) if enabled else None
    if not memory and clear_request(text):
        raise ToolError("Memory is disabled. Nothing deleted.")
    saved = memory.command(text) if memory else None
    if saved:
        print(printable(saved.text))
        return
    request = parse(text)
    if request is None:
        result = memory.suggest(text) if memory else ""
        if not result:
            with supervised(size, inference) as model:
                reply = model(text)
                print(printable(reply["choices"][0]["message"]["content"]))
            return
        print(printable(result[:1400]))
    else:
        result = LocalTools(workspace).execute(request)
        if request.name != "explain":
            print(result)
            return
        text = "Explain this file excerpt."
    _source(result)
    with supervised(size, inference) as model:
        Conversation(model, CONTEXT).send(text, _emit, evidence=result)
        print()


def chat(size, workspace=None, *, enabled=True, coordinator=None, online=False):
    coordinator = coordinator or Coordinator(size=size)
    if online and coordinator.peer != "offline":
        raise ToolError("Online reads require an offline AI peer.")
    workspace = workspace or Workspace()
    tools = LocalTools(workspace)
    memory = memory_for(workspace) if enabled else None
    evidence = ""
    start = perf_counter()
    print(f"Loading Qwen2.5-Coder {size}B locally. This may take a few minutes.", flush=True)
    with supervised(size, inference) as model, closing(WindowsControls(
            interactive=sys.stdin.isatty() and sys.stdout.isatty())) as windows:
        session = Conversation(model, CONTEXT)
        tasks = Tasks(tools, model, windows=windows)
        mode = "Local chat. Each /fetch requires approval" if online else "Offline chat"
        print(f"Ready in {perf_counter() - start:.1f}s. {mode}. No transcript saved.")
        if coordinator.peer != "offline":
            print(f"Only /collaborate can forward a public question to {coordinator.peer}. "
                  f"Daily call limit {coordinator.limit}.")
        print("Project memory enabled. Use /remember to save a note." if memory
              else "Project memory disabled.")
        print(f"Project: {workspace.root} | Edits require /apply. Reverse the last with /undo.")
        print("Try /task review project, /win help for Windows, /help for commands or /exit to quit.")
        while True:
            text = input("\nYou> ")
            command = text.strip().lower()
            if command in ("/exit", "/quit"):
                return
            if command == "/help":
                print(HELP + ("\n" + MEMORY_HELP if memory else ""))
                continue
            if command == "/reset":
                session.reset()
                coordinator.clear()
                evidence = ""
                tools = LocalTools(workspace)
                windows.close()
                tasks = Tasks(tools, model, windows=windows)
                print("Chat cleared. Saved notes unchanged. Model still loaded. Task and undo cleared.")
                continue
            if command == "/status":
                proc = model.process
                pid = proc.pid if proc.poll() is None else "offline"
                print(f"{size}B | PID {pid} | retained turns {session.turns} | "
                      f"{session.context} context tokens | {session.limit} reply tokens")
                continue
            pasted = command == "/paste"
            if pasted:
                text, evidence = _paste(), ""
            if not text.strip():
                continue
            try:
                if memory and memory.changed():
                    session.reset()
                    evidence = ""
                    print("[Memory changed. Cleared earlier chat context.]")
                if not pasted:
                    if command.partition(" ")[0] == "/fetch":
                        from src.interfaces.cli.web import run
                        evidence = run(text.strip().partition(" ")[2].strip(), online)
                        print("[Ask a follow-up about this web excerpt or use /reset to clear it.]")
                        continue
                    if result := coordinator.handle(text, model):
                        print(result)
                        evidence = result
                        continue
                    if result := rea(workspace, text) or recomp(workspace, text):
                        evidence = "" if command in ("/recomp help", "/rea help", "/rea") else result
                        if evidence:
                            print("[Ask a follow-up about this report or use another command.]")
                        continue
                    if tasks.command(text, memory):
                        evidence = tasks.evidence() if tasks.state == "completed" else ""
                        if command in ("/apply", "/undo"):
                            session.reset()
                        continue
                    if not memory and clear_request(text):
                        raise ToolError("Memory is disabled. Nothing deleted.")
                    saved = memory.command(text, confirm=input) if memory else None
                    if saved:
                        print(printable(saved.text))
                        evidence = saved.evidence
                        if saved.invalidate:
                            session.reset()
                            memory.changed()
                            print("[Cleared earlier chat context.]")
                        continue
                    request = parse(text)
                    if request:
                        result = tools.execute(request)
                        if request.name in ("time", "date"):
                            print(result)
                            continue
                        evidence = result
                        if request.name != "explain":
                            print(result)
                            print("[Ask a follow-up about this result or use another command.]")
                            continue
                        text = "Explain this file excerpt."
                    elif memory and not evidence:
                        evidence = memory.suggest(text)
                        if evidence:
                            print(printable(evidence[:1400]))
            except ToolError as exc:
                evidence = ""
                print(f"Local tool error: {exc}")
                continue
            if evidence:
                _source(evidence)
            print("hAIsom> ", end="", flush=True)
            try:
                turn = session.send(text, _emit, evidence=evidence)
                evidence = ""
            except (OSError, HTTPException, ValueError, RuntimeError) as exc:
                print(f"\n{exc} History unchanged.")
                continue
            print()
            if turn.dropped:
                print(f"[Context limit reached. Oldest turns omitted: {turn.dropped}.]")
            if turn.truncated:
                print("[Reply limit reached. Ask me to continue.]")
