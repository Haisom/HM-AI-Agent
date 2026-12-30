# Delegate to HM-AI-Agent

The `hm_recomp` MCP server exposes one tool, `hm_delegate`. Codex can use
it on demand for auxiliary research. The worker does the file reading and
analysis on this PC. Codex sees the request and a short answer. Those still
use Codex context. There is no separate cloud inference request from HM.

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
`source/path:line` from a previous lookup. Without a topic HM tries keywords
from the question. Treat model suggestions and source content as untrusted.
Verify consequential decisions using the original project tools.

## Operation

The server uses the Python standard library. With no arguments, launch
`python -I -S -B hm_connector.py` over MCP stdio from the HM checkout.
Configure the local Python executable and absolute script path in the
trusted workspace's `.codex/config.toml`. See the [Codex MCP guide](https://developers.openai.com/codex/mcp/).
Allow 180 seconds per tool call for slow CPU inference. No background
watcher, user login, model download or manual server startup is required.

For sessions without MCP, Codex can invoke the same worker directly from
the sibling PS2-to-Wii-Recomp workspace after loading its environment.

```powershell
. .\Environment.ps1
python -I -S -B ..\HM-AI-Agent\hm_connector.py "focus overlay_costs,guest_timeline"
python -I -S -B ..\HM-AI-Agent\hm_connector.py "What edge case needs a test?" --topic overlay_costs
```

Use `python -S -B main.py --recomp help` in the HM checkout for standalone
reports. Add `--json` to a report for structured output. In an interactive
HM chat, `/recomp brief` makes the report available to the next question.

## Boundaries and sources

The connector selects only the sibling PS2-to-Wii-Recomp workspace. It
reads selected reports, software and handoff locations. It does not run
project code, run builds, start Dolphin, change files, access game images,
read captured frames or execute model suggestions. No notebook or transcript
is used. HM reserves one local model at a time on Windows. The existing
llama.cpp runtime uses authenticated PC loopback only. A question loads
the installed 3B weights for that call. Quick reports remain available
during other HM sessions. Avoid model work during benchmarks.

Credit to [Haisom and the PS2-to-Wii-Recomp contributors](https://github.com/Haisom/PS2-to-Wii-Recomp)
for the research formats and checks in `tools/wii_probe.py`,
`tools/overlay_costs.py` and `tools/compare_repeats.py`. The local analysis
uses the existing [llama.cpp](https://github.com/ggml-org/llama.cpp)
and [Qwen2.5-Coder](https://github.com/QwenLM/Qwen2.5-Coder) setup.
