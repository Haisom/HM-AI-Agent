"""Exact local requests shared by chat and the allowlisted task planner."""
import ast
import fnmatch
import math
import operator
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

from src.domain.project import MAX_BYTES, Project, ToolError

MAX_RESULTS = 80
MAX_OUTPUT = 12000
SEARCH_BUDGET = 24 * 1024 * 1024
COMMANDS = {"time", "date", "calc", "project", "ls", "tree", "find", "search",
            "info", "read", "outline", "explain"}
HELP = """Local project commands (read only)
  /project            Project overview and changes since last overview
  /ls [folder]        List one directory
  /tree [folder]      Show a recursive listing
  /find pattern       Match names or relative paths, e.g. *.py
  /search text        Find literal text with file and line references
  /info path          File type, size and local modification time
  /read path [N:M]    Show numbered lines, including both endpoints
  /outline path       List source declarations or Markdown headings
  /calc expression    Compute + - * / // % with numbers and parentheses
  /time or /date      Read the PC clock
Use relative paths. Quote names with spaces if needed."""

# Match only explicit requests. Do not infer actions from words in a discussion.
PHRASES = {
    "project": r"(?:show (?:me )?(?:the )?)?project (?:status|overview)|status do projeto",
    "time": r"what time is it|que horas são|que horas sao",
    "date": r"what is today's date|qual a data de hoje",
    "ls": r"list files|list the files|liste os arquivos|listar arquivos",
    "tree": r"show project tree|mostre a árvore do projeto",
}
WITH_ARGUMENT = {
    "calc": r"calculate|calcule",
    "ls": r"list files in|liste os arquivos em",
    "find": r"find files? (?:named|matching)|find file|encontre o arquivo|localizar arquivo",
    "search": r"search (?:the project )?for|search files for|procure por|pesquise por",
    "read": r"read (?:the )?file|show (?:the )?file|leia o arquivo|ler arquivo",
    "explain": r"explain (?:the )?file|summarize (?:the )?file|explique o arquivo|resuma o arquivo",
    "outline": r"outline file|list symbols in|liste os símbolos de",
    "info": r"file info|informações do arquivo",
}


@dataclass(frozen=True)
class Request:
    name: str
    argument: str = ""
    first: int = 1
    last: int | None = None


def parse(text: str, *, strict=False) -> Request | None:
    text = text.strip()
    name, arg = "", ""
    if text.startswith("/"):
        name, _, arg = text[1:].partition(" ")
        name = name.casefold()
    else:
        for action, pattern in PHRASES.items():
            if re.fullmatch(f"(?:{pattern})[?.!]?", text, re.I):
                return Request(action)
        for action, pattern in WITH_ARGUMENT.items():
            match = re.fullmatch(f"(?:{pattern}) +(.+)", text, re.I)
            if match:
                name, arg = action, match[1]
                break
        if not name:
            if not strict:
                return None
            name, _, arg = text.partition(" ")
            name = name.casefold()
    if name not in COMMANDS:
        raise ToolError("Unknown local command. Use /help for the list.")
    if any(ord(c) < 32 for c in text):
        raise ToolError("Enter a single local command on one line.")
    arg = arg.strip()
    first, last = 1, None
    if name in ("read", "explain"):
        match = re.fullmatch(r'(.+?) +(\d+):(\d+)', arg)
        if match:
            if max(len(match[2]), len(match[3])) > 8:
                raise ToolError("Invalid line numbers.")
            arg, first, last = match[1], int(match[2]), int(match[3])
            if not 1 <= first <= last or last - first >= MAX_RESULTS:
                raise ToolError("Use a positive N:M range of up to 80 lines.")
    if arg.startswith(('"', "'")):
        if len(arg) < 2 or arg[-1] != arg[0]:
            raise ToolError("Close the quote around the argument.")
        arg = arg[1:-1]
    if name in ("time", "date", "project"):
        if arg:
            raise ToolError(f"/{name} takes no arguments.")
    elif name in ("ls", "tree"):
        arg = arg or "."
    elif not arg.strip():
        raise ToolError(f"/{name} requires an argument. See /help.")
    if len(arg) > 512:
        raise ToolError("Use an argument up to 512 characters long.")
    return Request(name, arg, first, last)


