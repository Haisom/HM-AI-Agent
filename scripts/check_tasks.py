"""Live Phase 5 test against temporary files, with no outside endpoints."""
import io
import os
import sys
import tempfile
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from scripts.check_chat import check_sockets, only_loopback
from src.infrastructure.ai.local import inference
from src.infrastructure.persistence import notebook
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import chat, memory_for


def verify(size):
    start = perf_counter()
    with tempfile.TemporaryDirectory(prefix="haisom_tasks_", dir=DEFAULT_ROOT) as tmp:
        base = Path(tmp)
        root = base / "trial"
        root.mkdir()
        source = root / "engine.py"
        original = b"class LanternEngine:\r\n    level = 42\r\n"
        source.write_bytes(original)
        workspace = Workspace(root)
        log = io.StringIO()
        processes = []

        def require(ok, message):
            if not ok:
                raise RuntimeError(message + "\n" + log.getvalue()[-2200:])

        @contextmanager
        def monitor(model_size):
            with inference(model_size) as (model, proc):
                processes.append(proc)
                check_sockets(proc.pid, model.port)
                yield model, proc
                check_sockets(proc.pid, model.port)

        def commands():
            yield "/status"
            yield "/task Which source defines the class LanternEngine?"
            response = log.getvalue().partition("Model interpretation")[2]
            require("engine.py" in response and "Completed" in response, "Ungrounded answer")
            yield "/plan verifique engine.py"
            yield "/run"
            yield '/task edit engine.py: Change the value of level from 42 to 73. and expect "level = 73"'
            require(source.read_bytes() == original and "Verified preview only." in log.getvalue(),
                    "Missing isolated preview")
            yield "/apply"
            require(source.read_bytes() == original.replace(b"42", b"73"), "Incorrect edit")
            yield "/undo"
            require(source.read_bytes() == original, "Undo failed")
            yield '/task replace "42" with "73" in engine.py and expect "level = 81"'
            require(source.read_bytes() == original and "expected-text failed" in log.getvalue(),
                    "Missed unmet expectation")
            yield '/task replace "42" with "(" in engine.py'
            yield "/apply"
            require(source.read_bytes() == original and "python-compile failed" in log.getvalue()
                    and "No verified patch" in log.getvalue(), "Failed patch was not rejected")
            yield "/cancel"
            yield "/remember example = zinnia"
            yield "/remember --private example = garden"
            yield "Forget everything you remembered"
            yield "FORGET PROJECT 1"
            yield "/status"
            yield "/exit"

        with patch.object(notebook, "DIRECTORY", base / ".local" / "memory"), \
                patch("src.interfaces.cli.chat.inference", monitor), \
                patch("builtins.input", side_effect=commands()), redirect_stdout(log):
            chat(size, workspace)
            memory = memory_for(workspace)
            require(memory.public.inventory()[0] == 0 and memory.private.inventory()[0] == 1,
                    "Unexpected memory scope")
        require(len(processes) == 1 and processes[0].poll() is not None, "Server lifetime")
        output = log.getvalue()
        require(output.count(f"PID {processes[0].pid} |") == 2 and output.count("Local tool error:") == 3
                and "PASS python-compile engine.py" in output, "Unexpected CLI path")
        print(output)
        print("PASS", size, "live planning, source answer, edit, undo, rejection, scoped clear,"
              " loopback and shutdown", round(perf_counter()-start, 1), "s", flush=True)


if __name__ == "__main__":
    sys.addaudithook(only_loopback)
    os.environ.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                      NO_PROXY="", HF_HUB_OFFLINE="1")
    for model_size in sys.argv[1:] or ["3"]:
        verify(model_size)
