"""Live local-only collaboration drill. Use one small llama.cpp process for both roles."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from haisom_connector import serve
from scripts.check_chat import only_loopback
from src.application.collaboration import Coordinator
from src.infrastructure.ai import peers
from src.infrastructure.ai.local import LOCAL, HOST, inference


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def request(number, method, **params):
    return json.dumps(dict(jsonrpc="2.0", id=number, method=method, params=params))


def run(size="1.5"):
    sys.addaudithook(only_loopback)
    if os.name == "nt":
        import ctypes
        # Lower only this test process and its own child, never another program.
        ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)
    with tempfile.TemporaryDirectory(dir=LOCAL, prefix="collab-test-") as tmp, \
            patch.object(peers, "DB", Path(tmp) / "usage.sqlite3"), \
            inference(size, threads=1) as (model, proc):
        if os.name == "nt":
            ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(int(proc._handle)), 0x4000)
        env = {"HAISOM_PEER_URL": f"http://{HOST}:{model.port}/v1/chat/completions",
               "HAISOM_PEER_API_KEY": model._headers["Authorization"].split(" ", 1)[1],
               "HAISOM_PEER_MODEL": "local"}
        with patch.dict(os.environ, env):
            haisom = Coordinator("compatible", size=size)
            fast = haisom.ask("23 * 31")
            check(fast["answer"] == "713" and fast["attempts"] == 0, "Local calculation failed.")
            prompt = "What exact reading did an unobserved sensor record? No measurements were supplied."
            result = haisom.ask(prompt, model=model)
            check(result["state"] in ("answered", "advisory"), "Local structured answer failed.")
            print("Local uncertainty decision:", result.get("reason", "answered"), flush=True)
            if not result["attempts"]:
                result = haisom.ask(prompt, model=model, review=True)
            check(result["source"] == "compatible" and result["answer"] and result["attempts"] == 1,
                  "Local compatible endpoint did not complete a review.")
            repeated = haisom.ask(prompt, model=model, review=result["reason"] == "review")
            check(repeated["attempts"] == 0 and repeated["cached"], "Expected a cached result.")
            print("Loopback AI review and reuse passed.", flush=True)

            class Client(io.StringIO):
                """Answer hAIsom's correlated MCP request using real local inference."""
                def write(self, data):
                    msg = json.loads(data)
                    if msg.get("method") == "sampling/createMessage":
                        params = msg["params"]
                        check(params["includeContext"] == "none", "Context leakage.")
                        question = params["messages"][0]["content"]["text"]
                        reply = model(question + " Answer with just a number.", limit=24)
                        text = reply["choices"][0]["message"]["content"].strip()
                        response = dict(role="assistant", content=dict(type="text", text=text), stopReason="endTurn")
                        queue.put(json.dumps(dict(jsonrpc="2.0", id=msg["id"], result=response)))
                        queue.put("")
                    return super().write(data)

            from queue import Queue
            queue = Queue()
            queue.put(request(1, "initialize", capabilities={"sampling": {}}))
            queue.put(request(2, "tools/call", name="haisom_collaborate",
                              arguments={"question": "2 + 2", "review": True}))

            class Reader:
                def readline(self, limit):
                    return queue.get(timeout=120).encode()

            output = Client()
            serve(Reader(), output, coordinator=Coordinator("client"))
            last = json.loads(output.getvalue().splitlines()[-1])["result"]
            data = json.loads(last["content"][0]["text"])
            check(data["reviewer"] == "client" and data["attempts"] == 1 and "4" in data["advice"],
                  "Local AI sampling exchange failed.")
            print("MCP client to hAIsom to local AI and back passed.", flush=True)
    check(proc.poll() is not None, "Test model did not close.")


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) == 2 else "1.5")
