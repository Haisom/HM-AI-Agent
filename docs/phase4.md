# Phase 4 — Offline project memory

## A restart you can try

Open PowerShell in the HM-AI-Agent repository and run `python main.py --tools`.
At the tools prompt, enter the following commands.

```text
/remember test command = python -S -B -m unittest discover -s tests
/checkpoint verification = Check changes before running the test command.
/learn pyproject.toml 5:11
/memory
/exit
```

Back in PowerShell, run `python main.py --tool "recall test command"`.
It will read the saved evidence without loading a model. Run `python main.py`
to ask “What is our test command?” in chat. The application prints matching
evidence before the answer. Compare it with the answer before acting.

To switch projects, exit the running session and launch again from PowerShell
with `python main.py --root "C:\MOSIAH\HM-AI-Agent"` or another trusted
project directory. Text entered at **You>** is chat input, not PowerShell.
Memory follows the selected folder. All model sizes share its records.

## What to save

| Goal | Example |
|---|---|
| Save a decision | `/remember build style = Prefer a small release binary` |
| Correct the same decision | `/remember build style = Prefer diagnostic builds during testing` |
| Leave a task checkpoint | `/checkpoint audio = Reproduced the click. Next compare buffer lengths.` |
| Capture reviewed knowledge | `/learn README.md 1:5` |
| List labels and timestamps | `/memory` or `/memory 2` |
| Retrieve evidence | `/recall build style` |
| Remove one label | `/forget build style` |
| Remove an entire snapshot | `/forget file:README.md` |
| Save a manual-only note | `/remember --private reminder = Review notes on Friday` |
| Look it up manually | `/recall --private reminder` |
| Remove the manual-only note | `/forget --private reminder` |

Phase 5 adds `/forget-all` in interactive chat and tools mode. The sentence
“Forget everything you remembered” opens the same project confirmation.
Read the scope and count, then type the exact displayed phrase or press
Enter to cancel. Clearing private records requires `/forget-all --private`
and a separate confirmation. A concurrent change cancels the operation.
The command does not remove backups, terminal scrollback or project files.

All six commands work in chat and tools mode. In chat and `--ask`, use
the slash. In `--tool` and `--tools`, it is optional. Add `--private`
immediately after any memory command to select the separate manual-only
notebook. A private lookup prints the result locally and passes no text
from that result to the model. A separately saved project copy, a pasted
value or the original project file remains independent.

Notes and checkpoints share one label namespace per notebook. Their labels
start with a letter, digit or underscore and allow spaces, dots and hyphens.
Use up to 72 characters in a label and 1,500 in a single-line value. Saving
the same case-insensitive label replaces the previous value and its search
entries together in one transaction. Use separate labels to keep distinct
checkpoints. A checkpoint records what you tell it. It cannot execute or
undo a task. Enter only information you intend to keep.

Source snapshots retain relative paths and line numbers. Review the lines
with `/read` before importing them. The [Phase 3 path policy](phase3.md)
applies. Select at most 80 lines, 900 characters per line and 12,000
characters total. Long excerpts are divided at line boundaries for search.
Each path has one snapshot per notebook. Running `/learn` again for that
path replaces the entire prior selection. Changes or deletion of the original
file never update the snapshot automatically. Forget it explicitly when
it is no longer needed. No source file is modified.

## Retrieval and correction

