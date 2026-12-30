# hAIsom

**A local-first coding assistant for Windows.** Ask about a project, keep
notes across sessions, review a proposed edit and run small local tasks.
You can also connect other AI tools for a second opinion.

hAIsom runs on a Windows x64 CPU with Python and llama.cpp. Its local
features work without a cloud account or per-token fees. Your RAM,
model size and context window still limit each session.

[Command guide](docs/guide.md) · [AI collaboration](docs/collaboration.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

## Try it without a model

Use a normal PowerShell window with Git and 64-bit Python 3.10 or newer.
Python 3.11 or newer enables TOML checks. The following commands clone
the project and run a local calculation.

```powershell
git clone https://github.com/Haisom/hAIsom-Agent.git
cd hAIsom-Agent
.\haisom.cmd --tool "calc 23 * 31"
.\haisom.cmd --tools
```

At the prompt, try `/project`, `/read README.md 1:12` and `/exit`. You can
substitute `python -B main.py` for `.\haisom.cmd` anywhere below. To use
the `haisom` and `haisom-connect` commands from another directory, install
an editable checkout in an activated virtual environment with
`python -m pip install -e .`. Keep the checkout in a writable local folder.
An editable install uses the checkout for its runtime and local state.
A standalone wheel defaults to the current working directory as the
project. Use `--root` to select a different one.

## Add offline chat

The setup scripts need internet access for the initial downloads. They
verify the pinned runtime and model hashes before installation. For an
offline PC, transfer the verified `.local/runtime` directory and selected
`.gguf` files from another trusted installation.

```powershell
.\scripts\runtime.ps1
.\scripts\models.ps1 -Sizes '3'
.\haisom.cmd
```

The default is Qwen2.5-Coder 3B. Choose `1.5` for a smaller model or `7`
for a larger one. Use the same size for the download and `--model`.
See the [local benchmark](docs/phase1.md) for results on one test PC.

| You want to | Try |
|---|---|
| Work in a different project | `.\haisom.cmd --root "C:\Projects\MyApp"` |
| Save a fact for that project | `/remember test command = python -m unittest` |
| Find it after restarting | `/recall test command` |
| Preview a workflow | `/plan review project` |
| Start a fresh conversation | `/reset` |
| List commands or quit | `/help` or `/exit` |

The model stays loaded during chat. History is session-only. Saved notes
and checkpoints persist locally. Read the [memory guide](docs/phase4.md)
before saving sensitive information. Inspect every proposed patch before
using `/apply`. See [task planning](docs/phase5.md), [error recovery](docs/phase6.md)
and [Windows controls](docs/phase7.md) for details.

## Try offline training

With the pinned 1.5B model installed, run `python -S -B main.py --train demo`.
It fits a small adapter for choosing between project inspection, Wii DOL
analysis, Windows inspection and manual review. The experiment compares
the result with the original model and verifies rollback. Chat keeps its
usual model. [Phase 10](docs/phase10.md) explains how to try a qualifying
version and prepare reviewed examples.

## Reuse a reviewed coding fix

Find a matching example or ask for one by ID. These commands run offline
without loading a model.

```powershell
python -S -B main.py --coach find "Sort names with Unicode case folding"
python -S -B main.py --coach ask section-offset --language cpp
```

For a new problem, `--coach ask` can give a local model one relevant
example to adapt. Review the generated draft before using it. See
[Phase 11](docs/phase11.md) for the review process, examples and tests.

## Connect another AI

Collaboration is offline by default. With `--peer codex`, a separate
Codex CLI session can answer one public question if hAIsom is uncertain
or you request a review. It uses the CLI's existing login and may consume
your allowance. The calculator example below stays local.

```powershell
.\haisom.cmd --peer codex --collaborate "23 * 31" --json
.\haisom.cmd --peer codex --peer-status
python -I -S -B haisom_connector.py --config mcpServers --peer client --root .
```

The third command prints a configuration for an MCP client that supports
sampling. Use `--config servers` for the other JSON layout. Use only
trusted clients. Credentials and private questions should stay out of
prompts. [Read the setup and limits](docs/collaboration.md).

| Tool | Purpose |
|---|---|
| `haisom_collaborate` | Answer locally first, then optionally consult Codex, a compatible API or the calling MCP client |
| `haisom_rea` | [Inspect GameCube and Wii DOL headers](docs/rea.md) with the bundled REA parser and Node.js 24 |
| `haisom_delegate` | [Search PS2-to-Wii-Recomp software and reports](docs/recomp.md) when that optional workspace is available |

The separate [MCP Brasil integration](docs/mcp-brasil.md) accesses online
data. It has its own dependencies and editor settings. Leave it disabled
when working offline.

## Read a public page with a citation

Web access is off by default. Preview a URL offline with `--fetch` alone.
To retrieve it once, use a normal interactive terminal and confirm the
exact URL when prompted. This works without loading a model.

```powershell
python main.py --online --fetch https://example.org/
```

For questions about a page, start `python main.py --online` and use
`/fetch https://example.org/` in chat. The local model can use the
excerpt. Each read needs its own confirmation. See [Phase 9](docs/phase9.md)
for the supported URLs, privacy limits and verification steps.

## Use a GitHub App

The [GitHub Apps guide](docs/github.md) includes registration links for
interactive access and read-only jobs. With your app installed, use
`python main.py --online --github OWNER/REPO` to sign in, inspect issues,
commits and checks, or preview a comment, new branch or pull request.
Each write needs separate approval in the terminal. A separate app can
run unattended reads with `--read` and return JSON. Both modes are off
by default and run without a model.

## Pair a companion on a private network

The optional [Phase 8 desktop companion](docs/phase8.md) can check a
status you publish and receive short messages with delivery receipts.
It works without internet or a model. Only an explicit `--lan serve`
starts the companion gateway. It listens on this PC alone by default.
Run `python -S -B -m scripts.check_companion` to try both ends with
temporary identities. Setup needs OpenSSL 3 on your PATH.

## Updating from an earlier checkout

A previous checkout named `HM-AI-Agent` can be renamed in place to
`hAIsom-Agent`. Close running sessions and back up `.local` first.
Update the remote with `git remote set-url origin https://github.com/Haisom/hAIsom-Agent.git`.
Regenerate your MCP settings, use the new `haisom_` tool names and change
any `HM_PEER_` environment variable prefix to `HAISOM_PEER_`. Older
tool names and the old connector entry point remain accepted for
compatibility. Moving to another drive, Windows login or new folder
identity can change which project notes are available.

## Test and contribute

```powershell
python -S -B -m unittest discover -s tests
```

The suite uses temporary projects and synthetic inputs. Live model
checks are separate. See the [command guide](docs/guide.md) and
[collaboration checks](docs/collaboration.md#verification). For ordinary
bugs, [open an issue](https://github.com/Haisom/hAIsom-Agent/issues)
with a minimal example. [Report vulnerabilities privately](SECURITY.md).

## Credits

Created by [Haisom](https://github.com/Haisom). hAIsom uses
[llama.cpp](https://github.com/ggml-org/llama.cpp) and
[Qwen2.5-Coder](https://github.com/QwenLM/Qwen2.5-Coder) for local inference.
The bundled [REA modules by morluto](third_party/rea/README.md) retain
their [MIT license](third_party/rea/LICENSE). Downloaded models, runtimes
and optional services have their own licenses and terms.
