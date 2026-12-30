# hAIsom architecture review

This review records the state after Phase 2. [Phase 3](phase3.md) implements
the first delivery milestone, including replacement of the original substring
dispatcher with exact local commands and validated file requests.
[Phase 4](phase4.md) adds project memory, private lookup, checkpoints
and local retrieval. Automatic summaries remain future work.
[Phase 5](phase5.md) implements local task planning, progress and recovery,
source investigation and verified single-file edits.
[Phase 6](phase6.md) adds parser-driven repairs, recovery after a local
server exit, bounded alternative steps and explicit checkpoint restoration.
[Phase 7](phase7.md) implements local Windows inspection, verified layout,
priority and power changes with separate approval for elevation.
[Phase 8](phase8.md) implements the first paired gateway and desktop
companion. Both directions have been exercised on loopback. Physical
devices and remote control of system actions remain outside this milestone.
[Phase 9](phase9.md) adds optional, per-request public HTTPS reads with
source citations. Normal use stays offline.
[Phase 10](phase10.md) trains a local 1.5B routing adapter, measures it
against the original and verifies that disabling it restores the baseline.
[Phase 11](phase11.md) adds reviewed coding examples with source and
edge cases, model-free reuse and an offline comparison on new problems.
The table below remains a historical review of the earlier baseline.

## Decision for this laptop

