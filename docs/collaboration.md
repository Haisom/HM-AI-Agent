# Two-way AI collaboration

Use `haisom_collaborate` from an AI client or `/collaborate` in hAIsom chat. This
feature is for short, self-contained public questions. The original hAIsom
chat, notebook, local tools, `haisom_delegate` and `haisom_rea` keep their offline
behavior. hAIsom starts no background worker or network listener for this feature.

## Choose the answering AI

The operator chooses a single fallback when starting the process. An
incoming prompt cannot change the provider, endpoint, model or call limit.

| Startup option | Behavior when hAIsom needs help |
|---|---|
| `--peer offline` (default) | Return the local answer and mark any uncertainty |
| `--peer codex` | Ask the signed-in Codex CLI in a separate ephemeral session |
| `--peer client` (MCP only) | Send a sampling request back to the requesting client |
| `--peer compatible` | Ask the configured Chat Completions service |

hAIsom uses its calculator for arithmetic. Other questions use the selected
offline Qwen model. hAIsom asks for a structured answer and an uncertainty
decision. On uncertainty hAIsom sends the original question to the selected
peer once and returns its answer. A confident local answer avoids the
call. Models can be confidently wrong. Request a review for a second
opinion. hAIsom keeps an exact calculation if a reviewer disagrees.

The CLI and MCP worker use the same logic. In chat the local model stays
loaded. One-shot and MCP questions release the local model after the
local step. If inference is unavailable, busy or malformed, hAIsom reports a
local failure and withholds the question. A peer failure returns the
available local answer and a warning. There is no automatic retry or
switch to a different provider. External answers are unverified text.
hAIsom treats them as untrusted evidence for a follow-up in chat and never
executes them.

## Start hAIsom

From the checkout, try the following. The calculation needs no model.
The review example can use a real Codex call and incur usage.

```powershell
python -S -B main.py --collaborate "23 * 31" --json
python -S -B main.py --peer codex --collaborate "23 * 31" --review --json
python -S -B main.py --peer codex --peer-status --json
python -B main.py --peer codex
```

Inside that chat try the following.

```text
/collaborate status
/collaborate Why can a cache with a high hit rate still slow a compiler?
/collaborate --review What makes a timing comparison inconclusive?
/reset
```

Codex requires a compatible installed `codex` executable on PATH and an
existing login. hAIsom sends the question on standard input, requests a
read-only ephemeral run in an empty temporary directory and disables
web search, shell, subagents, apps, hooks, plugins and memory reads.
The CLI uses its own authentication. The worker requests low effort and
a short answer. It does not resume a desktop conversation. A CLI session
can consume thousands of context tokens even for a very short response.
Use `--json` to see provider-reported usage when available. This feature
requires no subscription for offline use.

## Connect another AI over MCP

Print the snippet matching the client's JSON layout. Merge the generated
entry into its local settings and reload the server. Allow a tool timeout
of about 300 seconds for local CPU inference and a possible peer request.
Add `--root` with a local folder to scope the existing REA and project tools.

```powershell
python -I -S -B haisom_connector.py --config mcpServers --peer client
python -I -S -B haisom_connector.py --config servers --peer client
```

A client using `--peer client` must advertise `capabilities.sampling` at
initialization and handle `sampling/createMessage` during a tool call.
hAIsom requests one text answer, up to 160 tokens, with `includeContext` set
to `none`. The client can decline or require human approval. A client
without sampling can use `--peer codex` or `--peer compatible` on the
server instead. For a client with a tool allowlist, add `haisom_collaborate`.
Keep the same transport and restart the server after changing flags.

Example tool arguments for an ordinary request and an explicit review follow.

```json
{"question":"23 * 31"}
```

```json
{"question":"23 * 31","review":true}
```

The text result contains JSON. Check `state`, `source`, `answer` and
`attempts`. An external opinion is labeled `advisory`. A review of exact
arithmetic also includes `advice` and a strict text comparison in `agrees`.
When `cached` is true the current request consumed no peer call. A held
request or unavailable service sets the MCP error flag and returns details.
Keep repeated requests sequential on a sampling connection. During a
return request hAIsom answers pings and refuses nested tool calls.

## Local or remote compatible service

Point hAIsom at a running service that accepts the Chat Completions message
format. Use a numeric loopback address for local HTTP. Non-loopback
destinations require HTTPS. The fixed path is `/v1/chat/completions`.
hAIsom does not follow redirects. The following example assumes the indicated
local server and model already exist.

```powershell
$env:HAISOM_PEER_URL = "http://127.0.0.1:1234/v1/chat/completions"
$env:HAISOM_PEER_MODEL = "local-model"
python -S -B main.py --peer compatible --collaborate "6 * 7" --review --json
```

If required, provide `HAISOM_PEER_API_KEY` to the process through a trusted
secret manager. Keep it out of configuration snippets and questions.
For MCP configure these variables in the server's launch environment.
hAIsom accepts a complete assistant text reply and rejects tool calls.
Use only a service you trust with the question and credentials.

## Privacy and usage controls

- Only public questions belong in this channel. hAIsom sends the question
  plus a fixed instruction. It does not attach a local draft, notebook,
  transcript, file, game image or workspace report. The client and provider
  can have independent policies and logging. A pattern check blocks common
  paths, keys, email addresses and credential markers before escalation.
  It cannot identify every secret.
- Each question is a single line up to 480 characters. hAIsom retains up to
  16 successful answers in memory per coordinator. `/reset` or restarting
  clears them. A review and an ordinary request have separate cache entries.
  hAIsom clips each advisory answer to 900 characters.
- The default budget is four attempts per UTC day. Set `--peer-limit N`
  from 1 to 100 at startup. All instances in the hAIsom checkout count against
  the same tally, including failed, local endpoint and sampling attempts.
  Each process compares the shared tally to its configured limit. The
  limit counts requests, not billable tokens. Explicitly select `offline`
  to disable every outbound path.
- A private SQLite file at `.local/peer-usage.sqlite3` tracks the UTC day,
  provider, random reservation ID and expiry. It stores no prompt or
  answer. A single active reservation prevents a call loop across local
  workers. Codex receives a recursion guard. Expired reservations recover
  after a crash. The Codex process and sampling wait have 90-second
  timeouts. The compatible HTTP connection uses a 90-second socket timeout.
  These limits still allow additional provider-side usage.

## Verification

```powershell
python -S -B -m unittest discover -s tests -p test_collaboration.py
python -S -B -m scripts.check_collaboration
python -S -B -m unittest discover -s tests
```

The unit tests use synthetic questions, a loopback fixture and simulated
CLI events. The live offline drill needs the installed 1.5B model. It uses
one llama.cpp instance for both local roles, checks the MCP round trip,
and keeps test counters separate. It does not invoke Codex. A live Codex
review is a separate opt-in test using the example above.
