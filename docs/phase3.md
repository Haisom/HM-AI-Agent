# Phase 3 local tools and filesystem intelligence

## Start here

In PowerShell, change to the HM-AI-Agent repository. For a fast inspection
that never loads a language model, run

```powershell
python main.py --tool "project"
python main.py --tool "read pyproject.toml 5:11"
python main.py --tools
```

Use `--root "C:\MOSIAH\HM-AI-Agent"` to select a specific local folder.
The default is the folder containing main.py. Select the smallest trusted
project folder that contains the files you need. Use relative paths inside
the session. File paths can contain spaces. Both slash styles work.

For a conversation, start `python main.py` and try this sequence.

```text
/project
/find *.py
/search class Conversation:
/outline src/application/chat.py
/read src/application/chat.py 26:34
What does the constructor check?
/explain src/infrastructure/tools/system_time.py 1:5
/reset
/exit
```

The application displays deterministic results immediately. The latest
project result is available to the next ordinary question. Another inspection
replaces that pending result. The local clock and date leave it unchanged.
A rejected command or starting a paste discards the pending result.
After a successful answer the excerpt is part of normal session history.
Use `/reset` to clear the history, pending excerpt and comparison baseline.
The terminal may retain previous output in its scrollback.

The model sees up to the first 1,400 characters of a result, shortened
further when needed to fit the token budget. The CLI identifies the source
when passing the excerpt to the model. For precise questions select a small
range. A model answer can be inaccurate. Check the numbered source lines.
Only the user's command line reaches the tool parser. Tools never run as
a consequence of model output, pasted text, file content or a search hit.

## Commands and limits

| Request | Behavior |
|---|---|
| `/project` | Count visible files and bytes, show common extensions, key files and local Git HEAD when available. Subsequent complete checks compare visible paths, sizes and modification times. |
| `/ls [folder]`, `/tree [folder]` | List one level or recursively list paths. Empty argument selects the project root. |
| `/find pattern` | Case-insensitive substring or wildcard matching against names. Use a slash in a pattern to match relative paths. |
| `/search text` | Case-insensitive literal search across readable text. Reports path, line number and a short excerpt. |
| `/info path` | Report type, file size and local modification time. |
| `/read path [N:M]` | Numbered lines. The range starts at 1, includes both endpoints and defaults to the first 80 lines. |
| `/outline path` | Approximate declaration locations for Python and common C-style languages, or Markdown headings. Uses text patterns and can miss declarations or match comments. |
| `/explain path [N:M]` | Ask the local model about the excerpt. Requires chat or `--ask`. |
| `/time`, `/date`, `/calc (25+5)*2` | PC clock, local date and arithmetic. Decimal floats use Python rounding. Only numeric literals, parentheses, unary signs and +, -, *, /, //, % are accepted. Maximum 120 input characters and magnitude 10^100. |

Use `/help` in either interactive mode. In `--tools` and `--tool` the slash
is optional. Unrecognized actions return an error. Single-tool failures
exit with code 1. In chat, text outside the explicit commands and recognized
English and Portuguese phrases is ordinary model input. For predictable
results use the slash commands. Use `/paste` for literal text matching a
command. End a paste with `/end` on its own line.

Project status compares in-memory snapshots. It does not inspect the Git
index, report staged changes or contact remotes. Edits that preserve file
size and timestamp can go undetected. A missing path may also have become
inaccessible. A partial scan never replaces the comparison baseline.
Only a regular local .git/HEAD is considered for the branch line. Linked
worktrees with a .git pointer file are not followed.

Scans examine at most 5,000 entries and 16 directory levels. The display
limit is 80 matches or 12,000 characters, plus headings and notices.
Search has a 24 MiB read budget. Text files must be at most 1 MiB, use
UTF-8 or BOM-marked UTF-16, and contain no NUL characters. Unavailable or
excluded entries are counted. Narrow large scans with a smaller root.

## Local access boundaries

The project reader rejects drive roots, network shares, non-fixed Windows
drives, parent traversal, absolute item paths, Windows device names,
alternate streams, junctions, symbolic links, hard-linked files and offline
placeholders. Dot paths, common cache and build directories, private
runtime state and many credential-like filenames are excluded. See the
[reader policy](../src/infrastructure/tools/workspace.py) for the exact
list. The reader does not interpret .gitignore or detect every possible
secret in an otherwise ordinary file. Keep sensitive material outside
the selected folder. The path checks are for trusted local projects and
do not provide OS isolation against a hostile process changing directories
concurrently.

The tools have no write, execution, browser, MCP, network or administrator
actions. Normal Python startup may generate bytecode caches in the agent's
own source tree. Use `python -B` to suppress these. Local inference uses
the [Phase 2 loopback setup](phase2.md). The model and engine credits are
in the [Phase 1 report](phase1.md).

## Verification on the HM laptop

Use a single model at a time. Run these from the repository root.

```powershell
python -S -B -m unittest discover -s tests -v
python -S -B -m scripts.check_tools 3 1.5 7
python -S -B -m scripts.check_chat 3
```

* 36 automated tests passed on Windows with Python 3.12.10. These include
  real CLI subprocesses, UTF-8 and UTF-16 files, a real Windows junction
  and hard link, simulated remote drive and in-flight file changes, folder
  replacement, limits, unsupported actions, evidence handling and rejection
  without model fallback. The filesystem fixtures are temporary and local.
* Qwen2.5-Coder 1.5B, 3B and 7B each answered **hm-ai-agent** from
  pyproject.toml and **2048** from the runtime source. Each session
  rejected an out-of-project path and an unknown action, retained one
  process through reset and exited without leaving its server running.
* The default 3B model also passed the earlier chat recall, overflow and
  reset checks. A separate `--ask "/explain src/infrastructure/tools/system_time.py 1:5"`
  correctly described the local clock helper and its output format.
* The inspection tests checked for unintended subprocesses, sockets and
  changes to fixture metadata. The live checks rejected non-loopback
  Python connections, used disabled proxy destinations and inspected
  server sockets before and after the conversation. Only loopback was
  observed. Network adapters remained enabled. These checks do not
  constitute continuous packet capture or a system-wide network block.