Keep one Qwen2.5-Coder 3B process on the PC. Use the existing native
[llama.cpp engine](https://github.com/ggml-org/llama.cpp) for inference and
Python for conversation state, permissions, tests and adapters. A profile
should justify any new C++ component. Good candidates are a small Windows
helper with a stable API and a Wii homebrew client with tight memory limits.

In the [quieter 3B rerun](phase2.md), the four coding requests took
65.787 seconds of wall time. The sum of llama.cpp prompt and generation
timings was 65.772 seconds. Only about 15 ms fell outside those timers
across four requests. This comparison excludes model launch and uses
non-streaming benchmark prompts. It cannot predict the cost of future
retrieval or desktop actions. Rewriting the current Python caller offers
little room for faster generation. Language choice alone cannot improve
model reasoning.

The [reported Grok work](https://www.martincid.com/technology-sv/tech-ai/elon-musk-grok-4-8-c-cpp-rewrite-delay/)
concerned xAI's reinforcement learning and inference infrastructure. Its
hardware and software workload differ from an offline CPU assistant.

## What the checkout actually does

| Code | Finding | Priority |
|---|---|---|
| [Local model](../src/infrastructure/ai/local.py) | One loopback server per session with streaming and exact prompt counting. Starting a second terminal can load a second model. | Queue requests through one owner before adding clients. Preserve separate histories. |
| [Conversation](../src/application/chat.py) | Complete recent turns survive while the process is open. Dropped turns and earlier sessions cannot be searched. | Add an explicit memory store with recall tests. |
| [Time dispatcher](../src/agents/core.py) | Any text containing “time” triggers the clock, including “runtime error”. It is confined to the legacy tools loop. | Keep it out of any action path. Require exact tool names and validated parameters. |
| [Tool registry](../src/infrastructure/mcp/registry.py) | One local time tool. MCP server registration alone provides no task planner, permission checks or result verification. | Start with typed, read-only local actions and deterministic tests. |
| [Agent roles](architecture.md) | The planner, coder, reviewer and orchestrator folders describe intentions. They currently have no working implementations. | Run stages sequentially against one loaded model. |
| [Configuration](../pyproject.toml) | The MCP Brasil package is now optional. The [editor configuration](../.vscode/mcp.json) is independent of the CLI. | Keep network services opt-in. Keep credentials out of prompts, logs and memory. |

Everything below is a proposed design. Phase 2 starts no privileged
service or remote listener, sends no device commands and performs no training.

## 1. Improve accuracy before granting authority

The 3B model passed 8 of 16 small coding tasks. It missed the first
duplicate in binary search and mutated a list it was asked to preserve.
Use deterministic code for arithmetic, file checks, clocks, compilation
and tests. Give the model concrete evidence to interpret. For a change
request, gather the smallest relevant source excerpts, propose a diff,
test in an isolated working copy, and compare the result to the request.
Stop on repeated failures and retain an actionable error and checkpoint.
Use a bounded work queue with cancellation and a visible progress log.

Use Codex during development to produce reviewed examples, build fixtures,
inspect failing cases and compare candidate models. Save the resulting
code and tests locally. A Codex subscription is unnecessary at runtime.
Expand the benchmark with held-out project tasks in English and Portuguese,
multi-turn edits, ambiguous requests, tool selection, refusal of unrelated
instructions in files, memory conflicts and recovery after a failed action.
Track verified completion, latency, memory and unintended actions separately.
Keep the same test cases for each new quantization or model.

## 2. Give the assistant long-term memory

Local generation has no provider token quota. Each call still has a finite
context window, and CPU time, RAM and disk space are finite. Keep three
distinct kinds of state.

1. **Working context** holds recent turns and the current task. Reserve
   space for the reply before adding retrieved material.
2. **Project memory** holds approved facts, decisions, user corrections,
   source links, timestamps, project ID and scope in SQLite. This PC's
   Python successfully created an in-memory [SQLite FTS5](https://www.sqlite.org/fts5.html)
   table. Start with keyword search. Measure retrieval failures before
   loading another model for embeddings.
3. **Task records** hold checkpoints, changes, test outcomes and undo
   information. Store large artifacts separately with references. Retrieve
   only the relevant fragments, respecting the current user's permissions.

Start with opt-in `/remember`, `/recall` and `/forget`. Show the evidence
behind each recalled fact. A correction supersedes the previous value.
Deleting a fact also removes it from derived summaries and indexes. Keep
private, project and device scopes separate. Exclude passwords, API keys
and raw transcripts by default. Define retention and backup controls before
adding automatic summaries. Content retrieved from files or the web never
grants permission to act.

For example, a user can explicitly save a project's test command, close
the app, then recall that command a week later with its project and source.
The model needs only that one record in its prompt. Check that a second
project cannot recall it and that forgetting it survives another restart.

**Training** changes model behavior. Keep user-reviewed successful examples
in a separate dataset, remove secrets and duplicates, and reserve a test
split before training. Consider an offline [LoRA adapter, Hu et al.](https://arxiv.org/abs/2106.09685)
on a more capable machine for recurring behavior that retrieval fails to
solve. Check the base model license, tokenizer and runtime compatibility.
Compare quality, resource use and safety against the original, then retain
the option to unload the adapter. Do not train automatically on chats or on
the model's own unverified answers.

## 3. Windows automation and online work

Run the chat as the normal Windows user. The model may propose an action.
An independent policy check decides whether the user, device and target
are allowed to perform that exact action. Return evidence of the result.
Choose the least complicated reliable interface in this order.

1. Use application APIs, Windows APIs, file operations or known command
   line tools with explicit argument lists and scoped working directories.
2. Use [Microsoft UI Automation](https://learn.microsoft.com/en-us/dotnet/framework/ui-automation/ui-automation-overview)
   to select controls by name, type and supported operation. For web apps
   use documented APIs or the browser's accessibility tree.
3. Offer a visual fallback only when a program exposes no useful machine
   interface. Some windows, games, custom canvases and secure prompts
   cannot be operated reliably through UI Automation.

Give privileged operations a small separate helper with specific approved
actions. Show the exact change locally and use normal
[Windows UAC](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/user-account-control/how-it-works)
for elevation when needed. Keep the conversational process unprivileged.
No remote shell, arbitrary model-generated PowerShell, permanent admin
token or unattended approval of a security prompt. Verify results, redact
logs, provide undo where possible and record failures honestly.

Keep three independently controlled modes. Local-only mode needs no
external connection. Paired LAN mode can work without internet. Online
tools require explicit enablement, scoped credentials and a clear account
and destination. Preview external sends and irreversible changes. A web
page, message or retrieved document cannot authorize actions.

## 4. Two-way clients

The first implementation keeps the gateway separate from the model and
tools. A paired client can check a published status and acknowledge a
queued display message. The diagram shows the longer-term design.

```text
Phone / PC / Wii companion
       ⇅  paired connection, per-device permissions
PC gateway → policy check → task queue → single local model
       ⇅                         ⇅
Device-specific actions     local tools and memory
```

Keep llama.cpp on loopback. Add a separate gateway only for enabled
clients. Use an established authenticated transport, local pairing,
revocable identities, a separate session per user and request-level
authorization. Bind each request to its origin, target, action, arguments,
unique ID and expiry. Handle cancellation, duplicate deliveries, disconnects
and retries. Both ends validate actions against their own permissions.
See OWASP's [authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)
and [WebSocket security](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html)
guidance. Keep internet exposure disabled by default.

An example is a phone requesting the latest build status on the PC.
The PC reads the approved local result and sends a short summary to the
phone. A paired Wii running a companion can request the same summary.
If the Wii grants a display action, the PC can also ask the companion to
show a completion message and receive acknowledgement. The phone's
permissions do not transfer to the Wii. A network connection alone gives
no control of another machine.

Start with a desktop simulator and a small LAN status client. For Wii,
evaluate a C/C++ homebrew companion built with [devkitPro/libogc](https://github.com/devkitPro/libogc).
Validate the transport, memory footprint and certificate checks on actual
hardware before enabling sensitive actions. Use a trusted local bridge
if necessary. Do not assume background access after the homebrew client
exits or while an unrelated game runs. Every other device also needs a
compatible app or API and can expose only what its OS permits.

## Delivery order and acceptance tests

| Milestone | First working demonstration | Required failure case |
|---|---|---|
| Local tools | Get project status and inspect a selected file offline | Reject an out-of-scope path and unrecognized action |
| Durable memory | Recall a scoped decision after restart | A deleted or private fact does not reappear |
| Verified edits | Preview a patch and run a named test in an isolated copy | Restore the prior state after a failed test |
| Windows actions | Read an app state and perform one reversible operation | Denied elevation leaves the system unchanged |
| Paired LAN | PC and companion each request and acknowledge a permitted action | A revoked or replayed request has no effect |
| [Optional online tools](phase9.md) | Fetch an approved resource and cite it | Offline mode cannot contact the service |
| [Training experiments](phase10.md) | Compare a versioned adapter with the baseline | Roll back on regressions |
| [Reviewed coding examples](phase11.md) | Reuse a verified solution and measure transfer to new tasks | Reject changed inputs and omit weak matches |
