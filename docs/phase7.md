# Phase 7 · Windows automation and system control

Use a standard Windows account or a normal, unelevated terminal. The CLI
rejects an elevated token. The controls use native Windows APIs through
Python's standard library, with no downloads, remote listener, keystroke
simulation, screenshots or additional Python packages. The ordinary
[chat model](phase2.md) still uses the private local llama.cpp connection.

## Keep a long job running

To request two hours of idle sleep prevention, open a separate PowerShell
window and run the command below. It works while using Codex or another app.

```powershell
cd C:\MOSIAH\hAIsom-Agent
python main.py --keep-awake 120 --display
```

The duration is 1 to 240 minutes. The CLI requests system availability and,
with `--display`, display availability. Keep that terminal open. Press Ctrl+C
to release early. The request also ends at the deadline or process exit.
There is no startup task or permanent change to the power plan. Screen lock
and sleep are separate. This cannot override a security timeout, lid action,
administrator power policy or manual lock. Windows accepting a request
does not guarantee the computer will remain awake in all circumstances.

In an existing hAIsom terminal, enter `/win awake 120 display` and review the
approval prompt. Enter `/win power` after approval to see the remaining time.
Use `/win awake off` to preview early release. A session tracks only its
own request. Reset or exit releases it. No model is needed in `--tools` mode.

## Inspect and control Windows

```powershell
python main.py --tool "/win system"
python main.py --tool "/win power"
python main.py --tools
```

In chat or tools mode, start with `/win windows`. Use the number at the
start of a row as the window ID. A PID identifies the whole process. The
IDs in the examples below are placeholders. Inspect the target before making
a change. Switching to a terminal can make the terminal the foreground app.

| Command | Operation |
|---|---|
| `/win system` | Windows build, logical CPU count, uptime, available and total RAM, free and total system drive space |
| `/win power` | Power source, battery level, energy saver, current and selectable plans, this session's awake request |
| `/win windows` | Up to 40 eligible windows with app name, window ID, PID and visual state |
| `/win processes` | Eligible windowed apps grouped by PID, with a representative window and priority |
| `/win foreground` or `/win inspect 123` | Main window state, restore bounds, priority and counts of native control classes, up to 128 controls |
| `/win minimize 123`, `/win maximize 123`, `/win restore 123` | Change window state. Restore requests normal mode. |
| `/win left 123`, `/win right 123`, `/win center 123` | Arrange a window on its current monitor |
| `/win split 123 456` | Place two different windows on the same monitor side by side |
| `/win priority 123 below-normal` | Change CPU scheduling priority for that process and all its windows. Other accepted values are `normal` and `idle`. |
| `/win open charmap` or `/win open mixer` | Launch Character Map or Volume Mixer. Verify the new process image, PID and a visible main window. Close the utility manually. |
| `/win plan balanced` | Select a built-in power plan already installed. `saver` and `performance` also work when installed. |
| `/win history` | Inspect up to 20 recent operation outcomes held in this session |
| `/win cancel` or `/win undo` | Discard the pending change or preview reversal of the last reversible Windows action |

The agent also accepts “How much RAM is available?”, “List windows”,
“Qual o status da bateria?” and “Liste as janelas”. In chat, ask a follow-up
about system or power results. Window and process listings stay out of model
evidence. Window titles, control text, clipboard contents, executable paths
and command lines are not collected for display. Control class counts do
not describe every control rendered by modern or custom app frameworks.

## Plans and confirmation

```text
/plan windows status then win power then list windows
/step
/resume
/task inspect window 123 then maximize window 123
```

A Windows plan can contain observations and one final change preview.
Run Windows work separately from project edits. Standalone `--tool`,
`--ask`, `--task` and piped sessions can show previews. Only the interactive
local terminal can approve one. A new task replaces the pending preview.
Check the before and after values, then type the displayed `/win approve`
command within 90 seconds. Each random code is single-use and scoped to
one preview. A bad or expired code requires a fresh preview. Use `/tasks`
to inspect a pending operation.

The [policy](../src/application/windows.py) validates the selected operation
and arguments separately from the model. No Windows action is in the
model's planning schema. Retrieved text, pasted content and generated answers
cannot approve a change. Windows task handles and approvals cannot be saved
with `/save-task`. The short outcome history omits codes, paths, app names
and window IDs. Terminal scrollback can still contain details.

The [native adapter](../src/infrastructure/tools/win32.py) checks the desktop,
Windows session, user token, elevation, process creation time and window
identity. Windows may refuse access even for a visible app. Disabled,
cloaked, owned, protected or elevated targets and the shell desktop are
excluded. No arbitrary executable, URL, script, registry editor, force-quit
command, simulated input or remote-control mode is provided.

Before a change the agent rechecks the relevant state. It verifies the
result against Windows after the operation. A failed multi-window layout
attempts to restore changes still matching the agent's intended state.
If another app intervenes, inspect the result before trying again. Windows
may enforce minimum sizes or reposition a window. A saved undo lives only
in the current session, and it requires a fresh preview and approval.
Use `/win undo` for Windows changes and `/undo` for a project edit. Reset
and exit discard undo history without reverting layouts, priorities or plans.

### Administrator boundary

Only a power-plan change can request elevation. The first approval attempts
the native API with normal permissions. Access denial produces a separate
preview with the selected installed plan and exact operation. The second
approval may launch Windows' own `System32\powercfg.exe` with only
`/setactive` and a canonical plan GUID through standard Windows UAC.
The assistant never answers UAC or requests credentials. The Python agent
and inference server stay unelevated. Cancelling the preview or denying UAC
does not trigger another attempt. Check `/win power` if the helper times out.
An original custom plan may be restored by undo if it is still installed.

## Verification on Windows

```powershell
python -S -B -m unittest discover -s tests
python -S -B -m scripts.check_windows
python -S -B -m scripts.check_windows --apps
python -S -B -m scripts.check_tools 3
```

[The native test](../scripts/check_windows.py) creates a separate non-input
desktop, two temporary windows and a child process. It never switches the
user's displayed desktop. The optional `--apps` drill also launches both
utilities there. Close any existing copies before that optional drill.
The launcher gives a cold utility up to 30 seconds to show its window
and checks the original process throughout. It launches only once. If
verification times out, inspect the desktop before trying again.

The harness closes only the processes it created. It simulates access
denial and UAC cancellation, then reads the active power plan again.
The test never approves a real elevation or switches plans. Native checks reject
Python network use. For the model test, close other local model sessions
first. It restricts Python socket traffic to loopback and checks the
llama.cpp endpoints and process cleanup. These checks do not monitor
every process on the PC.
