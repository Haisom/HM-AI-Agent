"""Exercise offline project inspection and the live CLI with a real model."""
import io
import os
import sys
from contextlib import contextmanager, redirect_stdout
from unittest.mock import patch

from scripts.check_chat import only_loopback, check_sockets
from src.application.chat import Conversation
from src.domain.web import WebExcerpt
from src.infrastructure.ai.local import CONTEXT, inference
from src.infrastructure.tools.workspace import DEFAULT_ROOT
from src.interfaces.cli.chat import chat


def verify(size):
    observed = []
    output = io.StringIO()
    inputs = iter([
        "/status", "/project", "/read ../AGENTS.md", "/unknown action",
        "/read pyproject.toml 5:7",
        "What is the exact name field in the excerpt? Reply with just its value.",
        "/status", "/reset", "Read file src/infrastructure/ai/local.py 12:15",
        "Which number is assigned to CONTEXT? Reply with only the number.",
        "/status", "/reset", "/win system",
        "What Windows build number is in the evidence? Reply with only the number.",
        "/win awake 1 display", "/win cancel", "/status", "/exit",
    ])

    @contextmanager
    def monitor(model_size):
        with inference(model_size) as (model, proc):
            observed.append(proc)
            check_sockets(proc.pid, model.port)
            yield model, proc
            # A synthetic source exercises the model without enabling network access.
            excerpt = WebExcerpt("https://example.org/build", "2026-01-01T00:00:00+00:00",
                                 "0"*64, "The build number is 83641.", False)
            turn = Conversation(model, CONTEXT, limit=64).send(
                "Which build number is in the excerpt?", lambda _: None, evidence=excerpt)
            if "83641" not in turn.answer:
                raise RuntimeError("Local model missed the synthetic web evidence.")
            print("PASS local answer from synthetic web evidence")
            check_sockets(proc.pid, model.port)

    with patch("src.interfaces.cli.chat.inference", monitor), \
            patch("builtins.input", side_effect=inputs), redirect_stdout(output):
        chat(size, enabled=False)
    text = output.getvalue()
    print(text, flush=True)
    if len(observed) != 1 or observed[0].poll() is None:
        raise RuntimeError("Unexpected server lifetime")
    if (text.count(f"PID {observed[0].pid} |") != 4 or text.count("Local tool error:") != 2
            or text.count("retained turns 1") != 3 or text.count("[Local evidence:") != 3
            or "Preview only. Use chat" not in text or "No pending Windows change" not in text):
        raise RuntimeError("Unexpected CLI routing or history")
    answers = [part.splitlines()[0] for part in text.split("hAIsom> ")[1:]]
    if (len(answers) != 3 or "haisom" not in answers[0].lower() or "2048" not in answers[1]
            or str(sys.getwindowsversion().build) not in answers[2]):
        raise RuntimeError(f"Check model answers against {DEFAULT_ROOT}")
    print("PASS", size, "project, rejection, three grounded answers, Windows preview, reset and cleanup", flush=True)


if __name__ == "__main__":
    sys.addaudithook(only_loopback)
    os.environ.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                      NO_PROXY="", HF_HUB_OFFLINE="1")
    for model_size in sys.argv[1:] or ["3"]:
        verify(model_size)
