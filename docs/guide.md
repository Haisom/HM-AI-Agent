# hAIsom command guide

Start with the [installation guide](../README.md). Run commands from the checkout unless the example starts with a directory change. Substitute your own local project path for any example path.

## Windows controls

Use a normal PowerShell window. To keep Windows and the display awake
for two hours during a long job, run the following in its own terminal.
This works offline without loading a model.

```powershell
cd .\hAIsom-Agent
python main.py --keep-awake 120 --display
```

Press Ctrl+C to release early. Omit `--display` to allow the screen to
turn off. This prevents idle sleep while Windows honors the temporary
request. Manual locking and Windows security timeouts remain in effect.

For interactive control start `python main.py` or `python main.py --tools`.
At the prompt try the following.

```text
/win system
/win power
/win windows
/win awake 60 display
```

Read the preview. A Windows change requires the fresh `/win approve`
command shown in that terminal. Use `/win cancel` to discard it or
`/win undo` to preview reversal of the last reversible change.
Use `/win help` for window placement, two-app layouts, priority, launching
utilities and power plans. See [Phase 7 controls and PC tests](phase7.md).

## Offline training

Use `python -S -B main.py --train demo` with the pinned 1.5B model.
Use `--train report VERSION` to see the scores and
`--train suggest VERSION "Inspect this Wii binary"` to try one eligible
version. No commands run from a suggestion. See [Phase 10](phase10.md)
for data review, evaluation, limitations and rollback.

## Reviewed coding examples

Run `python -S -B main.py --coach list` to see the built-in Python and
C++ solutions. Use `--coach find "binary search duplicate" --language cpp`
to search without a model. With `--coach ask`, a new problem goes to the
local model and an exact lesson ID returns the original fix directly.
Use `--json` before `--coach` for a local tool integration. See the
[review and import guide](phase11.md) for custom examples and privacy.

## Optional public web reads

Start `python main.py --online --tools` for a model-free session, or
`python main.py --online` for local chat. Enter `/fetch https://example.org/`.
Review the public URL and type the displayed confirmation to read it once.
Press Enter to cancel. Without `--online` the preview stays offline.
See [Phase 9](phase9.md) for citations, limits and the one-shot command.

## GitHub Apps

Follow the [GitHub setup guide](github.md) to register and install
an app. Use `python main.py --github --help` offline to list commands.
Interactive sessions support confirmed writes. Installation jobs
accept one read command and return a source-linked JSON report.

## Paired devices

Use `python main.py --lan --help` in PowerShell. Follow the
[Phase 8 guide](phase8.md) to pair two profiles, publish a status,
send a display message, check the receipt and revoke access.
These commands run separately from chat and Windows controls.

## Self-correction and recovery

Start `python main.py`. Try a read-only recovery using the unqualified
filename of the planner in this repository.

```text
/task check goals.py
/recovery
/save-task planner check
```

The agent can follow one unique visible filename, retry temporary read
failures and correct bad model proposals. If the local server exits, the
session can load the same model again once. After restarting the app, use
`/restore-task planner check` and review the fresh plan before `/run`.

Use `/task repair path/to/file.py` for a syntax repair. The agent checks
Python, JSON or TOML, corrects one error at a time on a working copy and
shows the cumulative diff. A valid file stays untouched. `/apply` still
requires your explicit approval. Use `/cancel` to discard a preview.
Read the [recovery guide and PC results](phase6.md) for limits and tests.

## Offline tasks

Start `python main.py` in PowerShell. At **You>**, try a project investigation
and a separate syntax check.

```text
/task trace Conversation then check main.py
/plan check all Python files
/run
```

The agent searches the selected project, follows matches into source
files, reports checks and cites local evidence. `/task` starts work now.
`/plan` waits for `/step` or `/run`. Press **Ctrl+C** during execution to
pause, then use `/tasks`, `/resume` or `/cancel`. To keep a progress note
across restarts, use `/save-task label` and later `/recall label`.

For a small code change, try a preview on the project's own source.

```text
/task replace "CONTEXT = 2048" with "CONTEXT = 2048  # tokens" in src/infrastructure/ai/local.py and expect "# tokens"
/cancel
```

Review the diff and named checks before using `/apply`. Only `/apply` writes
the preview to the selected file. `/undo` restores the last applied edit
in the same session. Check names describe what was tested. Python compilation
checks syntax without running the program. See the [Phase 5 guide](phase5.md)
for model-assisted edits, supported goals, recovery, offline tests and limits.

## Persistent memory

In PowerShell, open the repository and start a session.

```powershell
cd .\hAIsom-Agent
python main.py
```

At **You>**, try these commands. Only explicit saves persist.

```text
/remember test command = python -S -B -m unittest discover -s tests
/checkpoint verification = Run the tests before changing the source.
/learn pyproject.toml 5:11
/exit
```

Run `python main.py` again from PowerShell in the same project. Ask
“What is our test command?” or type `/recall test command` to see the
stored text directly. Matching project records appear with their sources.

| Command | Effect |
|---|---|
| `/remember label = text` | Create a fact or replace its previous value |
| `/checkpoint label = text` | Record a decision, task state, result or next step |
| `/learn path N:M` | Save a numbered file excerpt. Repeating it replaces the snapshot of that path |
| `/memory` | List labels. Use `/memory 2` for the next page |
| `/recall words` | Search saved records without asking the model |
| `/forget label` | Delete an exact label, such as `/forget file:pyproject.toml` |
| `/forget-all` | Review the count and confirm before clearing project memory |
| `/reset` | Clear the conversation while retaining saved memory |

