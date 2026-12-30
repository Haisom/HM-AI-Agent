"""Exercise a real Windows chat locally. No site packages or external probes."""
import os
import subprocess
import sys
import time
from pathlib import Path

from src.application.chat import Conversation
from src.infrastructure.ai.local import CONTEXT, HOST, inference


def only_loopback(event, args):
    if event == "socket.getaddrinfo" and args[0] != HOST:
        raise PermissionError("Unexpected host lookup")
    if event in ("socket.connect", "socket.bind", "socket.sendto") and args[-1][0] != HOST:
        raise PermissionError("Unexpected non-loopback socket")


def check_sockets(pid, port):
    """Observe the runtime's endpoints without exposing unrelated socket data."""
    exe = Path(os.environ["SystemRoot"]) / "System32/netstat.exe"
    output = subprocess.check_output([str(exe), "-ano"])
    found = False
    for line in output.decode("ascii", errors="replace").splitlines():
        fields = line.split()
        if not fields or fields[-1] != str(pid) or fields[0] not in ("TCP", "UDP"):
            continue
        if (fields[0] != "TCP" or fields[1] != f"{HOST}:{port}" or
                not (fields[2].startswith(HOST + ":") or fields[2] == "0.0.0.0:0")):
            raise RuntimeError("Unexpected server socket")
        found = True
    if not found:
        raise RuntimeError("Missing loopback listener")


def verify(size):
    started = time.perf_counter()
    with inference(size) as (model, proc):
        session = Conversation(model, CONTEXT, limit=32)
        print(size, "ready", round(time.perf_counter()-started, 2), "PID", proc.pid, flush=True)
        check_sockets(proc.pid, model.port)

        def send(text):
            chunks = []
            start = time.perf_counter()

            def receive(chunk):
                if not chunks:
                    check_sockets(proc.pid, model.port)
                chunks.append(chunk)

            turn = session.send(text, receive)
            if proc.poll() is not None or "".join(chunks) != turn.answer:
                raise RuntimeError("Model exited or stream mismatch")
            print("PID", proc.pid, "turn", session.turns, "prompt", turn.prompt_tokens,
                  "seconds", round(time.perf_counter()-start, 2), repr(turn.answer), flush=True)
            return turn

        send("Remember my project name is Sol Azul. Reply only OK.")
        time.sleep(5)
        try:
            send(" test" * (CONTEXT + 100))
        except ValueError as exc:
            if "too long" not in str(exc) or session.turns != 1:
                raise
        else:
            raise RuntimeError("Oversized input was accepted")
        recall = send("What is my project name? Reply with the name only.")
        if "sol azul" not in recall.answer.casefold() or session.turns != 2:
            raise RuntimeError("Recall check failed")
        session.reset()
        if session.turns:
            raise RuntimeError("History was not cleared")
        send("Reply only OK.")
        if size == "3":
            # Force a rollover cheaply using the real tokenizer and a small budget.
            session = Conversation(model, context=122, limit=32)
            send("Remember this project name: Sol Azul. Reply only OK.")
            send("Remember this task code: EMBER-52. Reply only OK.")
            last = send("What is my task code? Reply with the code only.")
            if last.dropped != 1 or session.turns != 2 or "EMBER-52" not in last.answer:
                raise RuntimeError("Context rollover failed")
            print("PASS 3 oldest pair evicted, latest task recalled", flush=True)
        check_sockets(proc.pid, model.port)
    if proc.poll() is None:
        raise RuntimeError("Model was not unloaded")
    print("PASS", size, "loopback, recall, oversize recovery, reset, shutdown", flush=True)


if __name__ == "__main__":
    sys.addaudithook(only_loopback)
    os.environ.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                      NO_PROXY="", HF_HUB_OFFLINE="1")
    for size in sys.argv[1:] or ["3"]:
        verify(size)
