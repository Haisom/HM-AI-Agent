"""Local stdio MCP server for Codex. An argument runs the same worker once."""
import json
from pathlib import Path
import sys

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.application.delegate import delegate
from src.application.recomp import _unique
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import Workspace
from src.interfaces.cli.recomp import _project

TOOL = {
    "name": "hm_delegate",
    "description": (
        "Delegate read-only PS2-to-Wii-Recomp work locally. Fast task commands: brief [BUILD], "
        "drift [BUILD], diff BEFORE AFTER, hot BUILD TRIAL [N], pair BUILD A B, find TERM[,TERM], "
        "focus TERM. BUILD can be latest. For offline 3B code review give a plain question and "
        "optional topic. Returns a short report or advisory answer. No game inputs, builds or edits."
    ),
    "inputSchema": {
        "type": "object", "required": ["task"], "additionalProperties": False,
        "properties": {
            "task": {"type": "string", "minLength": 1, "maxLength": 500},
            "topic": {"type": "string", "maxLength": 260,
                      "description": "For local review only. Symbol, short search term or source/path:line."},
        },
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
}
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def run(args):
    if (not isinstance(args, dict) or "task" not in args or set(args) - {"task", "topic"}):
        raise ToolError("Expected task with optional topic.")
    if sys.platform == "win32":
        from src.infrastructure.tools.win32 import require_standard_user
        require_standard_user()
    return delegate(_project(Workspace()), **args)


def call(args):
    try:
        return run(args), False
    except ToolError as exc:
        return str(exc), True
    except Exception:
        # Avoid exposing local paths, environment values or tracebacks over MCP.
        return "Local worker unavailable. Check the workspace, build ID or local model.", True


def error(code, message):
    return {"error": {"code": code, "message": message}}


def dispatch(method, params):
    if not isinstance(params, dict):
        return error(-32602, "Invalid parameters")
    if method == "initialize":
        requested = params.get("protocolVersion")
        return {"result": {"protocolVersion": requested if requested in VERSIONS else VERSIONS[0],
                           "capabilities": {"tools": {}},
                           "serverInfo": {"name": "hm-recomp", "version": "1.0.0"}}}
    if method == "ping":
        return {"result": {}}
    if method == "tools/list":
        return {"result": {"tools": [TOOL]}}
    if method == "tools/call":
        if params.get("name") != TOOL["name"]:
            return error(-32602, "Unknown tool")
        text, failed = call(params.get("arguments"))
        return {"result": {"content": [{"type": "text", "text": text}], "isError": failed}}
    return error(-32601, "Unknown method")


def serve(reader, writer):
    limit = 65536
    while raw := reader.readline(limit + 1):
        request_id = None
        try:
            if len(raw) > limit:
                while raw and not raw.endswith(b"\n"):
                    raw = reader.readline(limit + 1)
                raise ValueError()
            req = json.loads(raw, object_pairs_hook=_unique)
            if (not isinstance(req, dict) or req.get("jsonrpc") != "2.0"
                    or not isinstance(req.get("method"), str)):
                response = error(-32600, "Invalid request")
            elif "id" not in req:
                continue
            elif type(req["id"]) not in (int, str):
                response = error(-32600, "Invalid id")
            else:
                request_id = req["id"]
                response = dispatch(req["method"], req.get("params", {}))
        except (ValueError, RecursionError):
            response = error(-32700, "Invalid JSON")
        writer.write(json.dumps({"jsonrpc": "2.0", "id": request_id, **response},
                                ensure_ascii=True, separators=(",", ":")) + "\n")
        writer.flush()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        serve(sys.stdin.buffer, sys.stdout)
    else:
        import argparse
        parser = argparse.ArgumentParser(description=TOOL["description"])
        parser.add_argument("task")
        parser.add_argument("--topic", default="")
        result, failed = call(vars(parser.parse_args()))
        sys.stdout.reconfigure(encoding="utf-8")
        print(result)
        sys.exit(int(failed))
