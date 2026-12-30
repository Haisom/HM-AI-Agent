"""Turn an explicit goal into a bounded plan. A model can propose observations only."""
import json
import re
from dataclasses import dataclass

from src.application.tools import parse
from src.application.windows import observation, parse_windows
from src.domain.windows import READ
from src.domain.project import InvalidProposal, ToolError

MAX_STEPS = 12
OBSERVE = ("project", "ls", "tree", "find", "search", "read", "outline", "info",
           "calc", "date", "time", "check", "trace", "inspect")
RESEARCH = ("trace", "project", "inspect", "find", "unsupported")
PLAN_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["action", "argument"],
               "properties": {"action": {"type": "string", "enum": list(RESEARCH)},
                              "argument": {"type": "string"}}}
INSTRUCTIONS = """Choose the best way to investigate a local project question.
Return JSON. Use trace with one exact symbol or keyword to search and read matches.
Use project with an empty argument for an overview. Use inspect only with a filename
quoted in the question. Use find for a filename pattern. Otherwise use unsupported.
Example: Which source defines class Widget? -> {"action":"trace","argument":"Widget"}"""


@dataclass(frozen=True)
class Step:
    action: str
    arg: str = ""
    extra: tuple[str, ...] = ()

    def title(self):
        if self.action == "compare":
            return f"compare {self.arg} with {self.extra[0]}"
        return (self.action + " " + self.arg).strip()


def _path(text):
    name = text.strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    if (not name or name.startswith(("/", "\\")) or ":" in name
            or ".." in name.replace("\\", "/").split("/")):
        raise ToolError("A relative project path is required.")
    return name


def expand(action, arg):
    if action not in OBSERVE or not isinstance(arg, str) or not arg.isprintable() or len(arg) > 512:
        raise ToolError("Unsupported or invalid task action.")
    arg = arg.strip()
    if action == "inspect":
        name = _path(arg)
        return [Step("info", name), Step("sample", name)]
    if action == "check":
        return [Step("check", _path(arg))]
    if action == "trace":
        if not arg:
            raise ToolError("Specify a symbol to trace.")
        return [Step("trace", arg)]
    req = parse("/" + action + " " + arg)
    if action in ("read", "info", "outline", "ls", "tree"):
        _path(req.argument)
    return [Step(action, arg)]


def _literal(clause):
    """Recognize high-confidence goals without paying for a model call."""
    windows = observation(clause)
    command = re.fullmatch(r"/?win +(.+)", clause, re.I)
    operation = re.fullmatch(r"(minimize|maximize|restore|inspect) window ([0-9]+)", clause, re.I)
    if command:
        windows = command[1]
    if operation:
        windows = f"{operation[1]} {operation[2]}"
    if windows:
        action, _ = parse_windows(windows)
        if action == "undo":
            raise ToolError("Use /win undo directly.")
        return [Step("windows" if action in READ else "win-preview", windows)]
    if re.fullmatch(r"(?:review|inspect|summarize|audit|analyze) (?:this |the )?project|"
                    r"(?:analise|revise|resuma) (?:o )?projeto", clause, re.I):
        return [Step("project"), Step("discover")]
    if re.fullmatch(r"(?:check|validate|verify) (?:all )?python (?:files|syntax)|"
                    r"verifique (?:os )?arquivos python", clause, re.I):
        return [Step("python-files")]
    match = re.fullmatch(r"(?:repair|fix syntax in|corrija|repare) (.+)", clause, re.I)
    if match:
        name = _path(match[1])
        return [Step("info", name), Step("repair", name)]
    match = re.fullmatch(r'(?:compare|diff) (.+?) (?:with|and|to|vs\.?|com|e) (.+)', clause, re.I)
    if match:
        left, right = map(_path, match.groups())
        return [Step("info", left), Step("info", right), Step("compare", left, (right,))]
    expected = ""
    if re.match(r"(?:replace|substitua|edit|edite) ", clause, re.I):
        assertion = re.search(r' (?:and expect|e espere) ("(?:[^"\\]|\\.)*")$', clause, re.I)
        if assertion:
            expected = json.loads(assertion[1])
            if not expected.strip() or not expected.isprintable():
                raise ToolError("Give a nonempty printable expected string.")
            clause = clause[:assertion.start()]
    match = re.fullmatch(r'(?:replace|substitua) ("(?:[^"\\]|\\.)*") (?:with|por) '
                         r'("(?:[^"\\]|\\.)*") (?:in|em) (.+)', clause, re.I)
    if match:
        try:
            old, new = [json.loads(s) for s in match.groups()[:2]]
        except ValueError as exc:
            raise ToolError("Use two JSON-quoted strings for replacement.") from exc
        name = _path(match[3])
        return [Step("info", name), Step("replace", name, (old, new, expected)), Step("verify", name)]
    match = re.fullmatch(r"(?:edit|edite) (.+?): +(.+)", clause, re.I)
    if match:
        req = parse("/read " + match[1])
        name = _path(req.argument)
        bounds = (str(req.first), str(req.last or 0))
        return [Step("info", name), Step("draft", name, (match[2], expected, *bounds)), Step("verify", name)]
    if re.match(r"(?:edit|edite|replace|substitua)\b", clause, re.I):
        raise ToolError('Use edit FILE: instruction or replace "old" with "new" in FILE.')
    match = re.fullmatch(r"(?:inspect|review|explain|summarize|analise|explique) "
                         r"(?:(?:the file|file|o arquivo) )?(.+\.[\w-]+\"?)", clause, re.I)
    if match:
        return expand("inspect", match[1])
    match = re.fullmatch(r"(?:check|validate|verify|verifique|valide) (?:syntax of )?(.+)", clause, re.I)
    if match:
        return expand("check", match[1])
    match = re.fullmatch(r"(?:trace|locate|find references to|rastreie|localize) (.+)", clause, re.I)
    if match:
        return expand("trace", match[1].strip('"'))
    match = re.fullmatch(r"(?:where is|onde fica) ([\w.]+)(?: defined| implemented| used)?\??", clause, re.I)
    if match:
        return expand("trace", match[1])
    req = parse(clause)
    if req:
        if req.name == "explain":
            return [Step("read", req.argument + f" {req.first}:{req.last or 80}")]
        if req.name == "read" and req.last:
            return [Step("read", req.argument + f" {req.first}:{req.last}")]
        return expand(req.name, req.argument)
    first, _, tail = clause.partition(" ")
    if first.casefold() in OBSERVE:
        return expand(first.casefold(), tail)
    return None


