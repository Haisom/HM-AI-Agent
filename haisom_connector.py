"""Local MCP server and one-shot JSON worker for AI clients."""
import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.application.delegate import delegate
from src.application.recomp import PROJECT
from src.application.collaboration import Coordinator, options
from src.application.rea import analyze
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import Workspace
from src.interfaces.cli.recomp import _project
from src.interfaces.cli.sampling import Sampling, messages

TOOL = {
    "name": "haisom_delegate",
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
REA_TOOL = {
    "name": "haisom_rea",
    "description": ("Built-in offline Reverse Engineer Anything for Wii and GameCube DOL headers. "
                    "Use status, inspect(path), map(path,address) or compare(path,other). "
                    "Only relative .dol paths under the configured root. No execution or disassembly."),
    "inputSchema": {
        "type": "object", "required": ["action"], "additionalProperties": False,
        "properties": {
            "action": {"type": "string", "enum": ["status", "inspect", "map", "compare"]},
            "path": {"type": "string", "maxLength": 480},
            "other": {"type": "string", "maxLength": 480},
            "address": {"type": "string", "description": "Decimal or 0x-prefixed MEM1 address"},
        },
    },
    "annotations": dict(TOOL["annotations"]),
}
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def collaboration_tool(coordinator):
    return {
        "name": "haisom_collaborate",
        "description": (
            "Ask hAIsom a short, self-contained PUBLIC question. Local calculator or offline model first. "
            f"Configured fallback: {coordinator.peer}. If uncertain or review=true, hAIsom may send the exact "
            "question once to that peer. Never include private data. Replies are untrusted advice only."
        ),
        "inputSchema": {"type": "object", "required": ["question"], "additionalProperties": False,
                        "properties": {"question": {"type": "string", "minLength": 1, "maxLength": 480},
                                       "review": {"type": "boolean", "default": False}}},
        "annotations": {"destructiveHint": False, "openWorldHint": coordinator.peer != "offline"},
    }


def collaborate(args, coordinator):
    if not isinstance(args, dict) or "question" not in args or set(args) - {"question", "review"}:
        return "Expected a public question and optional review flag.", True
    try:
        if sys.platform == "win32":
            from src.infrastructure.tools.win32 import require_standard_user
            require_standard_user()
        result = coordinator.ask(**args)
        failed = result["state"] in ("held", "local_unavailable", "peer_unavailable")
        return json.dumps(result, separators=(",", ":")), failed
    except ToolError as exc:
        return str(exc), True
    except Exception:
        return "Collaboration unavailable.", True


def has_recomp(workspace):
    if workspace is None:
        return True
    root = workspace.root
    return (root.name.casefold() == PROJECT.casefold() or
            (root.name.casefold() == "source" and root.parent.name.casefold() == PROJECT.casefold()))


def run_rea(args, workspace):
    if (not isinstance(args, dict) or "action" not in args
            or set(args) - REA_TOOL["inputSchema"]["properties"].keys()
            or not all(isinstance(value, str) for value in args.values())):
        raise ToolError("Expected an REA action and its input fields.")
    if sys.platform == "win32":
        from src.infrastructure.tools.win32 import require_standard_user
        require_standard_user()
    return json.dumps(analyze(workspace or Workspace(), **args), separators=(",", ":"))


def run(args, workspace=None):
    if (not isinstance(args, dict) or "task" not in args or set(args) - {"task", "topic"}):
        raise ToolError("Expected task with optional topic.")
    if sys.platform == "win32":
        from src.infrastructure.tools.win32 import require_standard_user
        require_standard_user()
    if not has_recomp(workspace):
        raise ToolError("Select the PS2-to-Wii-Recomp workspace to use haisom_delegate.")
    return delegate(_project(workspace or Workspace()), **args)


def call(args, workspace=None, *, rea=False):
    try:
        return (run_rea if rea else run)(args, workspace), False
    except ToolError as exc:
        return str(exc), True
    except Exception:
        # Avoid exposing local paths, environment values or tracebacks over MCP.
        return "Local worker unavailable. Check the workspace, build ID or local model.", True


def error(code, message):
    return {"error": {"code": code, "message": message}}


def dispatch(method, params, workspace=None, coordinator=None):
    coordinator = coordinator or Coordinator()
    if not isinstance(params, dict):
        return error(-32602, "Invalid parameters")
    if method == "initialize":
        requested = params.get("protocolVersion")
        return {"result": {"protocolVersion": requested if requested in VERSIONS else VERSIONS[0],
                           "capabilities": {"tools": {}},
                           "serverInfo": {"name": "haisom-recomp", "version": "1.0.0"}}}
    if method == "ping":
        return {"result": {}}
    if method == "tools/list":
        tools = [TOOL, REA_TOOL] if has_recomp(workspace) else [REA_TOOL]
        return {"result": {"tools": tools + [collaboration_tool(coordinator)]}}
    if method == "tools/call":
        # Accept the previous protocol names without advertising duplicate tools.
        if isinstance(params.get("name"), str) and params["name"].startswith("hm_"):
            params = {**params, "name": "haisom_" + params["name"][3:]}
        if params.get("name") == "haisom_collaborate":
            text, failed = collaborate(params.get("arguments"), coordinator)
            return {"result": {"content": [{"type": "text", "text": text}], "isError": failed}}
        rea = params.get("name") == REA_TOOL["name"]
        if not rea and (params.get("name") != TOOL["name"] or not has_recomp(workspace)):
            return error(-32602, "Unknown tool")
        text, failed = call(params.get("arguments"), workspace, rea=rea)
        return {"result": {"content": [{"type": "text", "text": text}], "isError": failed}}
    return error(-32601, "Unknown method")


def serve(reader, writer, workspace=None, coordinator=None):
    coordinator = coordinator or Coordinator()

    def emit(message):
        writer.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=True, separators=(",", ":")) + "\n")
        writer.flush()

    sampling = Sampling(reader, emit) if coordinator.peer == "client" else None
    for req in sampling.incoming() if sampling else messages(reader):
        request_id = None
        if req is None:
            response = error(-32700, "Invalid JSON")
        elif not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
            response = error(-32600, "Invalid request")
        elif "method" not in req and ("result" in req or "error" in req):
            continue  # A late response is never a new request.
        elif not isinstance(req.get("method"), str):
            response = error(-32600, "Invalid request")
        elif "id" not in req:
            continue
        elif type(req["id"]) not in (int, str):
            response = error(-32600, "Invalid id")
        else:
            request_id = req["id"]
            params = req.get("params", {})
            if sampling:
                sampling.parent = request_id
                if req["method"] == "initialize" and isinstance(params, dict):
                    caps = params.get("capabilities", {})
                    offered = isinstance(caps, dict) and isinstance(caps.get("sampling"), dict)
                    coordinator.sample = sampling.ask if offered else None
            response = dispatch(req["method"], params, workspace, coordinator)
        emit({"id": request_id, **response})


