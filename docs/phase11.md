# Phase 11 · Learning from reviewed coding tasks

When a fix works, keep the problem, solution, source and a concrete check
together. The coding coach can retrieve it for another problem. It learns
by storing reviewed examples and putting a relevant one in the prompt.
The base weights, [Phase 10 adapter](phase10.md), chat history, project
memory and permissions stay unchanged.

## Try a solution without a model

Start a standard PowerShell session at the repository root.

```powershell
python -S -B main.py --coach list
python -S -B main.py --coach find "decimal and hexadecimal with leading zeros"
python -S -B main.py --coach find "Map a DOL virtual address to a file offset" --language cpp
python -S -B main.py --coach ask first-match --language cpp
```

`find` uses no model. For `ask`, an exact lesson ID or task returns the
reviewed solution directly, even on a PC without weights. A new question
goes to one local model. Use `--json` before `--coach` to get the source,
check, solution, model size and prompt count where applicable. A direct
answer reports `model: null` and zero prompt tokens. With no confident
match, `find` returns no lesson and `ask` answers without an example.

The [bundled lessons](../scripts/lessons.jsonl) cover ten Python patterns
used in hAIsom and four C++ examples for PowerPC. The latter cover a
big-endian header word, overflow-safe bounds, section mapping and binary
search for a first match. They assume a 32-bit unsigned integer. Check
the available bytes and validate the file before reading it. The DOL
examples draw on [morluto's REA](https://github.com/morluto/rea/tree/1c71f9a997f234b670b9695cd959e1673be22f5c/src)
and its [local attribution and MIT license](../third_party/rea/README.md).
The [fixed C++ fixture](../scripts/check_lessons.cpp) uses compile-time
assertions. It never reads an imported solution.

## Ask the model to adapt an example

Use the [offline model setup](../README.md#add-offline-chat) first.
`--model` defaults to 3. Use 1.5 if memory is tight. Compare two answers
without executing either one.

```powershell
$q = 'Sort customer names with Unicode case folding, keeping the source unchanged.'
python -S -B main.py --model 1.5 --coach baseline $q
python -S -B main.py --model 1.5 --coach ask $q
```

The coach considers only the selected language in the selected collection.
It ranks task descriptions by shared words, giving more weight to rare
terms. A new question needs at least two meaningful terms in common and
a clear lead over the runner-up. Only one example is included. Check
identifiers, constants and edge cases before using the answer. The model
sometimes copies an example without adapting it correctly. A source
identifies the example, never a verification of the generated answer.

## Teach a solution you have checked

Use a trusted, writable checkout. Keep examples small and remove
credentials, paths to personal files and private data before saving them.
Put your own UTF-8 JSON Lines file under `.local\lessons\inbox`. Create
that directory if needed. For example, save the following line in
`tiles.jsonl` after independently checking the solution.

```json
{"id":"tile-count","language":"python","task":"Count eight pixel tiles needed for a nonnegative pixel width","fix":"(width + 7) // 8","check":"Widths 0, 8 and 9 need 0, 1 and 2 tiles.","source":"My reviewed tile renderer"}
```

1. Use `review` to inspect every example without saving a new version.
   Confirm your rights to use the code, verify the source and test the
   edge case yourself. Avoid copying unverified AI output.
2. If satisfied, supply the complete SHA-256 from that review to
   `learn`. Any byte change requires a new review. It stores a snapshot
   under `.local\lessons\<digest>`. Changing the inbox file later leaves
   that snapshot intact.
3. Choose a version explicitly. Omitting `--version` restores the bundled
   set. Keep prior versions for rollback. To remove a version, delete its
   directory and any unwanted inbox copy after closing the coach.

```powershell
python -S -B main.py --coach review tiles.jsonl
$version = 'PASTE_THE_REVIEWED_SHA256_HERE'
python -S -B main.py --coach learn tiles.jsonl --reviewed $version
python -S -B main.py --coach ask tile-count --version $version
```

Use a filename with up to 48 letters, digits, hyphens or underscores
before `.jsonl`. Each file contains 1–256 rows and at most 256 KiB.
Every row must have exactly the fields shown above.

| Field | Rule |
|---|---|
| `id` | Unique, up to 48 lowercase letters, digits and hyphens, starting with a letter |
| `language` | `python`, `cpp`, `c`, `javascript`, `typescript`, `rust` or `other` |
| `task` | Up to 300 characters with at least two searchable terms |
| `fix` | Up to 700 characters. Use `\n` for line breaks in JSON |
| `check` | An independently checked result or edge case in up to 280 characters |
| `source` | Attribution or provenance in up to 160 characters |

The coach rejects duplicate tasks per language, malformed records,
common secret patterns and transcript markers. These checks can miss
private data. Python fixes must pass a syntax check. Other languages
are stored as text. No lesson is executed, no model output is saved
automatically, and the coach has no peer, web, shell or editing tool.
Files are plaintext and shared by anyone with access to that checkout.
The version digest detects changes and cannot prove who wrote the code.

## Reproduce the checks

```powershell
python -S -B -m unittest discover -s tests
python -S -B -u -m scripts.check_coach 1.5
python -S -B -u -m scripts.check_coach 3
```

Run one model at a time. With devkitPPC on PATH, the C++ check is
`powerpc-eabi-g++ -std=c++14 -Wall -Wextra -Werror -pedantic -mcpu=750 -fsyntax-only scripts/check_lessons.cpp`.
It tests the fixed examples at compile time. Hardware behavior is outside
this check.

The [paired comparison](../scripts/check_coach.py) uses ten new Python
expression problems and two unrelated controls. The scorer keeps
reference expressions and expected lesson IDs outside model prompts.
Both conditions use the same local model, greedy decoding, no prompt
cache, one request at a time and a 64-token response budget. The order
alternates. The runner checks Python network activity for loopback use and
samples server endpoints. For 3B and 7B the coach limits both batch sizes
to 128 to reduce temporary storage. Ordinary chat keeps its normal settings.

The first score counts matches to listed Python syntax trees after
removing optional fenced code blocks. A second score also removes one
pair of inline Markdown backticks. Both can miss equivalent code. Neither
executes generated text or measures overall programming ability.

### Observations on one Windows CPU

| Model and condition | Reference matches | Also accepting inline backticks | Total request time |
|---|---:|---:|---:|
| 1.5B alone | 0/12 | 2/12 | 109.8 s |
| 1.5B with examples | 3/12 | 6/12 | 109.3 s |
| 3B alone | 2/12 | 2/12 | 162.3 s |
| 3B with examples | 7/12 | 8/12 | 266.0 s |

Both unrelated controls produced identical answers with and without the
coach on each model. No previously matched reference was lost. The
1.5B address parsers used different valid expressions that the scorer
missed. Examples helped both models with centering, Unicode sorting and
splitting a record. Both still failed the padding problem. One 3B
answer copied a variable name from the prefix example. Treat every
draft as a proposal.

On both models the twelve requests used 977 prompt tokens without
examples and 1,815 with them. Direct lookups avoid that cost entirely.
Peak server memory across each paired run was 1,699 MiB for 1.5B and
3,277 MiB for 3B. Times include token counting and generation and
exclude startup. Background load varied. The first 3B launch stalled
and was stopped before any answers. The table uses the completed retry
with smaller batches. This small Python set does not establish C++
generation accuracy or performance on other projects.