def plan(goal, model=None, *, correction=False):
    if not goal.strip() or len(goal) > 500 or not goal.isprintable():
        raise ToolError("Give one task of 1 to 500 printable characters.")
    if re.match(r"(?:delete|remove|run|execute|download|upload|install|send|forget|"
                r"remember|apague|exclua|execute|instale|envie)\b", goal, re.I):
        raise ToolError("Unsupported task. No shell, deletion, memory writes or network actions.")
    steps = []
    # Avoid splitting replacement text or a free-form edit instruction.
    clauses = ([goal] if re.match(r"(replace|substitua|edit|edite)\b", goal, re.I)
               else re.split(r" *,? (?:and then|then|depois|em seguida) +", goal, flags=re.I))
    ai = False
    for clause in clauses:
        simple = _literal(clause)
        if simple:
            steps.extend(simple)
            continue
        if model is None or ai:
            raise ToolError("Use a specific goal such as 'review project', 'trace NAME' or 'check FILE'.")
        ai = True
        rules = INSTRUCTIONS
        if correction:
            rules += ("\nYour last proposal was invalid. Choose one short, exact search term "
                      "from the question. Never guess filenames. Use unsupported if unsure.")
        item = model.structured(rules, clause, PLAN_SCHEMA, 64)
        if not isinstance(item, dict) or set(item) != {"action", "argument"}:
            raise InvalidProposal("Invalid model plan. No actions taken.")
        if item["action"] not in RESEARCH or not isinstance(item["argument"], str):
            raise ToolError("Unsupported model plan. No actions taken.")
        if item["action"] == "inspect" and item["argument"].casefold() not in clause.casefold():
            raise InvalidProposal("Model guessed a filename. Specify a path or use 'trace NAME'.")
        selected = expand(item["action"], item["argument"])
        if item["action"] == "find" and re.fullmatch(r"[\w-]+", selected[0].arg):
            # A class or function can be defined in a file with an unrelated name.
            selected = [Step("locate", selected[0].arg)]
        steps.extend(selected)
        if item["action"] == "project":
            steps.append(Step("discover"))
    if len(steps) > MAX_STEPS:
        raise ToolError("Too many steps. Split the goal.")
    if any(s.action.startswith("win") for s in steps):
        if ai or any(s.action not in ("windows", "win-preview") for s in steps):
            raise ToolError("Run Windows operations separately from project tasks.")
        if any(s.action == "win-preview" for s in steps[:-1]):
            raise ToolError("One Windows change may be previewed at the end of a task.")
    if any(s.action in ("replace", "draft", "repair") for s in steps) and len(clauses) != 1:
        raise ToolError("Request one standalone edit per task.")
    if any(s.action == "draft" for s in steps) and model is None:
        raise ToolError("Use chat for an AI edit or specify a literal replacement.")
    return steps, ai
