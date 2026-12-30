# HM-AI-Agent

Local coding chat for Windows x64 using Python and llama.cpp. The separate
MCP Brasil integration is optional and is never started by chat.

## Two-way AI collaboration

HM handles calculations and tries the local model first. Only the new
collaboration command can consult another AI. Without `--peer`, HM stays
offline. With `--peer codex`, a public question can go to Codex once when
the local answer is uncertain or you request a review.

```powershell
python -S -B main.py --peer codex --collaborate "23 * 31" --json
python -S -B main.py --peer codex --peer-status
python -B main.py --peer codex
```

In chat use `/collaborate QUESTION`. Other AI clients can call
`hm_collaborate` and receive a question back via MCP sampling. A
Chat Completions endpoint is also supported. Use public questions only.
[Setup, privacy, limits and tests](docs/collaboration.md).

## Built-in REA analysis

Use [Reverse Engineer Anything](https://github.com/morluto/rea) directly
in HM for GameCube and Wii DOL headers. Inspect sections, map a MEM1
address to a file offset or compare layouts. HM bundles the MIT-licensed
parser. The optional feature requires Node.js 24 and runs offline.

```powershell
python -S -B main.py --rea status
```

In HM chat or tools mode use `/rea help`. Other AI tools can call
`hm_rea` over MCP. [Commands, supported formats and limits](docs/rea.md).

## PS2-to-Wii-Recomp helper for AI tools

Codex and other local MCP clients can delegate a short assignment to
`hm_delegate` over a local pipe. Tools with command execution can use
one-shot JSON instead.
Reports and source searches use no model. For a code question HM selects
relevant excerpts, runs the offline 3B model, then releases it. Replies are
capped at 1,200 characters. [Setup, scope and examples](docs/recomp.md).

From the HM checkout, print a local client configuration or try a task.

```powershell
python -I -S -B hm_connector.py --config mcpServers
python -I -S -B hm_connector.py --json "find overlay_costs"
```

## Phase 7 · Windows controls

Use a normal PowerShell window. To keep Windows and the display awake
for two hours during a long job, run the following in its own terminal.
This works offline without loading a model.

```powershell
cd C:\MOSIAH\HM-AI-Agent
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
utilities and power plans. See [Phase 7 controls and PC tests](docs/phase7.md).

## Phase 6 self-correction and recovery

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
Read the [recovery guide and PC results](docs/phase6.md) for limits and tests.

## Phase 5 offline tasks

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
checks syntax without running the program. See the [Phase 5 guide](docs/phase5.md)
for model-assisted edits, supported goals, recovery, offline tests and limits.

## Phase 4 persistent memory

In PowerShell, open the repository and start a session.

```powershell
cd C:\MOSIAH\HM-AI-Agent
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
notebooks. The [memory guide and tests](docs/phase4.md) cover project
isolation, source snapshots, backups and keyword retrieval limits.

## Phase 3 local tools

Open PowerShell in this repository. The project folder defaults to
HM-AI-Agent, even if the command is launched from another directory.
Select a different local project with `--root` at startup.

```powershell
python main.py --tool "project"
python main.py --tool "search class Conversation"
python main.py --tools
python main.py --root "C:\MOSIAH\HM-AI-Agent"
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
and `Leia o arquivo README.md 1:10`. See [scope, limits and Phase 3 tests](docs/phase3.md).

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
credits](docs/phase1.md) before choosing a model.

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
[Phase 2 checks and benchmark rerun](docs/phase2.md). The last two commands
test tasks and recovery on disposable projects with isolated memory.
The 3B recovery check deliberately stops its own test server once.

## Project Shape

The repo is organized around clean architecture boundaries, with MCP treated as
a first-class infrastructure concern:

```text
HM-AI-Agent/
|-- pyproject.toml
|-- main.py
|-- .vscode/
|   `-- mcp.json          # Local MCP client config for VS Code/Cursor
|-- src/
|   |-- domain/              # Core business rules and models
|   |-- application/         # Use cases and orchestration
|   |-- infrastructure/      # External systems and adapters
|   |   |-- ai/              # Model providers and LLM clients
|   |   |-- github/          # GitHub adapters
|   |   |-- mcp/             # MCP client, tools, and server adapters
|   |   |-- persistence/     # Storage, memory, and state adapters
|   |   `-- tools/           # Internal utility adapters and helpers
|   |-- interfaces/          # User and system entry points
|   |   |-- cli/
|   |   |-- http/
|   |   `-- webhooks/
|   |-- agents/              # Agent roles and behaviors
|   |   |-- planner/
|   |   |-- coder/
|   |   |-- reviewer/
|   |   `-- orchestrator/
|   |-- shared/              # Shared helpers, types, and constants
|   `-- config/              # Environment, logging, and runtime settings
|-- tests/
|   |-- unit/
|   |-- integration/
|   `-- e2e/
|-- scripts/
|-- docs/
|   `-- mcp-brasil.md
|-- data/
|-- .env.example
`-- README.md
```

## Layer Guidelines

- `domain` should stay pure: no network calls, SDK clients, databases, or MCP
  imports.
- `application` coordinates use cases and depends on domain abstractions.
- `infrastructure` implements adapters for external systems, including MCP,
  model providers, GitHub, and persistence.
- `interfaces` contains ways to run the agent, such as CLI commands, HTTP
  routes, or webhook handlers.
- `agents` contains planner, coder, reviewer, and orchestrator behavior.
- `shared` is for genuinely reusable utilities. Prefer keeping code near its
  owning layer until it is clearly shared.

## MCP Brasil

The project includes a Python integration for
[Mcp-Brasil/mcp-brasil](https://github.com/Mcp-Brasil/mcp-brasil), an external
MCP server for Brazilian public data sources.

For the separate online MCP integration only, install dependencies with

```bash
uv sync --extra mcp
```

The MCP server is registered in `src/infrastructure/mcp/servers.py` and can be
launched by MCP clients with:

```bash
uvx --from mcp-brasil python -m mcp_brasil.server
```

VS Code/Cursor can use the checked-in `.vscode/mcp.json` independently.
Leave that server disabled in the editor when offline. Optional API keys and
dataset settings are documented in `.env.example` and `docs/mcp-brasil.md`.

## Next steps

See the [architecture review](docs/agent-roadmap.md) for proposed local
tools, long-term memory, Windows integration and paired device support.
