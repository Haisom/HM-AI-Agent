"""Windows CPU benchmark. Never executes generated text."""
import ctypes as c
import json
import sys
from time import perf_counter

from src.infrastructure.ai.local import LOCAL, MODELS, inference

CASES = [
    ("Python: print(17//5 + 17%5)", "5"),
    ("Python: print('abcdef'[5:0:-2])", "fdb"),
    ("C: unsigned x=0xABCD; printf(\"%u\",(x>>4)&15u);", "12"),
    ("Python: a=[[0]]*3; a[1][0]=4; print(sum(x[0] for x in a))", "12"),
    ("Python: f=[lambda: i for i in range(4)]; print(sum(g() for g in f))", "12"),
    ("Python: print(len({True,1,1.0,False,0,2}))", "3"),
    ("C: int a=-7,b=3; printf(\"%d\",a%b);", "-1"),
    ("Python: x=iter(range(6)); print(sum(zip_pair[1] for zip_pair in zip(x,x)))", "9"),
]
FIXES = [
    ("Which Python expression tests for a nonzero power of two for integer n? "
     "A: n & (n-1)==0 B: n>0 and n & (n-1)==0 C: n%2==0", "B"),
    ("C code checks offset+len <= size for size_t values. Which fix avoids overflow? "
     "A: len<=size-offset B: offset+len<size C: offset<=size && len<=size-offset", "C"),
    ("Python default mutable list leaks state. Best fix? A: default None and create [] "
     "when None B: default list() C: clear the input each time", "A"),
    ("Binary search on [lo,hi), mid=(lo+hi)//2, sorted ascending. If a[mid]<target, "
     "which update guarantees progress without skipping target? A: lo=mid B: lo=mid+1 C: hi=mid", "B"),
]


def memory(proc):
    # PROCESS_MEMORY_COUNTERS on 64-bit Windows, first two DWORDs followed by SIZE_Ts
    buf = (c.c_size_t * 10)()
    if not c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(int(proc._handle)),
                                               c.byref(buf), c.sizeof(buf)):
        raise c.WinError()
    return round(buf[1] / 2**20), buf[0] >> 32


def bench(size):
    start = perf_counter()
    with inference(size) as (ask, proc), (LOCAL / f"{size}.jsonl").open("w") as out:
        print(size, "load", round(perf_counter()-start, 2), flush=True)
        run_cases(ask, proc, out)


def run_cases(ask, proc, out, repeats=1):
    prompts = [("Give only the exact output, no explanation. " + q, a) for q, a in CASES]
    prompts += [("Reply only A, B or C. " + q, a) for q, a in FIXES]
    prompts.extend([("List integers from 1 through 100 separated by spaces.", None)] * repeats)
    for i, (prompt, expected) in enumerate(prompts):
        start = perf_counter()
        result = ask(prompt, 48 if expected is None else 12)
        elapsed = perf_counter()-start
        answer = result["choices"][0]["message"]["content"].strip()
        peak, faults = memory(proc)
        row = dict(case=i, answer=answer, expected=expected, seconds=elapsed,
                   peak_mib=peak, faults=faults, timings=result.get("timings"),
                   usage=result["usage"])
        print(json.dumps(row), file=out, flush=True)
        print(i, repr(answer), round(elapsed, 2), peak, faults, flush=True)


if __name__ == "__main__":
    for model in sys.argv[1:] or MODELS:
        bench(model)
