# Phase 5 · Offline planning and execution

[Phase 6](phase6.md) extends this baseline with automatic recovery strategies,
checked syntax repairs and a way to replan explicitly saved task goals.

From PowerShell, run `python main.py` in the repository. The default is
Qwen2.5-Coder 3B. All decisions and inference stay on this computer.
Select another local folder at startup using `--root`. For example, try
these at **You>** in HM-AI-Agent.

```text
/plan trace Conversation then check main.py
/step
/tasks
/resume
/task review project
/task check all Python files
/task Which source defines the class Conversation?
/task verifique main.py
```

`/plan` builds the initial queue. It may ask the local model to choose
an investigation, but it does not run project tools. `/task` also starts
the queue. `/step` runs one step. `/run` and `/resume` continue it. Newly
discovered steps appear in the progress output. Each new goal replaces
the previous queue, including any preview awaiting approval. Ordinary
conversation and `/paste` do not start a task.

## Choosing a goal

| Goal after `/task` | Work the agent performs |
|---|---|
| `review project` or `resuma o projeto` | Inventory the folder, pick up to three entry points, show the first 30 lines of each and summarize in chat |
| `trace SQLiteNotebook` | Search literal occurrences, prioritize definitions and read nearby lines in up to two files |
| `inspect main.py` | Show metadata, sample the beginning and summarize in chat |
| `compare docs/phase3.md with docs/phase4.md` | Compare decoded text and show a bounded unified diff |
| `check main.py` or `check all Python files` | Check syntax without executing the module |
| `find *.toml then read pyproject.toml 5:10` | Run explicit tools in order |
| `calc (25 + 5) * 3` | Compute locally |
| `Which file defines class Conversation?` | Ask the model to select a search, investigate matches and interpret the evidence |

For open questions the [planner](../src/agents/planner/goals.py) constrains
llama.cpp output to a small JSON object and checks its shape and arguments.
The model can request a search, a project overview, a filename lookup or
inspection of a file named by the user. An identifier lookup also searches
inside files. The [runner](../src/agents/orchestrator/tasks.py) uses typed
paths and line numbers from local results. Model replies, file text, saved
notes and search snippets never become commands. Summaries receive a
bounded excerpt and can be wrong. Check the printed sources, especially
when output is clipped. “Completed” counts finished local steps.
No semantic correctness guarantee follows from a fluent answer.

Use `--tools` to skip inference entirely. It supports the explicit goals
above, including literal patch previews. Model-selected investigations,
summaries and `edit` require a local model. From PowerShell the single-task
forms also work in scripts.

```powershell
python main.py --plan "review project"
python main.py --task "trace SQLiteNotebook then check main.py"
python main.py --no-memory --tool "/task check all Python files"
```

The first two start a model. The last needs only Python. A failed one-shot
task exits nonzero. These invocations end with the preview for edits.
Start an interactive session to review and apply changes.

## Editing and verification

For a file named `engine.py` with one line containing `level = 42`, try
one of these goals. The second limits what the model sees to lines 1–15.

```text
/task replace "level = 42" with "level = 73" in engine.py and expect "level = 73"
/task edit engine.py 1:15: Change level from 42 to 73 and expect "level = 73"
```

1. The agent checks the target and prepares a separate working copy in
   memory. A literal change uses two JSON strings, including escapes such
   as `\n`. The model can propose only one old/new pair inside the selected
   text. Ambiguous matches and no-ops fail.
2. Review the entire unified diff. Only a bounded, printable patch can pass.
   The [reviewer](../src/agents/reviewer/checks.py) runs a named test on
   the full candidate. An optional `and expect "text"` requires the number
   of occurrences of that exact text to increase. On a failed model check,
   one corrected proposal may be tested. A literal replacement is never
   rewritten automatically.
3. A verified preview waits for `/apply`. Use `/tasks` to see it again or
   `/cancel` to discard it. Approval stages a file in the same folder,
   rechecks the original, replaces it and compares the bytes read back
   with the preview. A failed post-write check attempts to restore and
   verify the previous bytes. If a third party changed the file, the agent
   refuses to overwrite that version and reports the conflict.
4. `/undo` restores the last applied version if the file still matches the
   approved change. The next successful apply replaces this undo record.
   `/reset` and exit lose in-memory previews, progress and undo. Neither
   reverts applied edits. Keep normal backups or version control for
   recovery after power loss or process termination.

