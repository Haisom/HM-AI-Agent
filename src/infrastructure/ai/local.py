"""CPU inference via a private llama.cpp process on IPv4 loopback."""
import http.client
import json
import os
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

LOCAL = Path(__file__).resolve().parents[3] / ".local"
MODELS = ("1.5", "3", "7")
HOST = "127.0.0.1"
CONTEXT = 2048


class LocalModel:
    def __init__(self, port, key):
        self.port = port
        self._headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    @contextmanager
    def _open(self, path, body=None, timeout=300):
        conn = http.client.HTTPConnection(HOST, self.port, timeout=timeout)
        try:
            conn.request("GET" if body is None else "POST", path,
                         None if body is None else json.dumps(body), self._headers)
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Local server returned HTTP {response.status} for {path}")
            yield response
        finally:
            conn.close()

    def _json(self, path, body=None, timeout=300):
        with self._open(path, body, timeout) as response:
            return json.loads(response.read())

    def count(self, messages):
        # Include the model's role markers, default text and assistant prefix.
        prompt = self._json("/apply-template", {"messages": messages})["prompt"]
        result = self._json("/tokenize", {"content": prompt, "add_special": True,
                                         "parse_special": True})
        return len(result["tokens"])

    def __call__(self, prompt, limit=256):
        """Stateless Phase 1 API for one-shot requests and benchmark scripts."""
        return self._json("/v1/chat/completions", {
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0, "seed": 42, "max_tokens": limit,
            "cache_prompt": False, "timings_per_token": True,
        })

    def structured(self, instruction, text, schema, limit=160):
        """Constrain a proposal on the local server. Callers still validate every field."""
        from src.domain.project import InvalidProposal

        messages = [{"role": "system", "content": instruction},
                    {"role": "user", "content": text.replace("<|", "< |")}]
        if self.count(messages) + limit > CONTEXT:
            raise ValueError("Input too long for local planning. Shorten the task.")
        try:
            data = self._json("/v1/chat/completions", {
                "messages": messages, "json_schema": schema, "max_tokens": limit,
                "temperature": 0, "seed": 42, "cache_prompt": True,
            })
            item = data["choices"][0]
            reason, content = item["finish_reason"], item["message"]["content"]
            if reason == "stop":
                return json.loads(content)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise InvalidProposal("The model returned an invalid proposal.") from exc
        raise InvalidProposal("Incomplete local proposal. Try a smaller task.")

    def reply(self, messages, limit, emit):
        body = {"messages": messages, "temperature": 0, "seed": 42,
                "max_tokens": limit, "cache_prompt": True, "stream": True}
        parts = []
        reason = None
        with self._open("/v1/chat/completions", body) as response:
            for line in response:
                if not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    if reason in ("stop", "length") and "".join(parts).strip():
                        return "".join(parts), reason
                    break
                event = json.loads(payload)
                if "error" in event:
                    raise RuntimeError("Generation failed on the local server.")
                for choice in event.get("choices", []):
                    text = choice["delta"].get("content")
                    if text:
                        parts.append(text)
                        emit(text)
                    reason = choice.get("finish_reason") or reason
        raise RuntimeError("Incomplete reply from the local model.")


@contextmanager
def _model_slot():
    """One local hAIsom inference process across interactive chats and Codex clients."""
    if os.name != "nt":
        yield
        return
    import ctypes
    from src.domain.project import ToolError
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    create.restype = ctypes.c_void_p
    handle = create(None, False, r"Local\hAIsom-Agent-model")
    already_open = ctypes.get_last_error() == 183
    if not handle:
        raise ToolError("Cannot reserve the local model.")
    try:
        if already_open:
            raise ToolError("hAIsom's model is busy. Use the fast reports or retry later.")
        yield
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def memory(proc):
    """Peak working set in MiB and page faults from Windows PROCESS_MEMORY_COUNTERS."""
    import ctypes as c
    buf = (c.c_size_t * 10)()
    if not c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(int(proc._handle)),
                                               c.byref(buf), c.sizeof(buf)):
        raise c.WinError()
    return round(buf[1] / 2**20), buf[0] >> 32


@contextmanager
def inference(size, threads=2, *, embeddings=False, adapter=None, compact=False):
    with _model_slot(), _launch(size, threads, embeddings=embeddings, adapter=adapter,
                                compact=compact) as session:
        yield session


@contextmanager
def _launch(size, threads, *, embeddings=False, adapter=None, compact=False):
    if size not in MODELS:
        raise ValueError("Unknown model")
    model = LOCAL / f"{size}.gguf"
    exe = LOCAL / "runtime/llama-server.exe"
    for path in (model, exe):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path}. See README for offline setup.")
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(24)
    client = LocalModel(port, key)
    args = [str(exe), "--offline", "--no-webui", "--no-ui-mcp-proxy", "--no-agent",
            "--no-mmproj", "--host", HOST, "--port", str(port), "--api-key", key,
            "-m", str(model), "-ngl", "0", "-t", str(threads), "-tb", str(threads),
            "-c", str(CONTEXT), "-np", "1", "--sleep-idle-seconds", "-1",
            "--cache-ram", "0", "--no-context-shift"]
    if compact:
        # Single short coding prompts need less temporary batch storage.
        args.extend(["--batch-size", "128", "--ubatch-size", "128"])
    if embeddings:
        args.extend(["--embedding", "--pooling", "last", "--embd-normalize", "-1"])
    if adapter is not None:
        args.extend(["--lora", str(adapter)])
    # Ignore machine-wide overrides for model URLs, tools, logging and caches.
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("LLAMA_", "HF_", "GGML_"))}
    env["HF_HUB_OFFLINE"] = "1"
    proc = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        deadline = time.monotonic() + 1500
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                client._json("/health", timeout=2)
                break
            except (OSError, RuntimeError, http.client.HTTPException):
                time.sleep(.25)
        else:
            raise RuntimeError(f"Cannot load {size}B. Check the local runtime, model and free memory.")
        yield client, proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
