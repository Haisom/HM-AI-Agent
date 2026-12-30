# Phase 2 verification and benchmark rerun

## Decision

Keep Qwen2.5-Coder Instruct 3B Q4_K_M as the default on this Core i7-5500U
laptop. It retained the same eight correct answers as 7B overall. The 7B
model solved one more function-writing task, but left only 210 MiB of
available physical memory immediately after loading. Use 1.5B when memory
is tight and check its answers carefully.

## Chat checks

On Windows x64 with Python 3.12.10 and llama.cpp b13623, all three models
streamed replies and remembered the name Sol Azul after a five-second wait
and a rejected oversized input. Each session retained its own process ID
through the follow-up and a reset, then released the process on exit.

| Model | Startup in live check | First turn | Recall | New turn after reset |
|---|---:|---:|---:|---:|
| 1.5B | 18.4 s | 2.58 s | 1.13 s | 0.50 s |
| 3B | 4.85 s | 5.11 s | 3.14 s | 1.87 s |
| 7B | 76.83 s | 9.71 s | 5.18 s | 2.58 s |

These are short functional checks with a 32-token reply allowance and
socket inspection overhead. A separate command-line test used the full
default 256-token allowance, pasted two lines, recalled EMBER-52, reported
0, 1, 2 and 0 retained turns under the same PID, read the local clock and
exited. In a separate two-request 3B probe the template and tokenizer
counts matched the server's 32 and 55 prompt tokens. The follow-up reused
33 cached tokens.

A 3B rollover check deliberately limited the application to 122 tokens,
including 32 for output. The three prompts used 58, 85 and 84 tokens
respectively. The last prompt omitted the oldest pair, retained the next
pair and correctly recalled the newer task code EMBER-52.

Run from the repository root with the models installed and no other
model running.

```powershell
python -S -m unittest discover -s tests -v
python -S -u -m scripts.check_chat 3 1.5 7
```

The live check disables site packages, points HTTP proxies at an unused
loopback port and rejects non-loopback Python connection and address
lookup attempts. The server runs in offline mode with a local GGUF and
no agent, MCP proxy or web UI. Windows socket snapshots at readiness,
during each reply and after reset showed only loopback for the child.
The PC's network adapters remained enabled. Snapshots cannot exclude
every transient native connection. No model or package download is part
of starting chat. The editor's MCP configuration is independent.

The unit tests cover pair ordering, exact context fit, dropping complete
turns, input rejection, failed requests, reset, streaming Unicode, broken
streams, CLI commands, one server per chat, local configuration and cleanup.

## Repeating the hardware comparison

The [original measurements](phase1.md) remain intact. The rerun used the
same files, CPU settings, prompt text, seed, temperature, token limits and
scoring. All 12 short answers and four generated functions for every model
matched the original text exactly. The six original JSONL files had identical
SHA-256 hashes before and after the rerun.

| Model and run | Score /16 | Startup | Median short reply | Decode tokens/s | Four coding replies | Peak MiB |
|---|---:|---:|---:|---:|---:|---:|
| 1.5B | 3 | 3.05 s | 2.14 s | 9.39 | 39.0 s | 1685 |
| 3B first | 8 | 4.30 s | 4.70 s | 4.37 | 85.5 s | 3274 |
| 3B repeat | 8 | 31.25 s | 4.48 s | 4.99 | 65.8 s | 3274 |
| 7B | 8 | 107.23 s | 14.49 s | 2.10 | 356.1 s | 6278 |

Each model now stays loaded across the two suites with prompt caching off
for benchmark requests. The chat interface enables prompt reuse. Decode
is the median of three 48-token counting runs, compared to a single run
in Phase 1. Peak is the server working set peak sampled in the short
suite. Startup includes waiting for readiness. Windows file caches were
left intact, so these are variable-load results, not cold-start guarantees.

| Run | CPU before | Disk idle before | Disk idle during coding | Estimated other CPU during coding |
|---|---:|---:|---:|---:|
| 1.5B | 8.2% | 90.3% | 91.5% | 18.5% |
| 3B first | 11.1% | 97.0% | 46.4% | 36.0% |
| 3B repeat | 8.1% | 90.9% | 90.5% | 21.9% |
| 7B | 8.7% | 97.9% | 75.8% | 32.6% |

The rerun waited for a ten-second sample below 20% total CPU and at
least 70% physical disk idle before starting each model. No applications
were closed. Other CPU is an estimate from system busy time minus the
server's process CPU time across logical processors. Background activity
varied during generation. The first 3B coding run coincided with high
disk activity, so 3B was repeated. The measured difference cannot be
attributed solely to file transfers. Neither larger model gained decode
speed over Phase 1 despite faster startup.

```powershell
python -S -u -m scripts.retest
python -S -u -m scripts.retest 3
```

Each invocation writes a new timestamped folder under `.local`. Compare
the answer and code fields against the original results and use the
[original scoring rubric](phase1.md) for any changes. Never execute
unreviewed model output. Model, runtime and author links are in that report.