| Named check | Meaning |
|---|---|
| `python-compile` | Compile Python text without importing the file, executing it or saving bytecode |
| `json-parse` | Parse JSON and reject nonstandard numeric constants |
| `toml-parse` | Parse TOML using the standard library on Python 3.11 or newer |
| `text-integrity` | Check text encoding and NULs for Markdown, text, reStructuredText, C/C++ source and headers, JS and TS |
| `expected-text` | Require the requested increase in a literal string, in addition to the format check |

These tests do not build C++, run a repository's own scripts, or prove
runtime behavior. The agent cannot run shell commands, install packages,
elevate permissions, delete project files or contact an online service.
Edits are limited to one existing UTF-8 file of a supported type up to
64 KiB with consistent LF or CRLF endings. UTF-8 BOMs are preserved.
AI drafts accept up to 4,000 selected characters and must fit the local
context. If input is too long, narrow the range or use a literal change.
The [workspace restrictions](phase3.md) also apply. Use a trusted local
folder and avoid concurrent editors. Path and byte checks reduce races
but cannot sandbox a hostile process racing Windows file operations.

## Progress, recovery and memory

Goals accept up to 500 printable characters and 12 total steps including
discovery, correction and a possible model summary. A Python batch needs
a complete scan and at most 128 visible Python files. Scan exclusions,
search budgets and output limits still apply. Every checked path is shown.
A missing file or failed step pauses at the affected action. Correct the
cause and use `/resume` once. A repeated failure, an invalid final patch or
a failed correction stops the queue. Use `/tasks` to inspect the error.
Ctrl+C during task execution pauses at a step boundary. Use `/cancel` to
drop a pending task. Ctrl+C at the normal chat prompt exits.

`/save-task label` explicitly saves the goal, status, counts and applicable
next action or error to the project notebook. A goal can include edit text,
so check its contents before saving. Use `/recall label` after restart,
then start a fresh plan against current files. Stored checkpoints never
authorize execution. No automatic task log is written. `--no-memory`
disables saved checkpoints. See [Phase 4](phase4.md) for privacy limits and
the separate interactive confirmations for clearing project and private notes.

## Reproduce on Windows

Close other model sessions first. Use one model at a time.

```powershell
python -S -B -m unittest discover -s tests
python -S -B -m scripts.check_chat 3
python -S -B -m scripts.check_tools 3
python -S -B -m scripts.check_memory 3
python -S -B -m scripts.check_tasks 3
```

[The live check](../scripts/check_tasks.py) runs chat with temporary files
and separate SQLite notebooks. It denies non-loopback Python connections,
sets unusable proxies, samples llama.cpp endpoints with Windows netstat and
checks process cleanup. These are application checks, not a machine-wide
firewall or packet capture. The installed runtime uses `--offline`, local
GGUF files, an authenticated IPv4 loopback connection and disabled server
tools. No downloads or remote API tokens are needed. Original model and
runtime sources are credited in the [Phase 1 report](phase1.md).

### Results on this Windows PC · 2026-12-22

All 87 automated tests passed with site packages disabled. They include
step limits, interruption, retry, malformed model proposals, scoped memory
confirmation, stale previews and undo, hard links, line-limited edits,
preservation of CRLF and UTF-8 BOMs, and a forced post-write verification
failure with byte-for-byte recovery. The model-free guide examples also
passed under a guard rejecting socket and subprocess creation. The Python
batch checked all 35 visible Python files in this checkout.

The live test located a class whose filename differed from its name,
checked a Portuguese request, drafted and applied a change to a temporary
Python file, undid it, and refused both invalid syntax and a valid change
that failed `expected-text`. The same chat cleared a synthetic project
notebook after confirmation while preserving its private notebook. The
server stayed on loopback and shut down after the session.

| Installed Qwen2.5-Coder Instruct Q4_K_M | Load | Full live check, including load |
|---|---:|---:|
| 1.5B | 17.5 s | 37.0 s |
| 3B | 5.1 s | 41.5 s |
| 7B | 62.9 s | 145.2 s |

Each row is one passing run of the expanded check, in sequence on the
same PC. Disk cache and background work varied. These observations do not
measure general model accuracy. The default remains 3B. Its live chat,
project tools and memory regression checks also passed.
