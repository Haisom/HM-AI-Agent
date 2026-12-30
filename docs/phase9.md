# Phase 9 · Optional public web reads

hAIsom can read one public HTTPS document, show where it came from and
let the local model answer questions about the excerpt. No account,
API key, subscription or new Python package is required. Start a new
session without `--online` to return to the offline default.

For authenticated repository access, use the separate
[GitHub Apps client](github.md). Public web reads do not send GitHub
credentials or make GitHub changes.

## Try a single read

Run these commands separately in a normal interactive PowerShell window.
The first shows the destination, reports that web access is disabled and
returns a nonzero exit code. It does no DNS lookup. The second offers to
retrieve the same document.

```powershell
python main.py --fetch https://example.org/
python main.py --online --fetch https://example.org/
```

Review the exact GET destination. To approve once, type `fetch` followed
by the six characters displayed in that prompt, separated by one space.
Press Enter to cancel. A new prompt is required even for the same URL.
Piped input and redirected output cannot approve a request.

The report prefixes untrusted text with `|` and ends with the source URL,
the UTC time of retrieval and a SHA-256 digest of the complete response
body before text conversion. Use these fields to compare copies of a
document. The digest alone cannot establish the truth of a claim.

## Ask a question locally

Use `python main.py --online` with a local model. For a session that
only displays documents and runs local tools, use
`python main.py --online --tools`. The online flag makes approval
available. Starting the session does not fetch a page.

```text
/fetch https://example.org/
```

After approving the read in chat, ask “What is this domain used for?”
The terminal repeats the source before the answer, independently of
what the model generates. Check the cited page when accuracy matters.
The model sees the beginning of the excerpt, up to 1,400 characters
and less if needed to fit its context. The question and excerpt can
stay in session history. Use `/reset` to clear that history. No page
cache or automatic notebook entry is created. Terminal scrollback and
shell history can retain text or URLs.

## What leaves this PC

- The resolver sees the hostname. The site sees your network address,
  the host, the path and basic HTTP headers including `hAIsom/1`. Only
  enter public URLs. A path can itself contain a secret.
- The request has no body. hAIsom attaches no account credentials,
  cookies, chat history, project files or notebook contents. This direct
  client does not use browser sessions or HTTP proxy settings. If your
  network requires a proxy, leave the tool off.
- Only a local, interactive approval can start a read. The flag is
  incompatible with external AI peers, one-shot model prompts, tasks,
  LAN mode and other noninteractive tools. The companion and MCP
  connector have no web retrieval command. Existing opt-in provider,
  LAN and setup commands have their own network settings.
- A page cannot approve another read. The client never runs JavaScript,
  requests linked resources or passes page text to a command parser.
  The model can still misinterpret untrusted text. Never copy a command
  from a page or response without reviewing it.

## Accepted documents

Use lowercase ASCII public domain names over HTTPS on port 443, with
no explicit port. Simple paths support ASCII letters, digits and
`/ . _ ~ + -`. Omit usernames, IP literals, queries, fragments, encoded
characters and relative path segments. URLs are limited to 512 characters.

The client checks all resolved addresses and rejects private, loopback
and other nonpublic results. It connects to one checked numeric address,
verifies TLS using the requested hostname and accepts only HTTP 200.
There is no redirect or automatic retry. If a site redirects, review
the final public URL independently and request it explicitly.

The network deadline is 15 seconds. Uncompressed UTF-8 plain text,
Markdown, HTML and JSON up to 256 KiB are accepted. HTML is converted
to text without a browser. Layout and visibility can differ from a
rendered page. The report shows at most 3,200 characters and flags
clipped excerpts. Binary downloads, sign-in pages requiring credentials,
forms, search services and uploads are outside this feature.

## Verification

```powershell
python -S -B -m unittest discover -s tests -p test_web.py
python -S -B -m unittest discover -s tests
python -S -B -m scripts.check_tools 3
```

The [web tests](../tests/test_web.py) audit Python socket operations
in offline and piped modes. Disposable loopback HTTPS fixtures test
certificates, hostname checks, redirects, deadlines and request headers
with synthetic data. These TLS cases use the optional OpenSSL 3 command
for test certificate generation. No internet access is needed for the
suite. The last command separately exercises a locally installed 3B
model with synthetic web evidence and loopback-only connections.

For a live check, choose a small public document whose exact bytes
you already have. Run the one-shot command above with its HTTPS URL.
Check the URL and compare the printed digest to `Get-FileHash -Algorithm SHA256`
on an identical local copy. Line-ending conversion changes the digest.
See [SECURITY.md](../SECURITY.md) for reporting unexpected behavior.
