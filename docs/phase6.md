# Phase 6 · Offline self-correction and recovery

From the repository directory, run `python main.py` in PowerShell. At
**You>**, try the following sequence. The short name resolves to the
planner file under `src/agents/planner` when it is the only visible match.

```text
/task check goals.py
/recovery
/tasks
/save-task planner check
/exit
```

After starting the app again, run `/restore-task planner check`. Read the
new plan, then use `/run` or `/step`. To remove that checkpoint, use
`/forget planner check`. The same example works with `python main.py --tools`
and no model. The [Phase 5 guide](phase5.md) covers the original queue,
single-file diffs, undo and the named checks.

## Repairing a file

For an existing file in the chosen project, try `/task repair example.py`
or `/task corrija example.py`. Other forms include `/task fix syntax in example.py`
and `/task repair settings.json`. Choose the correct folder with
`--root` at startup. Keep inspection and change requests separate.
`/task check example.py` only diagnoses the file.

The [repair code](../src/agents/coder/repair.py) runs a parser on the file.
If it passes, the task finishes without a patch. For an error it uses
the reported line or character position. It can insert a missing Python
colon and remove a trailing JSON comma locally, including in `--tools` mode.
For other eligible errors it can ask the loaded model for one replacement
line, supplied with the diagnostic and at most two short lines on either
side. TOML uses the standard library on Python 3.11 or newer.

The agent rejects blank, commented-out or multiline responses, changed
word and number sequences, and repeated candidates. Each attempt checks
the full updated copy. A later diagnostic can trigger another correction.
There are at most three candidate versions and the original is untouched
throughout. For instance, the following example needs two separate fixes.

```python
class Board
    def move(self)
        return 7
```

The first repair adds the class colon. The next check identifies the
function header. Only after the entire copy compiles can `/apply` install
the reviewed cumulative diff. `/cancel` discards it. `/undo` restores the
last applied change in that session if the file still matches the approved
bytes. No automatic write retries occur. Stale previews and changed
targets require inspection. A failed post-write check attempts a verified
rollback and preserves conflicting third-party changes.

**Review the diff even when the parser succeeds.** Syntax checks cannot
establish intent. Punctuation alone can change behavior. Use `/task edit`
for a deliberate change to names or values, with `and expect "text"` to
check an added literal. The app never runs repository code or arbitrary
test commands. Existing file-type, path and 64 KiB edit limits apply.

## What happens after a failure

The [runner](../src/agents/orchestrator/tasks.py) records each attempted
[recovery strategy](../src/agents/orchestrator/recovery.py). `/tasks` shows
which steps were superseded. `/recovery` shows the task outcome, automatic
alternatives and last error. Failed observations stay out of the evidence
sent to the model. A completed tool step establishes what that tool checked.
Interpretations generated from excerpts may still contain mistakes.

| Failure | Automatic response |
|---|---|
| Incomplete or malformed planning response | Ask once for a corrected plan under the same read-only allowlist |
| Missing unqualified filename | On eligible read-only requests, use one exact visible basename from a complete scan. Preserve selected lines. Ambiguous names and edit targets require an explicit path. |
| Missing qualified symbol such as `Board::move` | Search for `move` and report the narrower evidence. A matching name alone does not establish ownership. |
| Temporary lock or interrupted read | Wait briefly and retry once. On Windows, distinguish a sharing violation from an access denial. |
| Invalid model edit or failed check | Regenerate once against the original excerpt with the diagnostic. Literal replacements retain the user's exact text. |
| Truncated task summary | Ask for a shorter answer once. Discard the incomplete answer. |
| Confirmed local server exit | Release the dead process and load the same local model once for that session. Retry a request with no visible response. |

A task has at most 12 steps including alternatives and up to three
automatic recovery decisions. Repeated failures stop with a diagnostic.
Where the agent offers `/resume`, fix the cause and continue from the
current step. Ctrl+C during execution pauses the queue. An interrupted
preview must be displayed again before review. Use `/cancel` to discard
the pending work.

[Session supervision](../src/infrastructure/ai/session.py) applies to chat
and the CLI's model-backed modes. A timeout alone cannot start another
server. After a server exit the Python session retains recent turns and
the pending queue. Partial streamed text is never silently sent twice or
committed to history. The next model request can reload a failed server.
After a second exit, use the remaining local controls to save progress or
undo a prior edit, then reopen the app.

## Checkpoint and privacy rules

Nothing is automatically saved to a task log. `/save-task NAME` explicitly
stores the goal and a short status summary with counts and applicable
checks, next action and error. The goal itself may contain edit text.
The [Phase 4 notebook](phase4.md) is local and unencrypted. `--no-memory`
disables checkpoint saving and restoration.

`/restore-task NAME` accepts an exact public task label from this project.
It creates a fresh plan and waits. It never deserializes actions, trusts
stale observations, restores an approval or recreates an undo buffer.
Older plain checkpoints remain available via `/recall`. Private notes,
manually typed checkpoints, snapshots and other projects cannot become a
restorable task. Keep backups for process termination or power loss.

## PC verification

Run one model at a time. All examples use installed files, the Python
standard library and, for inference, the authenticated loopback server.
The live scripts refuse non-loopback Python socket operations, use
unusable HTTP proxies and check the server endpoints with Windows
`netstat`. They do not disable the PC's network adapters or monitor every
packet on the machine.

```powershell
python -S -B -m unittest discover -s tests
python -S -B -m scripts.check_recovery 3
python -S -B -m scripts.evaluate_repair 3
```

The [live recovery drill](../scripts/check_recovery.py) uses synthetic
files and an isolated notebook. It forces an invalid first edit. On 3B
only, it terminates its own test server during correction to exercise the
replacement path. The corrected proposal and the separate model-assisted
line repair both come from real inference. The test also checks two
successive parser corrections, exact results, undo, restoration of a
saved goal and server shutdown.

### Results on this Windows PC · 2026-12-22

All 115 automated tests passed, including 28 [recovery tests](../tests/test_recovery.py).
The Windows sharing test held a real file handle open without sharing
until the agent identified the lock. Other cases cover injected permission
denials, ambiguous paths, changed targets, rollback, interrupted previews,
partial output, retry limits and fresh-process checkpoint restoration.

All three installed Qwen2.5-Coder Instruct Q4_K_M sizes passed the live
drill, one at a time. The 3B drill used two successive local process IDs.
The 1.5B and 7B drills each used one. The default 3B model also passed the
live chat, local tool, memory and Phase 5 task regressions.

[Six fixed syntax examples](../scripts/evaluate_repair.py) compared a
single model edit proposal to the repair workflow on 3B. The grader
compared Python syntax trees or parsed JSON against independent expected
results. It executed no project code and applied no patches.

| Example | First proposal | Phase 6 repair |
|---|---|---|
| Python function header | Changed structure | Match |
| Two Python headers | Failed compilation | Match |
| Nested JSON with two trailing commas | Failed parsing | Match |
| JSON with punctuation inside a string | Failed parsing | Match |
| Python assignment with a duplicate equals sign | Match | Match |
| Python list with a missing bracket | Failed compilation | Match |

The first proposal matched **1 of 6** references. The workflow matched
**6 of 6**. Four tasks used deterministic syntax rules. Two used a
model-generated line. These examples target the implemented strategies
and measure a narrow repair capability. They cannot establish general
reasoning quality, training gains or parity with a hosted coding model.
See the [earlier coding comparison](phase2.md) and [model and runtime
credits](phase1.md). The model weights are unchanged.
