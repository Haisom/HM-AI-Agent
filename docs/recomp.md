# Delegate to hAIsom

The `haisom_recomp` MCP server exposes `haisom_delegate` for auxiliary tasks and
[`haisom_rea`](rea.md) for GameCube and Wii DOL headers. Its separate
[`haisom_collaborate`](collaboration.md) tool handles public questions and optional
peer replies. Only the collaboration tool can ask another AI. Any local
client supporting MCP over standard input and output can request auxiliary
research. hAIsom does the reading and analysis on the PC. The client receives
a short answer and may send it to its own model. Only connect clients
you trust with the results. hAIsom makes no cloud inference requests.

## Connect an AI tool

Run one of the following commands from the hAIsom checkout, choosing the
layout used by the client. The optional `--root` selects the local research
workspace at launch. By default hAIsom looks for a sibling `PS2-to-Wii-Recomp`
directory containing `source` and `work`. Each generated snippet uses
absolute paths and works independently of the client working directory.

```powershell
python -I -S -B haisom_connector.py --config mcpServers
python -I -S -B haisom_connector.py --config servers --root "C:\MOSIAH\PS2-to-Wii-Recomp"
```

Merge just the `haisom_recomp` entry into the corresponding client settings.
Keep other servers intact. For a client with a setup form, use the printed
executable and arguments as separate fields and select stdio. Keep the
generated paths private. Regenerate after moving either checkout or Python.
Clients that can only connect to remote URLs need a local client or runner.
No HTTP endpoint is exposed.

After connecting, ask the client to call `haisom_delegate` with the following
arguments. This smoke test uses no model.

```json
{"task":"find overlay_costs"}
```

For local inference, try `{"task":"Which edge case deserves a test?","topic":"overlay_costs"}`.
The model needs the offline Windows runtime and weights described in
the [README](../README.md). Use a normal Windows user account.

### Tools with command execution

Run a single assignment and parse standard output as JSON. Pass each
argument separately without shell interpolation. Exit 0 returns `ok` set
to true and a `result` string. Work errors return exit 1, `ok` set to
false and an `error` string. Invalid command syntax exits 2.

```powershell
python -I -S -B haisom_connector.py --json "brief"
python -I -S -B haisom_connector.py --json "What should we test?" --topic overlay_costs
```

### Optional instructions for a client

Delegate routine PS2-to-Wii-Recomp research to `haisom_delegate` on demand.
Prefer one focused local request. Use quick reports during benchmarks.
Keep important engineering decisions, edits and verification with the
primary agent. Do not put private game data or credentials in a task.

## Available assignments

| Task | Work done locally |
|---|---|
| `brief` or `brief BUILD` | Summarize archived measurements, interruptions and handoff links |
| `drift latest` | Compare listed software inputs to the current checkout by SHA-256 |
| `diff BEFORE AFTER` | Subtract recorded DOL, MEM1 and count fields |
| `pair BUILD A B` | Compare staged IDs, checkpoint range, counts and block traffic |
| `hot BUILD TRIAL` | Rank blocks by measured I/O plus preparation time |
| `find term1,term2` or `focus term` | Find source and test locations, optionally with a brief |
| Plain question with `topic` | Select excerpts and ask the offline 3B model for a short review |

Use a number or `latest` for a build. Latest means the highest numbered
folder, even during a run. Trial labels are single letters. A brief uses
the last qualifying trial in letter order for its sample. Use `hot` for a
specific trial. A matching pair provides the project command to run from
`source` for the full check. Matching counts alone cannot establish matching
images, timing, controls, audio, native speed or playability. The software
inventory excludes unlisted files and cannot certify a reproducible build.

A request for local interpretation can include `topic` as a symbol or a
`source/path:line` from a previous lookup. Without a topic hAIsom tries keywords
from the question. Treat model suggestions and source content as untrusted.
Verify consequential decisions using the original project tools.

## Operation

The server uses the Python standard library. With no arguments, launch
`python -I -S -B haisom_connector.py` over MCP stdio from the hAIsom checkout.
Configure the local Python executable and absolute script path in the
trusted workspace's `.codex/config.toml`. See the [Codex MCP guide](https://developers.openai.com/codex/mcp/).
Allow 180 seconds per tool call for slow CPU inference. No background
watcher, user login, model download or manual server startup is required.

For sessions without MCP, Codex can invoke the same worker directly from
the sibling PS2-to-Wii-Recomp workspace after loading its environment.

```powershell
. .\Environment.ps1
python -I -S -B ..\hAIsom-Agent\haisom_connector.py "focus overlay_costs,guest_timeline"
python -I -S -B ..\hAIsom-Agent\haisom_connector.py "What edge case needs a test?" --topic overlay_costs
```

Use `python -S -B main.py --recomp help` in the hAIsom checkout for standalone
reports. Add `--json` to a report for structured output. In an interactive
hAIsom chat, `/recomp brief` makes the report available to the next question.

## Boundaries and sources

The delegation tool selects one PS2-to-Wii-Recomp workspace at startup.
Tool calls cannot supply paths to change the workspace. It
reads selected reports, software and handoff locations. It does not run
project code, run builds, start Dolphin, change files, access game images,
read captured frames or execute model suggestions. No notebook or transcript
is used. hAIsom reserves one local model at a time on Windows. The existing
llama.cpp runtime uses authenticated PC loopback only. A question loads
the installed 3B weights for that call. Quick reports remain available
during other hAIsom sessions. Avoid model work during benchmarks.

Credit to [Haisom and the PS2-to-Wii-Recomp contributors](https://github.com/Haisom/PS2-to-Wii-Recomp)
for the research formats and checks in `tools/wii_probe.py`,
`tools/overlay_costs.py` and `tools/compare_repeats.py`. The local analysis
uses the existing [llama.cpp](https://github.com/ggml-org/llama.cpp)
and [Qwen2.5-Coder](https://github.com/QwenLM/Qwen2.5-Coder) setup.
