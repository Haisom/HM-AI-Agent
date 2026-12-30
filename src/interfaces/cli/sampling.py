"""Single-flight MCP sampling on the current stdio connection."""
import json
from queue import Empty, Queue
import secrets
import threading
import time

from src.application.recomp import _unique
from src.domain.project import ToolError
from src.infrastructure.ai.peers import POLICY, TIMEOUT


def messages(reader):
    limit = 65536
    while raw := reader.readline(limit + 1):
        try:
            if len(raw) > limit:
                while raw and not raw.endswith(b"\n"):
                    raw = reader.readline(limit + 1)
                raise ValueError()
            yield json.loads(raw, object_pairs_hook=_unique)
        except (ValueError, RecursionError):
            yield None


class Sampling:
    def __init__(self, reader, emit):
        self.emit = emit
        self.queue = Queue(maxsize=8)
        self.ended = False
        self.parent = None

        def pump():
            try:
                for request in messages(reader):
                    self.queue.put((False, request))
            finally:
                self.queue.put((True, None))

        threading.Thread(target=pump, daemon=True).start()

    def incoming(self):
        while not self.ended:
            self.ended, request = self.queue.get()
            if not self.ended:
                yield request

    def ask(self, question):
        request_id = "haisom-" + secrets.token_hex(12)
        self.emit({"id": request_id, "method": "sampling/createMessage", "params": {
            "messages": [{"role": "user", "content": {"type": "text", "text": question}}],
            "systemPrompt": POLICY, "includeContext": "none", "maxTokens": 160}})
        deadline = time.monotonic() + TIMEOUT
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ToolError("MCP sampling timed out.")
            try:
                self.ended, msg = self.queue.get(timeout=remaining)
            except Empty:
                raise ToolError("MCP sampling timed out.") from None
            if self.ended:
                raise ToolError("Client disconnected during sampling.")
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                continue
            if "method" in msg:
                if msg["method"] == "notifications/cancelled" and isinstance(msg.get("params"), dict):
                    if msg["params"].get("requestId") == self.parent:
                        raise ToolError("Client cancelled the request.")
                if "id" in msg:
                    reply = ({"result": {}} if msg["method"] == "ping" else
                             {"error": {"code": -32000, "message": "Finish the current question first."}})
                    self.emit({"id": msg["id"], **reply})
                continue
            if msg.get("id") != request_id:
                continue
            item = msg.get("result")
            if ("error" in msg or not isinstance(item, dict) or item.get("role") != "assistant"
                    or item.get("stopReason") not in (None, "endTurn", "stopSequence")):
                raise ToolError("Client declined or did not complete sampling.")
            content = item.get("content")
            if isinstance(content, list) and len(content) == 1:
                content = content[0]
            if not isinstance(content, dict) or content.get("type") != "text":
                raise ToolError("Expected one text response from the client.")
            return content.get("text"), {}
