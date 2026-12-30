"""Explicit, offline lesson review, lookup and model-assisted coding."""
import argparse
from dataclasses import asdict
import json

from src.application import coach
from src.infrastructure.ai.local import inference
from src.infrastructure.persistence import lessons


def _arguments(argv):
    parser = argparse.ArgumentParser(prog="haisom --coach", allow_abbrev=False,
                                     description="Learn from reviewed coding examples offline.")
    modes = parser.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("review", "Inspect all examples in an inbox JSONL file without saving"),
        ("learn", "Save a reviewed file as a new immutable version"),
        ("list", "List available examples in a version"),
        ("find", "Look up a solution without a model"),
        ("ask", "Ask the local model with one matching example if available"),
        ("baseline", "Ask the same local model without examples"),
    ):
        command = modes.add_parser(name, help=help_text, allow_abbrev=False)
        if name in ("review", "learn"):
            command.add_argument("filename", help="Filename under .local/lessons/inbox")
            if name == "learn":
                command.add_argument("--reviewed", required=True, metavar="SHA256",
                                     help="I verified the fixes, checks, privacy and rights for this digest")
            continue
        if name != "baseline":
            command.add_argument("--version", default="bundled", help="bundled or a saved SHA256")
        if name != "list":
            command.add_argument("question")
            command.add_argument("--language", default="python", choices=coach.LANGUAGES)
    return parser.parse_args(argv)


def _describe(row):
    return (f"[{row.id} | {row.language}] {row.task}\n{row.fix}\n"
            f"Check | {row.check}\nSource | {row.source}")


def launch(argv, size, machine=False):
    args = _arguments(argv)
    if args.action == "review":
        digest, rows = lessons.review(args.filename)
        if machine:
            print(json.dumps({"sha256": digest, "lessons": [asdict(row) for row in rows]}))
        else:
            for row in rows:
                print(_describe(row), end="\n\n")
            print(f"Review all {len(rows)} examples before using --reviewed {digest}")
        return 0
    if args.action == "learn":
        version, count = lessons.learn(args.filename, args.reviewed)
        print(json.dumps({"version": version, "count": count}) if machine else
              f"Saved {count} lessons. Select them with --version {version}")
        return 0
    if args.action == "list":
        rows = lessons.load(args.version)
        if machine:
            print(json.dumps([{"id": r.id, "language": r.language, "task": r.task} for r in rows]))
        else:
            for row in rows:
                print(f"{row.id} | {row.language} | {row.task}")
        return 0

    text = coach.question(args.question)
    version = getattr(args, "version", None)
    match = (coach.match(lessons.load(version), text, args.language)
             if version is not None else None)
    result = {"version": version, "lesson": asdict(match) if match else None}
    if args.action == "ask" and match and text in (match.task, match.id):
        result.update(answer=match.fix, model=None, prompt_tokens=0)
    elif args.action != "find":
        with inference(size, compact=size != "1.5") as (model, _):
            answer, count = coach.answer(model, text, args.language, match)
        result.update(answer=answer, model=size, prompt_tokens=count)
    if machine:
        print(json.dumps(result))
    else:
        if match:
            if result.get("model"):
                print(f"[{match.id} | {match.source}]\nCheck | {match.check}")
            else:
                print(_describe(match))
        elif version:
            print("No close match. No example used.")
        if result.get("model"):
            print("Local draft | review before use")
            print(result["answer"])
    return 0
