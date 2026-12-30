# Security policy for hAIsom

## Report a vulnerability privately

[Open a private vulnerability report](https://github.com/Haisom/hAIsom-Agent/security/advisories/new)
for Haisom and the repository's security maintainers. You can also open
the repository's **Security** tab and choose **Report a vulnerability**.
GitHub provides [instructions for private reports](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately).

If the form is unavailable, open a public issue requesting a private
contact channel. Leave out the vulnerability details until you can
share them privately. Use regular issues for ordinary bugs and feature
requests.

Include as much of the following as you can safely share.

- The affected Git commit or release, Windows and Python versions, and
  whether you used chat, the CLI, an MCP client or an optional provider.
- The smallest steps that reproduce the issue in a disposable folder,
  preferably with made-up data. Describe the expected and actual behavior.
- The permissions needed, what could be read or changed, and whether the
  issue works with default settings.
- A redacted error message or small synthetic test if it helps.

Do not attach credentials, API keys, account data, real notebooks, full
transcripts, process dumps, game files or proprietary source. Never
upload your `.local` folder. Report exposed credentials after revoking
or rotating them with the issuing service.

## Supported code and response

The current `main` branch is the security maintenance target. Older
commits, forks and modified builds have no guaranteed backports. Include
your exact revision even if you cannot update safely.

The maintainer will use the private report to discuss reproduction,
impact and mitigation. Confirmed fixes should include a regression test
where practical. The maintainer may request more information or explain
why a report falls outside the project. This is a community project with
no guaranteed response or release deadline. Please coordinate disclosure
privately until affected users have guidance. Indicate whether you want
public credit.

## What to report

- A project path, link, hidden file, notebook or task that exposes data
  outside its intended scope or crosses Windows user or project boundaries.
- A model response, pasted text, saved record, project file, remote
  response or MCP request that causes an unauthorized edit, process
  launch, Windows action or elevation.
- A way to bypass preview, approval, cancellation or stale-file checks,
  or to send a prompt externally while collaboration is offline.
- Disclosure of secrets, private source or memory through diagnostics,
  model requests, client configuration or the local inference service.
- A companion that can read another device's update, repeat an action,
  bypass pairing or revocation, or reach system or model controls.
- A web read that contacts any host before approval, changes destination,
  accesses private addresses or treats a document as an authorized command.
- Unbounded delegation, unexpected provider charges, unsafe handling
  of malformed files or a failure to verify downloaded components.

Only test on systems and accounts you own or are authorized to assess.
Use synthetic inputs. Stop if a test exposes someone else's data or
could disrupt a shared system. Avoid destructive tests, bulk traffic and
real provider charges. For problems confined to a dependency or service,
use its own disclosure process. Tell this project privately if hAIsom's
integration is also affected.

## Operating safely

**Local data.** Run hAIsom as a standard Windows user. Select the
smallest trusted project with `--root`. Workspace checks reduce access
to sensitive files, but local software runs with your account's permissions.
Use Windows access controls and disk encryption where appropriate.
Saved notes and checkpoints are local SQLite data without application-level
encryption. `/reset` clears session history and leaves saved notes intact.
Terminal history, backups and third-party clients may retain copies.

**Changes and system control.** Review diffs before `/apply` and keep
independent backups. Undo is session-scoped. Review the exact target and
effect before approving a Windows change. An unexpected approval prompt
or Windows elevation request is a reason to cancel and investigate.
Explicit CLI options such as `--keep-awake` act immediately.

**AI connections.** Ordinary local inference uses an authenticated
loopback service. Keep it private. Collaboration defaults to offline.
Only enable `--peer` for trusted clients and providers. The collaboration
tool may forward the complete question on uncertainty or explicit review.
Pattern checks can miss secrets. A daily call limit is not a spending cap.
An MCP client sees tool results and may forward them according to its
own settings. Protect client configuration and provider environment
variables. Treat all model answers as untrusted suggestions.

**Offline training.** The [routing experiment](docs/phase10.md) reads
only the bundled examples or an explicitly selected, reviewed dataset.
Remove secrets and sensitive information before placing examples on disk.
Pattern checks can miss private data. Keep datasets, derived weights and
reports private. Anyone able to replace local code or write the whole
experiment directory can forge a new version. Use only versions you
created on a trusted installation. Command arguments can appear in shell
history. Suggestions never authorize actions or grant tool access.

**Coding lessons.** The [coding coach](docs/phase11.md) is opt-in.
It stores explicitly reviewed examples as plain text in the checkout.
Anyone with access to those files may read them. Keep private information
out of examples and shell commands. Verify the source, license, solution
and edge cases yourself. The review digest binds the import to the bytes
you inspected. It cannot establish correctness or authorship. Python
snippets receive a syntax check only. The coach never runs saved snippets
or generated answers. A generated answer can still be unsafe or wrong.
Check it before using it. An external caller can retain any returned data.

**Public web reads.** The [web tool](docs/phase9.md) starts disabled.
Enable it with `--online` only when needed. Review the full host and path
before approving a read. Even a GET can trigger an action on a poorly
designed site. Never put personal information, credentials, signed links,
or private project details in a URL. The resolver learns the hostname
and the site receives the request path and your network address. A local
firewall and trusted DNS and certificate settings are still important.
Treat page text and model interpretations as untrusted. Check the
printed source yourself before acting on an answer.

**GitHub Apps.** Use [separate apps](docs/github.md) for interactive
access and unattended reads. Install only on intended repositories.
Verify the app and account before authorizing a device code. Never
share device codes, app private keys or access tokens. Run installation
jobs from a trusted checkout under a dedicated standard account with
a read-only app key. A process with access to the key can use the full
app permissions. Keep private reports out of logs. Review the account,
repository and payload for each write. Comments, branches and pull
requests may trigger workflows. If a key leaks, revoke it in GitHub
and check the app's installations and audit history.

**Paired devices.** Keep the [optional gateway](docs/phase8.md) on
loopback or a trusted private network. Never forward its port. Use a
trusted OpenSSL installation for setup. Check the full fingerprint on
the other device before granting access. Exchange only `device.crt`.
Your private key and pairing database in `.local/lan` are unencrypted
on disk. Keep them out of shared folders, logs, reports and source
control. Use short, non-sensitive messages. Stop the gateway and revoke
a lost identity on every remaining device. Replace compromised profiles
and pair again with fresh keys. Revocation cannot recall delivered data.

**Software supply chain.** Use the official repository and check the
download scripts and pinned hashes. Initial downloads, online providers
and optional MCP Brasil services have separate network requirements.
Do not run unreviewed checkout code with elevated privileges.

If you suspect an incident, stop the affected process, disable its
connector and any remote provider, and preserve only the minimum
redacted evidence needed for a report. Check changed files against a
trusted backup before resuming.