def printable(text):
    # Strip escape sequences' control bytes and bidirectional overrides.
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "?", text)


def _calculate(expression):
    operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                  ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}

    def number(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = number(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        elif isinstance(node, ast.BinOp) and type(node.op) in operations:
            value = operations[type(node.op)](number(node.left), number(node.right))
        else:
            raise ToolError("Unsupported arithmetic operation.")
        if abs(value) > 10**100 or not math.isfinite(value):
            raise ToolError("Number outside the calculator limit.")
        return value

    if not re.fullmatch(r"[0-9.()+*/% -]{1,120}", expression):
        raise ToolError("Use only numbers, parentheses and + - * / // %.")
    try:
        return str(number(ast.parse(expression, mode="eval").body))
    except (SyntaxError, ArithmeticError):
        raise ToolError("Invalid expression or division by zero.") from None


def _report(lines, scan=None, limit=MAX_RESULTS):
    if len(lines) > limit:
        lines = lines[:limit] + ["[Result limit reached. Narrow your request.]"]
    report = "\n".join(lines)
    if len(report) > MAX_OUTPUT:
        report = report[:MAX_OUTPUT] + "\n[Output clipped. Narrow your request.]"
    if scan:
        if scan.partial:
            report += "\n[Partial scan. Entry or depth limit reached.]"
        if scan.omitted:
            report += f"\n[Excluded or unavailable entries: {scan.omitted}]"
    return printable(report)


def _declarations(name, text):
    suffix = PurePosixPath(name).suffix.lower()
    if suffix == ".md":
        pattern = r"^#{1,6}\s+"
    elif suffix in (".py", ".pyi"):
        pattern = r"^\s*(?:async\s+)?(?:class|def)\s+\w+"
    elif suffix in (".c", ".h", ".hpp", ".cpp", ".cc", ".cxx", ".cs", ".java",
                    ".js", ".ts", ".jsx", ".tsx", ".rs", ".ps1"):
        pattern = (r"^\s*(?:(?:export |public |private |static |async |pub )*"
                   r"(?:class|struct|enum|interface|namespace|function|fn|trait)\s+\w+|"
                   r"(?!return\b)(?:[\w:*&<>]+\s+){1,6}[\w:*&]+\s*\()")
    else:
        raise ToolError("Use /outline on Python, Markdown or C-style source. Try /read instead.")
    for number, line in enumerate(text.splitlines(), 1):
        if re.match(pattern, line[:300]):
            yield f"{name}:{number}: {line.strip()[:240]}"


class LocalTools:
    def __init__(self, workspace: Project):
        self.workspace = workspace
        self.previous = None

    def execute(self, request: Request) -> str:
        try:
            return self._execute(request)
        except FileNotFoundError as exc:
            raise ToolError("No such file or directory in this project.") from exc
        except PermissionError as exc:
            if getattr(exc, "winerror", None) in (32, 33):
                raise ToolError("Another process has locked this file.") from exc
            raise ToolError("Permission denied for this project item.") from exc
        except OSError as exc:
            raise ToolError("Cannot access this project item.") from exc

    def _execute(self, request):
        name, arg = request.name, request.argument
        if name in ("time", "date"):
            return datetime.now().strftime("%H:%M:%S" if name == "time" else "%Y-%m-%d")
        if name == "calc":
            return _calculate(arg)
        if name == "project":
            return self._overview()
        if name in ("ls", "tree", "find"):
            scan = self.workspace.scan("." if name == "find" else arg, name != "ls")
            term = arg.casefold().replace("\\", "/")
            lines = []
            for item in scan.entries:
                path = item.name.casefold()
                if name == "find":
                    key = path if "/" in term else PurePosixPath(path).name
                    if not (term in key or fnmatch.fnmatchcase(key, term)):
                        continue
                lines.append(item.name + ("/" if item.directory else f"  ({item.size:,} B)"))
            return _report(lines or ["No visible entries matched."], scan)
        if name == "search":
            return self.search(arg)
        if name not in ("info", "read", "outline", "explain"):
            raise ToolError("Unknown local action.")
        item = self.workspace.entry(arg)
        if name == "info":
            kind = "Directory" if item.directory else f"File, {item.size:,} bytes"
            modified = datetime.fromtimestamp(item.modified_ns / 1e9).isoformat(timespec="seconds")
            return _report([item.name, kind, "Modified (local) " + modified])
        text = self.workspace.read(item.name)
        if name == "outline":
            declarations = []
            for declaration in _declarations(item.name, text):
                declarations.append(declaration)
                if len(declarations) > MAX_RESULTS:
                    break
            return _report(declarations or ["No declarations detected."])
        lines = text.splitlines()
        if not lines:
            return _report([f"{item.name} is empty."])
        first = request.first
        if first > len(lines):
            raise ToolError(f"Only {len(lines)} lines in the file.")
        last = min(request.last or MAX_RESULTS, len(lines))
        result = [f"{item.name}  lines {first}-{last} of {len(lines)}"]
        result += [f"{n:4} | {lines[n-1]}" for n in range(first, last + 1)]
        if last < len(lines) and request.last is None:
            result.append(f"[More lines available. Use /read {item.name} {last+1}:{last+80}]")
        return _report(result, limit=MAX_RESULTS + 2)

    def _overview(self):
        scan = self.workspace.scan()
        files = {item.name: item for item in scan.entries if not item.directory}
        sizes = sum(item.size for item in files.values())
        types = Counter(PurePosixPath(name).suffix.lower() or "(no suffix)" for name in files)
        markers = sorted(set(files) & {"README.md", "AGENTS.md", "pyproject.toml", "main.py",
                                      "CMakeLists.txt", "Makefile", "package.json", "Cargo.toml"})
        lines = [self.workspace.name, f"{len(files)} files, {sizes:,} bytes in scope",
                 "Types: " + ", ".join(f"{k} ({v})" for k, v in types.most_common(8))]
        branch = self.workspace.branch()
        if branch:
            lines.append("Local Git HEAD: " + branch)
        if markers:
            lines.append("Key files: " + ", ".join(markers))
        if not scan.partial:
            if self.previous is not None:
                changes = []
                for path in sorted(self.previous.keys() | files.keys()):
                    if files.get(path) != self.previous.get(path):
                        change = "New" if path not in self.previous else (
                            "Missing" if path not in files else "Changed")
                        changes.append(f"{change}  {path}")
                lines.append(f"Metadata changes since previous overview: {len(changes)}")
                lines.extend(changes)
            self.previous = files
        return _report(lines, scan)

    def search(self, term, on_hit=None):
        scan = self.workspace.scan()
        needle = term.casefold()
        hits = []
        remaining = SEARCH_BUDGET
        skipped = 0
        for item in scan.entries:
            if item.directory:
                continue
            if item.size > remaining or item.size > MAX_BYTES:
                skipped += 1
                continue
            remaining -= item.size
            try:
                text = self.workspace.read(item.name)
            except (ToolError, OSError):
                skipped += 1
                continue
            for n, line in enumerate(text.splitlines(), 1):
                pos = line.casefold().find(needle)
                if pos >= 0:
                    if on_hit:
                        on_hit(item.name, n, line[:512])
                    start = max(0, pos - 60)
                    snippet = ("..." if start else "") + line[start:start+240]
                    hits.append(f"{item.name}:{n}: {snippet}")
                    if len(hits) > MAX_RESULTS:
                        return _report(hits, scan)
        if not hits:
            hits.append("No matching text in the files searched.")
        if skipped:
            hits.append(f"[Skipped {skipped} files due to format, access or size limits.]")
        return _report(hits, scan)