To keep a record out of automatic retrieval use `/remember --private label = text`
and `/recall --private label`. Private entries are manual-only and stored
in a separate local database. The databases are **unencrypted**. Keep
credentials out of both. Chat transcripts are never automatically saved.

Use `python main.py --tools` for memory and project commands without
loading an AI model. Use `python main.py --no-memory` to bypass both
notebooks. The [memory guide and tests](phase4.md) cover project
isolation, source snapshots, backups and keyword retrieval limits.

## Local tools

Open PowerShell in this repository. The project folder defaults to
hAIsom, even if the command is launched from another directory.
Select a different local project with `--root` at startup.

```powershell
python main.py --tool "project"
python main.py --tool "search class Conversation"
python main.py --tools
python main.py --root "C:\MOSIAH\hAIsom-Agent"
```

The first three commands work without any model, Python dependencies
or internet access. The last opens chat. Type these requests in either
interactive mode.

| Request | Result |
|---|---|
| `/project` | Local HEAD when available, file types and changes since the previous check |
| `/ls src` or `/tree src` | Immediate or recursive listing |
| `/find *.py` | Matching filenames or paths |
| `/search class Conversation` | Literal text with file and line references |
| `/info main.py` | Size and local modification time |
| `/read main.py 1:15` | Selected lines, numbered |
| `/outline src/application/chat.py` | Likely declarations and line numbers |
| `/calc (16 + 8) * 3` | Bounded local arithmetic |
| `/time` or `/date` | Local time or date |

In chat, follow a result with a question or use `/explain main.py 1:15`.
For example, enter `/read pyproject.toml 5:11` and then
“Which Python version is required?” The CLI identifies the source used.
The model receives a limited excerpt and can make mistakes. Verify its
answer against the displayed text. Use `/reset` to clear context.

English and Portuguese shortcuts include `List files in src`,
`Read file main.py 1:5`, `Status do projeto`, `Pesquise por class Conversation`
and `Leia o arquivo README.md 1:10`. See [scope, limits and Phase 3 tests](phase3.md).

## Offline chat

From the repository root with 64-bit Python 3.10 or later, run

```powershell
python main.py
```

Wait for the ready message, then type a message and press Enter. Replies
stream as they are generated. Try asking the model to remember a project
name, then ask for it in a new message. Keep this terminal open to continue
the session. The default model is Qwen2.5-Coder 3B. Allow several minutes
on a cold disk. Use one chat at a time on memory-constrained machines.

| Command | Effect |
|---|---|
| `/paste` | Enter multiple lines, then `/end` on a line by itself |
| `/status` | Show the model, process ID, retained turns and token limits |
| `/reset` | Start a fresh conversation while keeping saved records and the model loaded |
| `/time` | Read the PC clock without asking the model |
| `/help` | List commands |
| `/exit` | End the session and release the model |

The model runs once per session with no idle sleep. Each turn includes
recent user and assistant messages. The 2,048-token context includes system
instructions, formatting and 256 tokens reserved for the reply. The chat
drops the oldest complete exchanges as necessary and reports the number
omitted. If one message alone is too large, split it into smaller parts.
Ask the model to continue if a reply hits the output limit.

Chat does not save transcripts or reload them after exit. Terminal
scrollback can still contain text. Reset removes previous turns from
future prompts. Exit the session to release the runtime's in-memory cache.
Ordinary questions can retrieve project notes. In explicit tasks the model
can propose read-only searches and draft a diff. The program validates
proposals. File text and generated replies cannot authorize a write.
Windows changes use explicit commands and a separate approval. No web
browsing, arbitrary shell commands or builds are enabled. Check generated
code before using it.

Other modes and model sizes

```powershell
python main.py --model 1.5
python main.py --chat --model 7
python main.py --ask "Write a Python function that reverses a list."
python main.py --tools
```

`--ask` routes recognized requests to local tools or runs a standalone
model prompt and unloads. `--tools` includes the original time command.
Chat and single model prompts use only the Python
standard library, a local GGUF file and a local llama.cpp executable.
The authenticated connection is limited to 127.0.0.1 on a random port.
Model downloads, the web UI and server tools are disabled during chat.
Missing files produce an error. No cloud fallback or account is required.

## Setup and verification

For a fresh install, run these once in PowerShell with internet access
or copy the verified .local/runtime directory and selected .gguf files
from this installation, preserving their names.

```powershell
./scripts/runtime.ps1
./scripts/models.ps1 -Sizes '3'
```

Omit -Sizes to download all three models (7.91 GB total). The scripts verify
SHA-256 hashes before installation. See the [measured comparison and source
credits](phase1.md) before choosing a model.

To verify the installed runtime locally, close any other model session
and run the tests with third-party Python packages disabled.

```powershell
python -S -m unittest discover -s tests
python -S -m scripts.check_chat 3
python -S -B -m scripts.check_tasks 3
python -S -B -m scripts.check_recovery 3
```

The second command uses the real model. It checks streaming, recall,
oversized input, reset, loopback sockets and shutdown. See the
[Phase 2 checks and benchmark rerun](phase2.md). The last two commands
test tasks and recovery on disposable projects with isolated memory.
The 3B recovery check deliberately stops its own test server once.
