"""Compare one unassisted local edit proposal with the Phase 6 repair workflow."""
import ast
import json
import os
import sys
import tempfile
from pathlib import Path
from time import perf_counter

from scripts.check_chat import check_sockets, only_loopback
from src.agents.coder.edits import propose
from src.agents.orchestrator.tasks import Tasks
from src.agents.planner.goals import Step
from src.application.tools import LocalTools
from src.infrastructure.ai.local import inference
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace

# Fixed original fixtures. Use the parsed reference only for independent grading.
CASES = (
    ("discount.py", "def discount(total)\n    return total / 4\n",
     "def discount(total):\n    return total / 4\n"),
    ("pair.py", "class Point\n    def pair(self)\n        return (3, 7)\n",
     "class Point:\n    def pair(self):\n        return (3, 7)\n"),
    ("menu.json", '{"items": ["cafe", "cha",], "count": 2,}\n',
     '{"items": ["cafe", "cha"], "count": 2}\n'),
    ("labels.json", '{"text":"read,}", "next":["á", "b"],}\n',
     '{"text":"read,}", "next":["á", "b"]}\n'),
    ("width.py", "width = = 640\nheight = 480\n", "width = 640\nheight = 480\n"),
    ("values.py", "values = [2, 4, 8\n", "values = [2, 4, 8]\n"),
)


def structure(name, text):
    if name.endswith(".json"):
        return json.dumps(json.loads(text), sort_keys=True)
    return ast.dump(ast.parse(text))


def evaluate(size="3"):
    with tempfile.TemporaryDirectory(prefix="haisom_evaluate_", dir=DEFAULT_ROOT) as temp:
        workspace = Workspace(temp)
        totals = [0, 0]
        with inference(size) as (model, proc):
            check_sockets(proc.pid, model.port)
            for name, broken, expected in CASES:
                path = Path(temp) / name
                original = broken.encode("utf-8")
                path.write_bytes(original)
                reference = structure(name, expected)
                for index, variant in enumerate(("single", "repair")):
                    start = perf_counter()
                    try:
                        if variant == "single":
                            instruction = "Fix all syntax errors. Preserve the program and its data."
                            step = Step("draft", name, (instruction, "", "1", "0"))
                            candidate = propose(workspace, step, model)
                        else:
                            tasks = Tasks(LocalTools(workspace), model, emit=lambda text: None)
                            tasks.command("/task repair " + name)
                            if tasks.state != "review":
                                raise RuntimeError("Expected a checked preview")
                            candidate = tasks.patch
                        candidate.verify()
                        correct = structure(name, candidate.after.decode("utf-8")) == reference
                        result = "match" if correct else "changed structure"
                    except (ValueError, SyntaxError) as exc:
                        correct = False
                        result = str(exc)[:120]
                    if path.read_bytes() != original:
                        raise RuntimeError("Unexpected write during evaluation")
                    totals[index] += int(correct)
                    print(name, variant, round(perf_counter()-start, 1), result, flush=True)
            check_sockets(proc.pid, model.port)
        if proc.poll() is None:
            raise RuntimeError("Server left running")
        print(f"{size}B parsed reference matches: single {totals[0]}/{len(CASES)}, "
              f"repair {totals[1]}/{len(CASES)}. No previews applied.")


if __name__ == "__main__":
    sys.addaudithook(only_loopback)
    os.environ.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                      NO_PROXY="", HF_HUB_OFFLINE="1")
    evaluate(*sys.argv[1:])
