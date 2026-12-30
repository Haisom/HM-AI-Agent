"""The user selects this data source explicitly. No commands from stored text."""
import json

from src.application.recomp import HELP, PROJECT, Reports, format_report
from src.application.tools import printable
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace


def _project(workspace):
    path = workspace.root
    if path == DEFAULT_ROOT:
        path = DEFAULT_ROOT.parent / PROJECT
    elif path.name.casefold() == "source" and path.parent.name.casefold() == PROJECT.casefold():
        path = path.parent
    if path.name.casefold() != PROJECT.casefold():
        raise ToolError("Select the PS2-to-Wii-Recomp workspace or its source checkout.")
    project = Workspace(path)
    if not project.entry("source").directory or not project.entry("work").directory:
        raise ToolError("Missing research checkout or work folder.")
    return project


def report(workspace, args, *, machine=False):
    kind = args[0].lower() if args else "brief"
    if kind == "help" and len(args) == 1:
        return json.dumps({"help": HELP}) if machine else HELP
    try:
        result = Reports(_project(workspace)).run(args)
    except FileNotFoundError:
        raise ToolError("Missing build or workspace file. Check the selected project and build ID.") from None
    except OSError:
        raise ToolError("Cannot access a local project report.") from None
    if machine:
        return json.dumps({"project": PROJECT, "report": kind, "scope": "local summaries and source locations",
                           "data": result}, separators=(",", ":"), ensure_ascii=True)
    return printable(format_report(kind, result))


def handle(workspace, text):
    name, _, arg = text.strip().partition(" ")
    if name.casefold() != "/recomp":
        return None
    result = report(workspace, arg.split())
    print(result)
    return result
