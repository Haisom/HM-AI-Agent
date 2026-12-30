"""Paired Python completion check. Compare syntax trees without running generated code."""
import ast
from collections import Counter
import json
import re
import sys
from time import perf_counter

from scripts.check_chat import check_sockets, only_loopback
from src.application import coach
from src.infrastructure.ai import local
from src.infrastructure.persistence import lessons as library

# New applications of each pattern, plus two unrelated prompts. Expected lesson IDs
# and reference expressions stay on the scoring side, outside retrieval and prompts.
CASES = (
    ("alignment", "How many padding bytes must I append to align an audio buffer of n bytes "
     "to the next 64 byte boundary? Return an integer, zero if already aligned.",
     ("-n % 64", "(64 - n % 64) % 64", "(-n) & 63", "(64 - n) % 64")),
    ("addresses", "Parse a validated color component s as hexadecimal when it has a 0X or "
     "0x prefix, otherwise decimal even with leading zeros.",
     ("int(s, 16 if s.lower().startswith('0x') else 10)",
      "int(s, 16 if s.upper().startswith('0X') else 10)",
      "int(s, 16 if s.startswith(('0x', '0X')) else 10)",
      "int(s, 16 if s.startswith(('0X', '0x')) else 10)")),
    ("centering", "Find the top edge to center a sprite of height h between vertical coordinates "
     "y0 and y1, possibly negative. Round down.", ("(y0+y1-h)//2", "y0+(y1-y0-h)//2")),
    ("ordered-unique", "Build a tuple from event IDs events, keeping just the first occurrence of "
     "each duplicate in arrival order.", ("tuple(dict.fromkeys(events))",
                                          "tuple(dict.fromkeys(events).keys())")),
    ("prefix", "Strip the exact prefix 'pkg.' from module once if present. Leave internal dots "
     "and the rest unchanged.", ("module.removeprefix('pkg.')",
                                 "module[4:] if module.startswith('pkg.') else module")),
    ("sorting", "Sort artists in descending order with Unicode case folding. Keep equal names "
     "stable and leave artists unchanged.", ("sorted(artists, key=str.casefold, reverse=True)",
                                            "sorted(artists, reverse=True, key=str.casefold)",
                                            "sorted(artists, key=lambda x: x.casefold(), reverse=True)")),
    ("partition", "Split record at the first colon, returning a tuple of left text, separator, "
     "remaining text. For no colon use two empty strings after record.", ("record.partition(':')",)),
    ("line-span", "Build an inclusive range of even frame numbers from even lo through even hi "
     "with step 2.", ("range(lo, hi+1, 2)", "range(lo, hi+2, 2)")),
    ("whitespace", "Normalize whitespace in title by trimming both ends and replacing runs of "
     "spaces or tabs with one space. Also convert to lowercase.", ("' '.join(title.split()).lower()",
                                                                   "' '.join(title.lower().split())")),
    ("bounded-read", "Given a binary stream f, read at most one byte beyond the allowed size cap "
     "for a thumbnail. Return the bytes, even for an oversized thumbnail.", ("f.read(cap+1)",)),
    (None, "Get the last three elements of values using slicing.", ("values[-3:]",)),
    (None, "Compute the absolute difference of integers x and y.", ("abs(x-y)", "abs(y-x)")),
)
SUFFIX = " Reply with one concise Python expression only. No imports, prose or Markdown."


def tree(text):
    return ast.dump(ast.parse(text.strip(), mode="eval"))


def recognized(text, references, *, inline=False):
    block = re.fullmatch(r"```(?:python|py)?\s*\n(.*?)\n```", text, re.S)
    if inline and not block:
        block = re.fullmatch(r"`([^`\n]+)`", text)
    try:
        actual = tree(block.group(1) if block else text)
    except (SyntaxError, ValueError, RecursionError):
        return False
    return any(actual == tree(ref) for ref in references)


def verify(size):
    sys.addaudithook(only_loopback)
    lessons = library.load()
    scores = Counter()
    with local.inference(size, compact=size != "1.5") as (model, proc):
        check_sockets(proc.pid, model.port)
        for i, (expected, problem, references) in enumerate(CASES):
            text = problem + SUFFIX
            row = coach.match(lessons, text, "python")
            retrieved = row.id if row else None
            if retrieved != expected:
                raise RuntimeError(f"Unexpected retrieval on question {i+1}: {retrieved}")
            result = {"case": i + 1, "lesson": retrieved}
            # Alternate order. LocalModel.__call__ uses greedy decoding and no prompt cache.
            pair = [("baseline", None), ("assisted", row)]
            for mode, example in (reversed(pair) if i % 2 else pair):
                start = perf_counter()
                content, tokens = coach.answer(model, text, "python", example, limit=64)
                elapsed = perf_counter() - start
                ok = recognized(content, references)
                scores[mode] += int(ok)
                scores[mode + "_with_inline"] += int(recognized(content, references, inline=True))
                scores[mode + "_seconds"] += round(elapsed, 3)
                scores[mode + "_tokens"] += tokens
                result[mode] = {"match": ok, "answer": content, "tokens": tokens,
                                "seconds": round(elapsed, 3)}
            if row is None and result["baseline"]["answer"] != result["assisted"]["answer"]:
                raise RuntimeError("Unmatched question changed.")
            scores["regressions"] += int(result["baseline"]["match"] and not result["assisted"]["match"])
            print(json.dumps(result), flush=True)
        check_sockets(proc.pid, model.port)
        print(json.dumps(dict(scores, model=size, total=len(CASES), peak_server_mib=local.memory(proc)[0])))


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "1.5")
