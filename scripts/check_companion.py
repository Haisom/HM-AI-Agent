"""Exercise two independent CLI processes on loopback with disposable certificates."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from src.infrastructure.ai import lan
from src.infrastructure.tools.workspace import DEFAULT_ROOT


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def run():
    lan.LOCAL.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="companion-check-", dir=lan.LOCAL) as tmp:
        root = Path(tmp)
        shutil.copyfile(DEFAULT_ROOT / "main.py", root / "main.py")
        shutil.copytree(DEFAULT_ROOT / "src", root / "src", ignore=shutil.ignore_patterns("__pycache__"))
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HAISOM_PEER_")}
        cmd = [sys.executable, "-S", "-B", "-u", "main.py", "--lan"]
        options = dict(cwd=root, env=env, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        def cli(*args, denied=False):
            p = subprocess.run(cmd + list(args), **options, capture_output=True, timeout=60)
            check(p.returncode == int(denied), f"Unexpected CLI outcome for {args[0]}: {p.stderr[:180]}")
            return p.stdout.strip()

        def make(name):
            result = cli("init", name)
            fp = re.search(r"SHA-256 ([a-f0-9]{64})", result)
            check(fp, "Missing identity")
            return str(root / ".local" / "lan" / name / "device.crt"), fp[1]

        pc, phone = make("desktop"), make("tablet")
        cli("pair", "desktop", "tablet", *phone, "--allow", "status")
        cli("pair", "tablet", "desktop", *pc, "--allow", "display")
        cli("publish", "desktop", "tablet", "Fixture ready", "--ttl", "300")
        print("PASS two distinct profiles, certificate pairing and scoped status", flush=True)

        with subprocess.Popen(cmd+["serve", "desktop", "--port", "0", "--seconds", "240"],
                              **options, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
            try:
                ready = Queue()
                threading.Thread(target=lambda: ready.put(server.stdout.readline()), daemon=True).start()
                try:
                    line = ready.get(timeout=45)
                except Empty:
                    raise RuntimeError("No gateway announcement") from None
                match = re.search(r"127\.0\.0\.1:(\d+)", line)
                check(match, "Gateway did not bind to loopback")
                target = ["tablet", "desktop", "127.0.0.1", "--port", match[1]]
                state = json.loads(cli("status", *target))
                check(state["update"] == "Fixture ready", "Published status mismatch")
                print("PASS authenticated companion request and gateway reply", flush=True)
                cli("send", "desktop", "tablet", "Synthetic build complete", "--ttl", "300")
                received = cli("sync", *target)
                check("[desktop] Synthetic build complete" in received and "displayed" in received,
                      "Missing display")
                check(cli("sync", *target) == "empty", "Message appeared twice")
                rows = json.loads(cli("outbox", "desktop"))
                check(len(rows) == 1 and rows[0]["state"] == "acknowledged", "Receipt unavailable")
                print("PASS PC request, companion display and acknowledgement", flush=True)
                cli("revoke", "desktop", "tablet")
                cli("status", *target, denied=True)
                check(server.poll() is None, "Revocation test lost the gateway")
                print("PASS revoked device denied while gateway stays up", flush=True)
            finally:
                if server.poll() is None:
                    server.terminate()
                server.wait(timeout=15)
    print("PASS test processes closed, identities and temporary files removed")


if __name__ == "__main__":
    run()
