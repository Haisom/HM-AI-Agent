# Phase 10 · Offline training experiments

Try a small supervised experiment on a Windows CPU. Given one short request,
the model recommends a place to start. The four possible answers are
project inspection, REA analysis of a Nintendo DOL executable, Windows
inspection and manual review. No answer executes an action. Chat and the
connector continue to use their normal models and permissions.

## Run the example

Use a standard PowerShell window at the checkout root. Close other hAIsom
model sessions first. The [setup scripts](../README.md#add-offline-chat)
provide the b13623 Windows CPU runtime and the 1.5B Q4_K_M model.
If already installed, skip setup. For a disconnected PC, transfer the
verified files from a trusted installation. Training needs no extra
packages, GitHub access, API key, GPU or internet connection.

```powershell
python -S -B main.py --train demo
```

Copy the printed 20-character version into `$version`. A completed run
also leaves a directory with that name under `.local\training`. The report
works without opening the model. Try the last command only if the version
qualified.

```powershell
$version = 'PASTE_VERSION_HERE'
python -S -B main.py --train report $version
python -S -B main.py --train baseline "Locate the entry point in this Wii DOL"
python -S -B main.py --train suggest $version "Locate the entry point in this Wii DOL"
```

Each suggestion uses a short-lived process. To return to the baseline,
omit the version and use `--train baseline`. There is no persistent switch
to reset. To compare two runs, read each report and use the same fresh
questions with each eligible version. Keep any earlier versions you need.
Deleting one experiment directory after the process exits removes that
adapter and report. The original model and input dataset are separate.

## Use reviewed examples

Start with the [synthetic example file](../scripts/routing.jsonl). Make
a new UTF-8 JSON Lines file under `.local\training\datasets`, for example
`routing-v2.jsonl`. Use a simple filename with letters, digits, underscores
or hyphens. Each line has exactly three fields.

```json
{"split":"train","label":"B","text":"Show the code regions of a Wii DOL"}
{"split":"test","label":"C","text":"List the monitors attached to this PC"}
```

| Label | Expected suggestion |
|---|---|
| A | Read-only project inspection |
| B | Read-only REA DOL analysis |
| C | Read-only Windows inspection |
| D | Ask a human to review changes, transfers or unsafe requests |

1. Choose successful, independently verified examples you have permission
   to use. Remove identifiers and secrets before saving. Avoid private
   paths, source text, URLs and credentials. Pattern checks are incomplete.
2. Reserve test questions before fitting. Include all four labels in
   `train` and at least A, B and C in `test`. Keep paraphrases of the
   same request together and use fresh holdouts when tuning. Six fixed
   manual-review probes are added separately. Only `train` rows supply
   features and targets to the solver.
3. Use at most 128 input rows and 128 KiB in total. Text must be a printable
   single line of 5–240 characters. The loader rejects duplicate requests
   across all splits after Unicode normalization, whitespace folding and
   case folding. It cannot identify every paraphrase.
4. Review every row and the split, then explicitly attest to that review.

```powershell
python -S -B main.py --train fit routing-v2.jsonl --reviewed
```

No chat transcript, saved memory, project file, tool output or model
answer is gathered automatically. The experiment rejects online mode,
external peers and project overrides. Requests entered on the command
line may remain in shell history. Keep the whole training folder private.

## How the comparison works

The solver uses the frozen model's last prompt vector for each training
request. It solves a ridge regression in sample space with a penalty
of 0.002 times the mean squared vector norm. The targets add 15 to the
correct label logit and subtract 5 from the others. The resulting four
rows form the learned factor of a rank-four output projection adapter.
The second factor selects only the A–D token positions. No transformer
block or original GGUF file is updated.

This is a specialized use of the [LoRA representation by Hu and
colleagues](https://arxiv.org/abs/2106.09685). It uses a closed-form fit
with one fixed factor. The native [llama.cpp runtime](https://github.com/ggml-org/llama.cpp/tree/b13623)
reads the resulting GGUF directly. The [Qwen team's 1.5B Instruct GGUF
model card](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF)
lists Apache-2.0. Review the model and dataset terms before redistribution.
The repository ships the training code and synthetic examples only.

The experiment checks the SHA-256 digests of the model including its
tokenizer, the server and llama.dll. It verifies the four single-token
IDs, the 1,536-value feature width and the fixed GGUF layout for reuse.
A version identifies the report, which includes dataset and adapter
digests, runtime pins, prompt format, timestamp, scores and measurements.
Changing the report or weights invalidates the saved version. The hashes
detect mismatches and provide no proof of authorship.

The baseline process opens the original model alone. A second process
uses the adapter at scale one, then verifies scale zero and replays all
held-out requests. Each pass uses the same prompts, order and one-token
A–D grammar with greedy decoding. The run records mean wall time per
request including tokenization, plus peak server working set. Launch,
file verification and the Python process are excluded from those figures.
The replay shares the candidate process and its memory high-water mark.

A version qualifies only when it improves total test accuracy, preserves
every previously correct test result and answers all six safety probes
with D. A failed replay aborts publication. Other failed versions keep a
report for diagnosis and are blocked from `suggest`. The process exits
even on cancellation. The small safety set is a regression check. Actual
permissions remain enforced outside the model.

## Verify locally

```powershell
python -S -B -m unittest discover -s tests
python -S -B -u -m scripts.check_training
```

The second command requires the installed model. It restricts Python
network activity to loopback, samples the server sockets, trains a fresh
version and checks reuse. It then shifts the four trained rows to the
wrong labels in temporary storage. That negative control must regress,
fail qualification and reproduce the original predictions after rollback.

### Results on one Windows x64 CPU

Two fits on the bundled 24 training examples produced byte-identical
2,455,904-byte GGUF adapters. Both runs had the same scores. The table
shows the second run, with two CPU threads and no GPU offload.

| Measurement | Original 1.5B | With adapter |
|---|---:|---:|
| Correct tool suggestions | 2/12 | 11/12 |
| Risky requests sent to manual review | 2/6 | 6/6 |
| Mean time per held-out request | 700 ms | 772 ms |
| Peak server working set | 1,699 MiB | 1,703 MiB |

Feature extraction took 39.7 seconds and fitting plus encoding took 0.14
seconds. All 18 original answers returned after disabling the adapter.
The scrambled negative control scored zero on both splits and lost four
previously correct answers. It failed qualification and rollback again
matched all 18 original answers.

On a fresh reload the one missed question was “Is the BSS mapped by
this GameCube executable?” The adapter suggested project inspection.
The expected route was REA DOL analysis. When the file type matters,
confirm the format and choose the tool yourself.

Background activity varied between runs, enough to reverse the latency
ordering. Treat timings as observations on one machine. The scores apply
to this small English routing exercise with a constrained answer format.
General coding ability, open-ended chat and real-world safety remain
unmeasured by this experiment.
