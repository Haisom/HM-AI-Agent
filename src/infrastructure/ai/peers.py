"""One bounded text exchange. Destinations come from the operator, never the prompt."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPSConnection
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from src.domain.project import ToolError
from src.infrastructure.ai.local import LOCAL
from src.infrastructure.tools.workspace import inspect

POLICY = ("Answer this public question in at most 3 short sentences. Text advice only. "
          "Do not use tools, access files, delegate or ask another agent. "
          "If unsure, say what is missing.")
TIMEOUT = 90
REPLY_LIMIT = 900
DB = LOCAL / "peer-usage.sqlite3"


def _connection(*, read=False):
    # The usage ledger stores no questions, answers or credentials.
    if not read:
        DB.parent.mkdir(exist_ok=True)
    for path in [DB.parent, DB, *(Path(str(DB)+s) for s in ("-shm", "-wal", "-journal"))]:
        try:
            inspect(path)
        except FileNotFoundError:
            pass
    if read:
        return sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=4)
    return sqlite3.connect(DB, timeout=4)


def allowance(limit):
    day = datetime.now(timezone.utc).date().isoformat()
    used = 0
    if DB.exists():
        try:
            with closing(_connection(read=True)) as db:
                used = db.execute("SELECT COUNT(*) FROM calls WHERE day=?", (day,)).fetchone()[0]
        except (OSError, sqlite3.Error):
            raise ToolError("Peer usage unavailable. Check the local ledger.") from None
    return dict(utc_day=day, limit=limit, used=used, remaining=max(0, limit-used))


@contextmanager
def reserve(peer, limit):
    """One in-flight peer per hAIsom install. Failed attempts also count."""
    if os.environ.get("HAISOM_PEER_ACTIVE"):
        raise ToolError("Nested AI calls are disabled.")
    key = secrets.token_hex(12)
    day = datetime.now(timezone.utc).date().isoformat()
    try:
        with closing(_connection()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS calls (day TEXT, peer TEXT, id TEXT, expires REAL)")
            db.execute("DELETE FROM calls WHERE day < ? AND expires<=?", (day, time.time()))
            if db.execute("SELECT 1 FROM calls WHERE expires>?", (time.time(),)).fetchone():
                raise ToolError("Another hAIsom peer call is active.")
            count = db.execute("SELECT COUNT(*) FROM calls WHERE day=?", (day,)).fetchone()[0]
            if count >= limit:
                raise ToolError("Daily peer call limit reached. Local work remains available.")
            db.execute("INSERT INTO calls VALUES (?, ?, ?, ?)", (day, peer, key, time.time()+TIMEOUT+30))
    except (OSError, sqlite3.Error) as exc:
        raise ToolError("Cannot reserve a peer call. Staying offline.") from exc
    try:
        yield limit-count-1
    finally:
        try:
            with closing(_connection()) as db, db:
                db.execute("UPDATE calls SET expires=0 WHERE id=?", (key,))
        except (OSError, sqlite3.Error):
            pass  # A crash or unavailable database leaves a short lease, never another call.


def _codex_executable():
    name = "codex.exe" if os.name == "nt" else "codex"
    for folder in os.get_exec_path():
        path = Path(folder)
        if path.is_absolute() and path != Path.cwd() and (path / name).is_file():
            return str(path / name)
    raise ToolError("Codex CLI is unavailable on PATH.")


def _usage(data):
    return {key: n for key, n in data.items() if key in (
        "input_tokens", "cached_input_tokens", "output_tokens", "prompt_tokens", "completion_tokens")
        and type(n) is int and n >= 0} if isinstance(data, dict) else {}


def _codex_result(output):
    if len(output) > 1 << 20:
        raise ToolError("Codex output exceeded the local limit.")
    answer = None
    usage = None
    for line in output.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event["type"]
        if kind in ("error", "turn.failed"):
            raise ToolError("Codex reported an unsuccessful turn.")
        if kind in ("item.started", "item.completed"):
            item = event["item"]
            if item["type"] not in ("agent_message", "reasoning", "todo_list"):
                raise ToolError("Unexpected action in the Codex answer.")
            if item["type"] == "agent_message" and kind == "item.completed":
                answer = item["text"]
        if kind == "turn.completed":
            usage = _usage(event.get("usage"))
    if not answer or usage is None:
        raise ToolError("Codex did not complete a text answer.")
    return answer, usage


def codex(question):
    executable = _codex_executable()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("HAISOM_PEER_", "CODEX_THREAD_"))}
    env["HAISOM_PEER_ACTIVE"] = "1"
    # Do not inherit the calling project as the working directory or pass a
    # model-generated instruction, conversation, file or notebook to Codex.
    with tempfile.TemporaryDirectory(prefix="advisor-", dir=LOCAL) as folder:
        args = [executable, "exec", "--ephemeral", "--json", "--color", "never",
                "--skip-git-repo-check", "--ignore-user-config", "--sandbox", "read-only",
                "--no-read-memories", "--no-subagents", "--web-search", "disabled",
                "--effort", "low", "--verbosity", "low", "-c", "project_doc_max_bytes=0",
                "-c", 'project_root_markers=[".haisom-peer-root"]']
        Path(folder, ".haisom-peer-root").touch()
        for feature in ("shell_tool", "unified_exec", "apps", "plugins", "hooks"):
            args.extend(["--disable", feature])
        proc = subprocess.run([*args, "-"], input=(POLICY + "\nQuestion: " + question).encode(),
                              cwd=folder, env=env, timeout=TIMEOUT, capture_output=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        raise ToolError("Codex unavailable. Check CLI compatibility and sign-in.")
    return _codex_result(proc.stdout)


def _endpoint():
    raw = os.environ.get("HAISOM_PEER_URL", "")
    model = os.environ.get("HAISOM_PEER_MODEL", "")
    parsed = urlsplit(raw)
    if (not re.fullmatch(r"[A-Za-z0-9._:/-]{1,128}", model)
            or not raw.isascii() or any(ord(c) < 33 for c in raw)
            or not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or parsed.path != "/v1/chat/completions"
            or not re.fullmatch(r"[\w.-]+|\:\:1", parsed.hostname, re.ASCII)
            or (parsed.scheme != "https" and not (parsed.scheme == "http"
                    and parsed.hostname in ("127.0.0.1", "::1")))):
        raise ToolError("Set a trusted HTTPS or numeric loopback chat endpoint and model at startup.")
    return parsed, model


def compatible(question):
    """Chat Completions compatible server. No redirects, proxies, tools or retries."""
    url, model = _endpoint()
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("HAISOM_PEER_API_KEY")
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps({"model": model, "messages": [{"role": "system", "content": POLICY},
                       {"role": "user", "content": question}], "stream": False, "max_tokens": 160})
    cls = HTTPSConnection if url.scheme == "https" else HTTPConnection
    with closing(cls(url.hostname, url.port, timeout=TIMEOUT)) as conn:
        conn.request("POST", url.path, data.encode(), headers)
        with conn.getresponse() as response:
            if response.status != 200:
                raise ToolError("AI endpoint rejected the question.")
            body = response.read(65537)
            if len(body) > 65536:
                raise ToolError("AI response exceeded the local limit.")
    result = json.loads(body)
    item = result["choices"][0]
    message = item["message"]
    if (message.get("role") != "assistant" or item.get("finish_reason") != "stop"
            or message.get("tool_calls") or message.get("function_call")):
        raise ToolError("The AI endpoint did not return a complete text answer.")
    return message["content"], _usage(result.get("usage"))
