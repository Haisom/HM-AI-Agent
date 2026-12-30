"""Live offline memory test with temporary projects and an isolated SQLite directory."""
import io
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.check_chat import check_sockets, only_loopback
from src.infrastructure.ai.local import inference
from src.infrastructure.persistence import notebook
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import chat


# Exercise the real CLI in fresh interpreters without touching any user's notebook.
CHILD = """
import os, runpy, sys
from pathlib import Path
from src.infrastructure.persistence import notebook
notebook.DIRECTORY = Path(sys.argv.pop(1))
def guard(event, args):
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system"):
        raise AssertionError(event)
sys.addaudithook(guard)
runpy.run_path("main.py", run_name="__main__")
"""


def tool(root, directory, command, *, code=0, flags=()):
    result = subprocess.run([sys.executable, "-B", "-S", "-c", CHILD, str(directory),
                             "--root", str(root), *flags, "--tool", command],
                            cwd=DEFAULT_ROOT, capture_output=True, timeout=30,
                            encoding="utf-8")
    if result.returncode != code:
        raise RuntimeError(f"Unexpected exit {result.returncode}: {result.stderr}")
    return result.stdout + result.stderr


def verify(size):
    with tempfile.TemporaryDirectory(prefix="haisom_check_", dir=DEFAULT_ROOT) as tmp:
        base = Path(tmp)
        root = base / "demo"
        root.mkdir()
        directory = base / ".local" / "memory"
        (root / "guide.md").write_text("Release checklist\nLaunch beacon is SOLAR-681.\n",
                                       encoding="utf-8")
        tool(root, directory, "remember orchard code = CITRUS-731")
        tool(root, directory, "remember --private orchard code = PRIVATE-547")
        tool(root, directory, "learn guide.md 2:2")
        observed = []

        @contextmanager
        def monitor(model_size):
            with inference(model_size) as (model, proc):
                observed.append(proc)
                check_sockets(proc.pid, model.port)
                yield model, proc
                check_sockets(proc.pid, model.port)

        lines = ["/status", "What is the orchard code? Reply with the code only.",
                 "/reset", "What is the launch beacon? Reply with the code only.",
                 "/remember orchard code = PEACH-624",
                 "What is the orchard code? Reply with the code only.",
                 "/forget orchard code", "/recall orchard", "/status", "/exit"]
        output = io.StringIO()
        with patch.object(notebook, "DIRECTORY", directory), \
                patch("src.interfaces.cli.chat.inference", monitor), \
                patch("builtins.input", side_effect=lines), redirect_stdout(output):
            chat(size, Workspace(root))
        text = output.getvalue()
        print(text, flush=True)
        answers = [part.split("[", 1)[0].strip() for part in text.split("hAIsom> ")[1:]]
        expected = ["CITRUS-731", "SOLAR-681", "PEACH-624"]
        if len(answers) != 3 or not all(code in answer for code, answer in zip(expected, answers)):
            raise RuntimeError("Check model answers against the saved notes")
        if "PRIVATE-547" in text or "guide.md:2-2" not in text or "No matching memories" not in text:
            raise RuntimeError("Private scope, source or deletion check failed")
        if len(observed) != 1 or observed[0].poll() is None:
            raise RuntimeError("Unexpected local model lifetime")
        if "No matching" not in tool(root, directory, "recall orchard"):
            raise RuntimeError("Deletion did not survive a fresh process")
        if "PRIVATE-547" not in tool(root, directory, "recall --private orchard"):
            raise RuntimeError("Private record was changed")
        print("PASS", size, "restart, note, file, correction, forget, private isolation, shutdown")


if __name__ == "__main__":
    sys.addaudithook(only_loopback)
    os.environ.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                      NO_PROXY="", HF_HUB_OFFLINE="1")
    for model_size in sys.argv[1:] or ["3"]:
        verify(model_size)
