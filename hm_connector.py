"""Local MCP server and one-shot JSON worker for AI clients."""
import argparse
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


def run(args, workspace=None):
    if (not isinstance(args, dict) or "task" not in args or set(args) - {"task", "topic"}):
        raise ToolError("Expected task with optional topic.")
    if sys.platform == "win32":
        from src.infrastructure.tools.win32 import require_standard_user
        require_standard_user()
    return delegate(workspace if workspace is not None else _project(Workspace()), **args)


def call(args, workspace=None):
    try:
        return run(args, workspace), False
    except ToolError as exc:
        return str(exc), True
    except Exception:
        # Avoid exposing local paths, environment values or tracebacks over MCP.
        return "Local worker unavailable. Check the workspace, build ID or local model.", True


def error(code, message):
    return {"error": {"code": code, "message": message}}


def dispatch(method, params, workspace=None):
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
        text, failed = call(params.get("arguments"), workspace)
        return {"result": {"content": [{"type": "text", "text": text}], "isError": failed}}
    return error(-32601, "Unknown method")


def serve(reader, writer, workspace=None):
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
                response = dispatch(req["method"], req.get("params", {}), workspace)
        except (ValueError, RecursionError):
            response = error(-32700, "Invalid JSON")
        writer.write(json.dumps({"jsonrpc": "2.0", "id": request_id, **response},
                                ensure_ascii=True, separators=(",", ":")) + "\n")
        writer.flush()


def client_config(layout, workspace):
    """Generate installation-specific paths only on the client machine."""
    options = ["-I", "-S", "-B", str(Path(__file__).resolve()), "--stdio"]
    if workspace is not None:
        options.extend(["--root", str(workspace.root)])
    spec = {"command": sys.executable, "args": options}
    if layout == "servers":
        spec["type"] = "stdio"
    return {layout: {"hm_recomp": spec}}


def main():
    parser = argparse.ArgumentParser(description=TOOL["description"], allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--stdio", action="store_true", help="Run the MCP server (default without a task)")
    modes.add_argument("--config", choices=("mcpServers", "servers"), help="Print an MCP client JSON snippet")
    parser.add_argument("--root", help="Local PS2-to-Wii-Recomp folder, fixed at startup")
    parser.add_argument("--json", action="store_true", help="Return a JSON object for a single task")
    parser.add_argument("--topic", default=None, help="Optional symbol or source/path:line for a local question")
    parser.add_argument("task", nargs="?")
    args = parser.parse_args()
    if args.task is not None and (args.stdio or args.config):
        parser.error("Choose a single task, --stdio or --config.")
    if args.task is None and (args.json or args.topic is not None):
        parser.error("--json and --topic require a task.")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        workspace = _project(Workspace(args.root)) if args.root is not None else None
    except (OSError, ToolError):
        message = "Select a local PS2-to-Wii-Recomp workspace with source and work directories."
        if args.json:
            print(json.dumps({"ok": False, "error": message}))
            return 1
        parser.error(message)
    if args.config:
        print(json.dumps(client_config(args.config, workspace), indent=2))
        return 0
    if args.task is None:
        serve(sys.stdin.buffer, sys.stdout, workspace)
        return 0
    text, failed = call({"task": args.task, "topic": args.topic or ""}, workspace)
    if args.json:
        print(json.dumps({"ok": not failed, "error" if failed else "result": text}))
    else:
        print(text)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
