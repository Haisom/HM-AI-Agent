"""Real Windows recovery drill. Only disposable files and this test's own server."""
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
from src.interfaces.cli.chat import chat


def verify(size):
    started = perf_counter()
    output = io.StringIO()
    processes = []
    corrections = []
    with tempfile.TemporaryDirectory(prefix="haisom_recovery_", dir=DEFAULT_ROOT) as tmp:
        root = Path(tmp) / "trial"
        (root / "src").mkdir(parents=True)
        engine = root / "src" / "engine.py"
        original = b"level = 42\r\n"
        updated = b"level = 73\r\n"
        engine.write_bytes(original)
        damaged = root / "example.py"
        damaged.write_bytes(b"class Board\n    def move(self)\n        return 7\n")
        model_case = root / "settings.py"
        model_case.write_bytes(b"speed = = 27\n")

        def require(condition, label):
            if not condition:
                raise RuntimeError(label + "\n" + output.getvalue()[-2800:])

        @contextmanager
        def monitor(requested):
            require(all(p.poll() is not None for p in processes), "Overlapping models")
            with inference(requested) as (model, proc):
                processes.append(proc)
                check_sockets(proc.pid, model.port)
                real = model.structured

                def generate(instruction, text, schema, limit):
                    if "settings.py" in text:
                        return real(instruction, text, schema, limit)
                    corrections.append(text)
                    if len(corrections) == 1:
                        # Force one syntax error. The verified replacement must come from Qwen.
                        return {"old": "42", "new": "("}
                    if len(corrections) == 2 and size == "3":
                        # This handle belongs to the disposable server we just launched.
                        proc.kill()
                        proc.wait()
                        raise ConnectionResetError("Simulated loss during correction")
                    return real(instruction, text, schema, limit)

                with patch.object(model, "structured", generate):
                    yield model, proc
                if proc.poll() is None:
                    check_sockets(proc.pid, model.port)

        def commands():
            yield "/status"
            yield "/task calc 8*7 then check engine.py"
            require("PASS python-compile src/engine.py" in output.getvalue(), "Missing path recovery")
            yield "/task repair example.py"
            yield "/apply"
            require(damaged.read_bytes() == b"class Board:\n    def move(self):\n        return 7\n",
                    "Multi-error repair failed")
            yield "/undo"
            yield '/task edit src/engine.py: Change the value of level from 42 to 73. and expect "level = 73"'
            yield "/recovery"
            require(engine.read_bytes() == original and "PASS python-compile + expected-text" in output.getvalue(),
                    "Corrected edit failed checks")
            require("python-compile failed" in corrections[-1], "Missing diagnostic")
            yield "/apply"
            require(engine.read_bytes() == updated, "Model did not produce the exact repair")
            yield "/undo"
            require(engine.read_bytes() == original, "Edit undo")
            yield "/task repair settings.py"
            yield "/apply"
            require(model_case.read_bytes() == b"speed = 27\n", "Model failed line repair")
            yield "/undo"
            require(model_case.read_bytes() == b"speed = = 27\n", "Repair undo")
            yield "/plan check settings.py"
            yield "/save-task trial"
            yield "/reset"
            yield "/restore-task trial"
            yield "/cancel"
            yield "/status"
            yield "/exit"

        with patch.object(notebook, "DIRECTORY", Path(tmp) / ".local" / "memory"), \
                patch("src.interfaces.cli.chat.inference", monitor), \
                patch("builtins.input", side_effect=commands()), redirect_stdout(output):
            chat(size, Workspace(root))
        transcript = output.getvalue()
        require(len(processes) == (2 if size == "3" else 1) and all(p.poll() is not None for p in processes),
                "Unexpected model lifetime")
        require("Local tool error" not in transcript and "Replanned" in transcript
                and "model correction on line" in transcript and transcript.count("Restored and verified") == 3,
                "Unexpected recovery path")
        print(transcript)
        print("PASS", size, "real correction, line repair, verified undo, checkpoints, loopback and shutdown.",
              "Server replacements", len(processes)-1, "seconds", round(perf_counter()-started, 1), flush=True)


if __name__ == "__main__":
    sys.addaudithook(only_loopback)
    os.environ.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                      NO_PROXY="", HF_HUB_OFFLINE="1")
    for model_size in sys.argv[1:] or ["3"]:
        verify(model_size)