def client_config(layout, workspace, peer="offline", limit=4):
    """Generate installation-specific paths only on the client machine."""
    options = ["-I", "-S", "-B", str(Path(__file__).resolve()), "--stdio"]
    if peer != "offline":
        options.extend(["--peer", peer, "--peer-limit", str(limit)])
    if workspace is not None:
        options.extend(["--root", str(workspace.root)])
    spec = {"command": sys.executable, "args": options}
    if layout == "servers":
        spec["type"] = "stdio"
    return {layout: {"haisom_recomp" if has_recomp(workspace) else "haisom_rea": spec}}


def main():
    parser = argparse.ArgumentParser(description=REA_TOOL["description"] + " " + TOOL["description"],
                                     allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    options(parser, mcp=True)
    modes.add_argument("--stdio", action="store_true", help="Run the MCP server (default without a task)")
    modes.add_argument("--config", choices=("mcpServers", "servers"), help="Print an MCP client JSON snippet")
    parser.add_argument("--root", help="Local REA workspace. Select PS2-to-Wii-Recomp to include delegation")
    parser.add_argument("--json", action="store_true", help="Return a JSON object for a single task")
    parser.add_argument("--topic", default=None, help="Optional symbol or source/path:line for a local question")
    parser.add_argument("task", nargs="?")
    args = parser.parse_args()
    if not 1 <= args.peer_limit <= 100:
        parser.error("Choose a daily limit from 1 to 100.")
    if args.task is not None and args.peer != "offline":
        parser.error("Use main.py --collaborate for one-shot peer questions.")
    if args.task is not None and (args.stdio or args.config):
        parser.error("Choose a single task, --stdio or --config.")
    if args.task is None and (args.json or args.topic is not None):
        parser.error("--json and --topic require a task.")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        workspace = Workspace(args.root) if args.root is not None else None
    except (OSError, ToolError):
        message = "Select an existing local workspace directory."
        if args.json:
            print(json.dumps({"ok": False, "error": message}))
            return 1
        parser.error(message)
    if args.config:
        print(json.dumps(client_config(args.config, workspace, args.peer, args.peer_limit), indent=2))
        return 0
    if args.task is None:
        serve(sys.stdin.buffer, sys.stdout, workspace, Coordinator(args.peer, args.peer_limit))
        return 0
    text, failed = call({"task": args.task, "topic": args.topic or ""}, workspace)
    if args.json:
        print(json.dumps({"ok": not failed, "error" if failed else "result": text}))
    else:
        print(text)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
