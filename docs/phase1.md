# Phase 1 benchmark on the hAIsom laptop

Use **3B** by default. It solved as many tasks as 7B overall and took
about a quarter of its time on the four writing prompts. Try 7B for a
second opinion on complex functions. Prefer 1.5B only when memory or
latency dominates. Review every answer before use.

| Qwen2.5-Coder Instruct | Trace /8 | Fix /4 | Write /4 | Decode tokens/s | Median short reply | Four writing replies | Peak MiB | Start |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1.5B | 1 | 1 | 1 | 8.74 | 2.14 s | 30.7 s | 1695 | 25 s |
| 3B | 3 | 3 | 2 | 5.04 | 5.95 s | 55.5 s | 3258 | 179 s |
| 7B | 2 | 3 | 3 | 2.99 | 9.44 s | 233.6 s | 5891 | 273 s |

Windows x64, Core i7-5500U, 12 GB installed RAM, Python 3.12.10.
One CPU model at a time, Q4_K_M, two threads, 2048 context, seed 42,
temperature zero. Single run per suite on a live PC. Disk cache and
background activity can change results substantially. An earlier 1.5B
startup timed out during downloads. Timed runs followed verification of
all downloads. Start measures process launch through readiness in the
short suite. Peak is server peak working set sampled after each reply
in that suite. Page faults include soft faults and cannot measure disk
paging alone. Decode is llama.cpp's reported rate on a separate 48-token
counting prompt. Reply times include prompt processing and exclude startup.

Run from the repository root with all three models installed.

```powershell
python -m scripts.benchmark
python -m scripts.coding
python -m unittest discover -s tests
```

Both scripts accept model sizes as positional arguments. Reruns replace
the corresponding .local/*.jsonl measurements. Check the answer against
expected for cases 0 through 11. Credit correct option letters followed
by a colon and explanation (7B cases 10 and 11). Strict format scoring
would reduce 7B to 3/12. Correct zero-based case numbers were 5 and 10
for 1.5B, 4/5/6/8/9/11 for 3B and 3/6/8/10/11 for 7B.

Manual review of the functions in .local/*.code.jsonl counted correct
behavior and required complexity, ignoring surrounding prose. No generated
code was executed. The short and writing limits were 12 and 192 tokens.

* All three passed integer ceiling division.
* 1.5B filtered out every item because set.add returns None. Both larger
  models preserved first occurrences correctly.
* On [1,1,1] the smaller models returned index 1 instead of 0. 7B scanned
  backward through duplicates, violating logarithmic time.
* Only 7B merged intervals without sorting the input in place. Its code
  was complete when the explanation was cut off. 1.5B also failed on [].

This small sample measures specific coding skills. It cannot establish
general intelligence or reliability on autonomous repository work.

## Sources

Runtime from [llama.cpp contributors, b13623](https://github.com/ggml-org/llama.cpp/releases/tag/b13623).
Weights by the Qwen team in [1.5B](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF),
[3B](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF) and
[7B](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF).
See each source for its license, especially the separate 3B terms.
The repository excludes downloaded artifacts. Setup scripts pin the
release, model revisions and hashes.