The [SQLite FTS5 extension](https://www.sqlite.org/fts5.html) in the Python
runtime provides local full-text search. No embedding model, online service
or new Python package is required. This PC used Python 3.12.10 and SQLite
3.49.1. A SQLite build with FTS5 is required for saved records.

* `/memory` lists 20 labels per page. `/recall` searches labels and text for
  up to 16 distinct literal words and returns up to six matching fragments.
  Multi-word searches can include results matching only some words. Look up
  distinctive terms. English and Portuguese text can be searched without
  matching case or most Latin accents.
* Ordinary questions and `--ask` automatically search only project records.
  The application ranks keyword matches, favors complete labels and downranks
  generic words. It considers 12 candidates and passes up to two excerpts
  to the existing bounded context. A pending file lookup or explicit recall
  takes priority over automatic suggestions. Paste mode does not trigger
  commands or automatic retrieval.
* The screen shows the source, UTC save time and the matching text. Chat
  uses at most the first 1,400 characters of the selected evidence, sometimes
  less if the prompt is long. The current model context stays at 2,048 tokens
  with 256 reserved for the answer. For the full stored value use `/recall`.
  Keyword retrieval can miss synonyms or bring in irrelevant results.
  The model can misread evidence. No model training occurs.
* Corrections and deletions of project records clear earlier conversation
  context so old answers are not used again. Other terminals check for
  invalidation before their next request. An in-progress generation may
  finish with the context it already received. `/reset` clears conversation
  history, pending evidence and file comparisons while retaining saved notes.
  `/exit` releases the model and closes the session.

## Privacy, storage and recovery

The application does not automatically store chat transcripts, generated
responses, tool output, files or user profiles. Saving text is opt-in.
It rejects some recognizable credentials and transcript formats, but that
filter cannot detect every secret. Never store passwords, tokens or keys.
Use the interactive commands to avoid putting note values into shell history.
Terminal scrollback may contain text.

The first save creates a SQLite file under the installation's ignored
`.local/memory/` directory. The file name identifies the computer, local
login, normalized project path, filesystem identity and notebook type by
a digest. The name is not an encryption key. Project and private notebooks
are **unencrypted**. Anyone with sufficient local filesystem access can
read them. ChatGPT account changes do not isolate two users sharing the
same Windows login. Moving or recreating a project can change its scope.
There is no synchronization or automatic transfer between devices.

* Use `python main.py --no-memory` to avoid all saved memory operations
  for that launch. File tools still work. It does not delete any records.
* Records persist until replaced or explicitly forgotten. Deletion removes
  the record and associated index fragments. This PC uses SQLite secure
  deletion for the database and FTS5. This is not a guarantee of forensic
  erasure from the disk, OS caches, terminal history or older backups.
* No backups or automatic summaries are created. To keep an offline backup,
  close all sessions and copy the complete memory directory into a separate
  dated folder under the installation's ignored `.local` directory. Protect
  access to the copy. To restore on the same installation, first preserve the
  current directory separately, then restore the matching backup with all
  sessions closed. A restore may revive forgotten facts. Retire superseded
  backups when their contents should no longer be kept.
* If storage is corrupt, locked or from another scope, the CLI reports an
  error instead of silently overwriting the notebook. Preserve it and use
  `--no-memory` while investigating.

## Verification on Windows

From the repository root, with other model sessions closed, run

```powershell
python -B -S -m unittest discover -s tests -v
python -B -S -m scripts.check_memory 3 1.5 7
python -B -S -m scripts.check_chat 3
python -B -S -m scripts.check_tools 3
```

The full test suite passed 57 tests. The 21 memory cases include real
process restarts, a clean copy without a runtime or weights, private and
project separation, simulated owner changes, replacement of a project
directory, four concurrent writers, Portuguese text, correction rollback,
index cleanup, a corrupt database, a hard link and manual-only retrieval.
Test data is synthetic and isolated in temporary project directories.

The 1.5B, 3B and 7B Qwen2.5-Coder models all retrieved a previously saved
code, a selected file fact and the corrected code. Subprocess checks verified
deletion after restart and preservation of a separate manual-only record.
An early 1.5B run repeated a label. Placing label and value together fixed
the tested prompts. Answer formatting still varied. The 3B conversation and
file-tool regression scripts also passed.

The model-free restart checks blocked Python socket and subprocess creation
inside the tested CLI. Live model checks restricted Python connections to
loopback, pointed proxies at an unused local destination and inspected
server sockets. Only loopback was observed. Windows networking stayed on.
Snapshots do not constitute continuous packet capture. See the
[model credits](phase1.md) and [offline runtime configuration](phase2.md).
