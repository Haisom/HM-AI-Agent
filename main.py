"""Local hAIsom command line."""
import argparse
import json
import sys
import time
from http.client import HTTPException

from src.application.windows import WindowsControls
from src.application.collaboration import Coordinator, describe, describe_status, options
from src.application.rea import command as rea_command, handle as rea
from src.domain.project import ToolError
from src.infrastructure.ai.local import MODELS, inference
from src.infrastructure.tools.workspace import Workspace
from src.interfaces.cli.recomp import handle as recomp, report


def main():
    parser = argparse.ArgumentParser(description="hAIsom offline chat", allow_abbrev=False)
    parser.add_argument("--model", choices=MODELS, help="Chat model (default 3). Training uses 1.5.")
    parser.add_argument("--root", help="Local project folder")
    parser.add_argument("--no-memory", action="store_true", help="Disable saved memory reads and writes")
    parser.add_argument("--online", action="store_true",
                        help="Allow individually confirmed public HTTPS reads in chat, --tools or --fetch")
    parser.add_argument("--json", action="store_true", help="JSON for --coach, --collaborate, --recomp or --rea")
    options(parser)
    parser.add_argument("--review", action="store_true", help="Ask the configured peer for a second opinion")
    parser.add_argument("--display", action="store_true", help="Keep the display on with --keep-awake")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--coach", nargs=argparse.REMAINDER, metavar="COMMAND",
                      help="Reviewed coding lessons and offline answers. Try --coach --help")
    mode.add_argument("--train", nargs=argparse.REMAINDER, metavar="COMMAND",
                      help="Offline 1.5B routing experiment. Try --train --help")
    mode.add_argument("--github", nargs=argparse.REMAINDER, metavar="COMMAND",
                      help="GitHub App sessions and read-only jobs. Try --github --help")
    mode.add_argument("--fetch", metavar="URL", help="Preview a public URL. Add --online for local approval")
    mode.add_argument("--lan", nargs=argparse.REMAINDER, metavar="COMMAND",
                      help="Opt-in paired companion. Use --lan --help")
    mode.add_argument("--chat", action="store_true", help="Start offline chat (default)")
    mode.add_argument("--ask", help="Run a single offline prompt")
    mode.add_argument("--collaborate", metavar="QUESTION", help="Answer locally first, optionally consult one peer")
    mode.add_argument("--peer-status", action="store_true", help="Show the selected peer and daily allowance")
    mode.add_argument("--plan", help="Preview an offline task plan")
    mode.add_argument("--task", help="Run an offline task. Edits are preview only.")
    mode.add_argument("--tools", action="store_true", help="Interactive tools without a model")
    mode.add_argument("--tool", help="Run one local command without loading a model")
    mode.add_argument("--rea", nargs="*", metavar="ARG", help="Offline REA DOL analysis. Try --rea help")
    mode.add_argument("--recomp", nargs="*", metavar="ARG",
                      help="PS2-to-Wii-Recomp offline reports. Use --recomp help for commands")
    mode.add_argument("--keep-awake", type=int, metavar="MINUTES", help="Request 1-240 minutes of idle sleep prevention")
    args = parser.parse_args()
    windows = WindowsControls(interactive=args.tools and sys.stdin.isatty() and sys.stdout.isatty())
    try:
        if sys.platform == "win32":
            from src.infrastructure.tools.win32 import require_standard_user
            require_standard_user()
        machine = args.peer_status or any(v is not None for v in (args.recomp, args.rea, args.collaborate, args.coach))
        if args.json and not machine:
            raise ToolError("Use --json with --coach, --collaborate, --peer-status, --recomp or --rea.")
        if args.review and args.collaborate is None:
            raise ToolError("Use --review with --collaborate.")
        if args.train is not None:
            if (args.online or args.peer != "offline" or args.display or args.root is not None
                    or args.model not in (None, "1.5")):
                raise ToolError("Training is offline, uses only 1.5B and has no project or power controls.")
            from src.interfaces.cli.training import launch
            return launch(args.train)
        args.model = args.model or "3"
        if args.coach is not None:
            if args.online or args.peer != "offline" or args.display or args.root is not None:
                raise ToolError("Coding lessons run offline without peer, project or power controls.")
            from src.interfaces.cli.coach import launch
            return launch(args.coach, args.model, args.json)
        if args.github is not None:
            if args.peer != "offline" or args.display:
                raise ToolError("Run GitHub separately from AI peers and power requests.")
            from src.interfaces.cli.github import launch
            return launch(args.github, enabled=args.online)
        if (args.online or args.fetch is not None) and (
                args.peer != "offline" or args.peer_status or args.display
                or any(v is not None for v in (args.lan, args.ask, args.collaborate, args.plan,
                                               args.task, args.tool, args.rea, args.recomp, args.keep_awake))):
            raise ToolError("Use online reads only with local chat, --tools or --fetch and an offline AI peer.")
        if args.fetch is not None:
            from src.interfaces.cli.web import run
            run(args.fetch, args.online)
            return 0
        if args.lan is not None:
            if args.peer != "offline" or args.display:
                raise ToolError("LAN mode cannot use an AI peer or a power request.")
            from src.interfaces.cli.companion import launch
            return launch(args.lan)
        coordinator = Coordinator(args.peer, args.peer_limit, args.model)
        if args.peer_status:
            status = coordinator.status()
            print(json.dumps(status) if args.json else describe_status(status))
            return 0
        if args.collaborate is not None:
            result = coordinator.ask(args.collaborate, review=args.review)
            print(json.dumps(result, separators=(",", ":")) if args.json else describe(result))
            return int(result["state"] in ("held", "peer_unavailable", "local_unavailable"))
        if args.keep_awake is not None:
            windows.keep_awake(args.keep_awake, args.display)
            mode_name = "system and display" if args.display else "system"
            print(f"Windows accepted a {mode_name} request for {args.keep_awake} min. Ctrl+C to release.",
                  flush=True)
            time.sleep(args.keep_awake * 60)
            return 0
        if args.display:
            raise ToolError("Use --display with --keep-awake MINUTES.")
        workspace = Workspace(args.root)
        if args.rea is not None:
            print(rea_command(workspace, args.rea, machine=args.json))
            return 0
        if args.recomp is not None:
            print(report(workspace, args.recomp, machine=args.json))
            return 0
        if args.tool and args.tool.strip().casefold().partition(" ")[0] in ("recomp", "/recomp"):
            recomp(workspace, "/" + args.tool.strip().lstrip("/"))
            return 0
        if args.tool and args.tool.strip().casefold().partition(" ")[0] in ("rea", "/rea"):
            rea(workspace, "/" + args.tool.strip().lstrip("/"))
            return 0
        if args.ask and (rea(workspace, args.ask) or recomp(workspace, args.ask)):
            return 0

        from src.agents.core import run_agent
        from src.agents.orchestrator.tasks import HELP as TASK_HELP, Tasks
        from src.application.memory import HELP as MEMORY_HELP
        from src.application.tools import HELP, LocalTools, printable
        from src.infrastructure.ai.session import supervised
        from src.interfaces.cli.chat import ask_once, chat, memory_for

        if args.task is not None or args.plan is not None:
            with supervised(args.model, inference) as model:
                tasks = Tasks(LocalTools(workspace), model)
                tasks.command("/task " + args.task if args.task is not None else "/plan " + args.plan)
                if tasks.state not in ("completed", "review", "planned", "win-review"):
                    return 1
        elif args.tools or args.tool is not None:
            tools = LocalTools(workspace)
            tasks = Tasks(tools, windows=windows)
            memory = None if args.no_memory else memory_for(workspace)
            help_text = HELP + "\n" + TASK_HELP + ("\n" + MEMORY_HELP if memory else "")
            if args.tools:
                help_text += "\n/fetch URL  Preview a public HTTPS read. Approval requires --online."
                print(f"Project: {workspace.root}\n{help_text}\n/exit to quit")
            while True:
                text = input("> ") if args.tools else args.tool
                if text.strip().casefold().partition(" ")[0] in ("win", "recomp", "rea"):
                    text = "/" + text.strip()
                if args.tools and text.strip().lower() in ("/exit", "/quit"):
                    break
                if text.strip().lower() == "/help":
                    print(help_text)
                else:
                    try:
                        if args.tools and text.strip().casefold().partition(" ")[0] == "/fetch":
                            from src.interfaces.cli.web import run
                            run(text.strip().partition(" ")[2].strip(), args.online)
                            continue
                        if rea(workspace, text) or recomp(workspace, text):
                            continue
                        if tasks.command(text, memory):
                            if args.tools:
                                continue
                            return 1 if tasks.state == "paused" else 0
                        saved = memory.command(text, strict=True, confirm=input if args.tools else None) if memory else None
                        response = {"result": printable(saved.text)} if saved else run_agent(text, tools)
                    except ToolError as exc:
                        response = {"error": str(exc)}
                    if "error" in response:
                        print("Local tool error: " + response["error"], file=sys.stderr)
                        if not args.tools:
                            return 1
                    else:
                        print(response["result"])
                if not args.tools:
                    break
        elif args.ask is not None:
            ask_once(args.model, workspace, args.ask, enabled=not args.no_memory)
        else:
            chat(args.model, workspace, enabled=not args.no_memory, coordinator=coordinator,
                 online=args.online)
    except (EOFError, KeyboardInterrupt):
        print()
        if any(v is not None for v in (args.task, args.plan, args.fetch, args.github, args.train, args.coach)):
            return 130
    except (OSError, HTTPException, ValueError, RuntimeError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc) if isinstance(exc, ToolError) else "Local report unavailable."}))
            return 1
        print(f"hAIsom error: {exc}", file=sys.stderr)
        return 1
    finally:
        windows.close()
    return 0


def cli():
    # Windows redirected streams otherwise inherit the legacy system code page.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    return main()


if __name__ == "__main__":
    sys.exit(cli())
