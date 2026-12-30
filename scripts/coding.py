"""Generate code for manual review. Do not execute model output."""
import json
import sys
from time import perf_counter

from src.infrastructure.ai.local import LOCAL, MODELS, inference

TASKS = [
    "ceil_div(n, d) for any integer n and positive integer d. Return the exact "
    "integer ceiling of n divided by d, including for very large integers.",
    "unique(xs) returning a new list of the first occurrence of each integer "
    "in input order, in O(n) expected time.",
    "first_index(xs, x) returning the first index of x in a sorted ascending "
    "list of integers or -1 if missing. Use O(log n) time. No imports.",
    "merge_ranges(ranges) returning sorted merged half-open integer intervals "
    "as a list of tuples. Merge touching intervals too. Input is an unsorted "
    "list of (start,end) tuples with start < end. Do not mutate input.",
]


def run(size):
    with inference(size) as (ask, _), (LOCAL / f"{size}.code.jsonl").open("w") as out:
        run_tasks(ask, size, out)


def run_tasks(ask, size, out):
    for i, task in enumerate(TASKS):
        start = perf_counter()
        result = ask("Write only a concise Python 3 function " + task, 192)
        choice = result["choices"][0]
        row = dict(task=i, code=choice["message"]["content"],
                   stop=choice["finish_reason"], seconds=perf_counter()-start,
                   timings=result["timings"])
        print(json.dumps(row), file=out, flush=True)
        print(size, i, row["stop"], round(row["seconds"], 1), flush=True)


if __name__ == "__main__":
    for size in sys.argv[1:] or MODELS:
        run(size)
