"""Desktop policy and rollback tests using disposable, deterministic states."""
import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from unittest.mock import Mock, patch

from src.agents.orchestrator.tasks import Tasks
from src.application.tools import LocalTools
from src.application.windows import WindowsControls
from src.domain.project import ToolError
from src.domain.windows import ElevationRequired, Placement, Rect, SCHEMES, Window
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import chat


@unittest.skipUnless(sys.platform == "win32", "Windows utility startup")
class StartupTests(unittest.TestCase):
    def test_slow_window_timeout_and_process_exit(self):
        from src.infrastructure.tools import win32
        for elapsed, visible, alive, expected in [
                (12, [[], [5]], [258, 258, 258], True),
                (31, [[]], [258], False),
                (1, [[5]], [258, 0], False),
                (1, [], [0], False)]:
            with self.subTest(elapsed=elapsed, alive=alive), \
                    patch.object(win32, "_wait", side_effect=alive), \
                    patch.object(win32, "_utility_windows", side_effect=visible) as windows, \
                    patch.object(win32.time, "monotonic", side_effect=[0, elapsed]), \
                    patch.object(win32.time, "sleep"):
                self.assertIs(win32._wait_for_window(1, 42), expected)
                self.assertTrue(all(call.args == (42,) for call in windows.call_args_list))


class Backend:
    def __init__(self):
        self.items = {
            n: Window(n, 400+n, 321, 151, "demo.exe", "Demo",
                      Placement("normal", Rect(15*n, 50, 15*n+320, 250)), Rect(0, 0, 1000, 800), 32)
            for n in (1, 2)}
        self.calls = []
        self.active = SCHEMES["balanced"]
        self.denied = False

    def system(self):
        return "Windows test | RAM 5 GiB"

    def battery(self):
        return "AC 100%"

    def scheme(self):
        return self.active

    def schemes(self):
        return [SCHEMES["balanced"], SCHEMES["saver"]]

    def activate(self, old, new, elevated):
        self.calls.append(("plan", new, elevated))
        if self.denied and not elevated:
            raise ElevationRequired()
        if self.denied == "cancel":
            raise ToolError("Elevation cancelled")
        self.active = new

    def hold(self, display):
        self.calls.append(("hold", display))
        return object()

    def release(self, request):
        self.calls.append(("release", request))

    def launch(self, name):
        self.calls.append(("launch", name))
        return 572

    def windows(self):
        return list(self.items.values())

    def window(self, hwnd):
        if hwnd not in self.items:
            raise ToolError("Target closed.")
        return self.items[hwnd]

    def controls(self, hwnd):
        return {"Edit": 2}

    def foreground(self):
        return self.items[1]

    def mutate(self, item):
        n = item.target.hwnd
        self.calls.append((item.operation, n))
        self.items[n] = replace(self.items[n], **{item.operation: item.after})


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.api = Backend()
        self.desktop = WindowsControls(self.api, interactive=True)
        self.addCleanup(self.desktop.close)
        self.lines = []
        self.tasks = Tasks(LocalTools(Workspace()), emit=self.lines.append, windows=self.desktop)
        self.command = self.tasks.command

    def approve(self):
        self.command("/win approve " + self.desktop.pending.token)

    def test_reads_and_localized_plans(self):
        self.command("/plan status do Windows depois liste as janelas depois status da bateria")
        self.assertEqual(self.tasks.cursor, 0)
        self.command("/run")
        self.assertIn("RAM", self.tasks.evidence())
        self.assertIn("AC 100%", self.tasks.evidence())
        self.assertNotIn("demo.exe", self.tasks.evidence())
        self.assertIn("demo.exe", "".join(self.lines))
        self.command("/win foreground")
        self.assertIn("Edit (2)", "".join(self.lines))
        self.command("/win processes")
        self.assertIn("PID 401", "".join(self.lines))
        self.assertFalse(self.api.calls)

    def test_explicit_questions_only(self):
        self.assertTrue(self.command("How much RAM is available?"))
        self.assertIn("RAM", self.tasks.evidence())
        self.assertTrue(self.command("Qual o status da bateria?"))
        self.assertIn("100%", self.tasks.evidence())
        self.assertFalse(self.command("I remember that battery status"))
        self.assertFalse(self.command("please open a website"))
        self.assertFalse(self.api.calls)

    def test_approval_and_undo_are_single_use(self):
        before = self.api.items.copy()
        self.command("/task inspect window 1 then minimize window 1")
        self.assertFalse(self.api.calls)
        self.assertEqual(self.tasks.state, "win-review")
        old = self.desktop.pending.token
        self.assertNotIn(old, self.tasks.evidence())
        self.approve()
        self.assertEqual(self.api.items[1].placement.state, "minimized")
        with self.assertRaises(ToolError):
            self.command("/win approve " + old)
        self.command("/win undo")
        self.assertEqual(len(self.api.calls), 1)
        self.approve()
        self.assertEqual(before, self.api.items)
        self.assertEqual(len(self.api.calls), 2)
        with self.assertRaises(ToolError):
            self.command("/win undo")

    def test_no_implicit_authority_from_goal_input(self):
        for cmd in ("/task win approve 00000000", "/task win undo", "/task win open powershell",
                    "/task win system then read main.py", "/task win maximize 1 then win minimize 2",
                    "/task win open charmap then win power", "/win open mixer && shutdown",
                    "/win approve", "/win power\n/approve", "/win minimize 0",
                    "/win minimize 4294967296", "/win split 1 1", "/win priority 1 realtime",
                    "/win plan C:/evil", "/win awake 241", "/win awake 1 display /run",
                    "/win elevate", "/win open https://invalid.local", "/win open charmap.exe"):
            with self.subTest(cmd=cmd), self.assertRaises(ToolError):
                self.command(cmd)
        self.assertFalse(self.api.calls)

    def test_no_model_may_create_a_windows_step(self):
        self.tasks.model = Mock()
        for action in ("win-preview", "windows", "approve"):
            self.tasks.model.structured.return_value = {"action": action, "argument": "open mixer"}
            with self.assertRaises(ToolError):
                self.command("/task What could the app do?")
        self.assertFalse(self.api.calls)

    def test_pending_preview_compatible_with_pause_only(self):
        self.command("/plan list windows then win maximize 2")
        self.command("/step")
        self.assertEqual(self.tasks.state, "paused")
        self.assertIsNone(self.desktop.pending)
        self.command("/resume")
        self.assertIsNotNone(self.desktop.pending)
        with self.assertRaises(ToolError):
            self.command("/apply")
        self.command("/win cancel")
        self.assertIsNone(self.desktop.pending)
        self.assertFalse(self.api.calls)

    def test_token_expires_and_wrong_code_disarms(self):
        self.command("/win open charmap")
        original = self.desktop.pending
        with patch("src.application.windows.time.monotonic", return_value=original.expires):
            with self.assertRaisesRegex(ToolError, "expired"):
                self.approve()
        self.command("/win open charmap")
        other = self.desktop.pending.token
        with self.assertRaises(ToolError):
            self.command("/win approve " + ("12345678" if other != "12345678" else "00000000"))
        with self.assertRaises(ToolError):
            self.command("/win approve " + other)
        self.assertFalse(self.api.calls)

    def test_new_task_disarms_previous_approval(self):
        self.command("/win left 1")
        token = self.desktop.pending.token
        self.command("/task calc 6+8")
        with self.assertRaises(ToolError):
            self.command("/win approve " + token)
        self.assertIsNone(self.desktop.pending)
        self.assertFalse(self.api.calls)

    def test_noninteractive_cannot_change_anything(self):
        self.desktop.interactive = False
        self.command("/win minimize 1")
        self.assertNotIn(self.desktop.pending.token, "\n".join(self.lines))
        with self.assertRaisesRegex(ToolError, "local approval"):
            self.approve()
        self.assertFalse(self.api.calls)

    def test_saved_task_cannot_capture_handle_or_approval(self):
        memory = Mock()
        self.command("/win center 1")
        with self.assertRaisesRegex(ToolError, "session-only"):
            self.command("/save-task private", memory)
        memory.save_task.assert_not_called()
        self.command("/win history")
        self.assertNotIn("demo.exe", self.lines[-1])

    def test_target_reuse_changed_monitor_and_closed_window(self):
        original = self.api.items[1]
        for changed in [replace(original, started=324), replace(original, pid=6), replace(original, thread=55),
                        replace(original, kind="other"), replace(original, image="changed.exe"),
                        replace(original, area=Rect(0, 0, 800, 600)), None]:
            self.api.items[1] = original
            self.command("/win maximize 1")
            if changed:
                self.api.items[1] = changed
            else:
                del self.api.items[1]
            with self.assertRaises(ToolError):
                self.approve()
            self.assertIsNone(self.desktop.pending)
        self.assertFalse(self.api.calls)

    def test_split_success_and_full_reverse(self):
        before = self.api.items.copy()
        self.command("/win split 1 2")
        self.approve()
        self.assertEqual(self.api.items[1].placement.rect, Rect(0, 0, 500, 800))
        self.assertEqual(self.api.items[2].placement.rect, Rect(500, 0, 1000, 800))
        self.command("/win undo")
        self.approve()
        self.assertEqual(before, self.api.items)

    def test_split_checks_even_the_already_arranged_window(self):
        self.command("/win left 1")
        self.approve()
        self.command("/win split 1 2")
        self.api.items[1] = replace(self.api.items[1], placement=self.api.items[2].placement)
        with self.assertRaisesRegex(ToolError, "Target changed"):
            self.approve()
        self.assertEqual(len(self.api.calls), 1)

    def test_split_fails_on_second_and_rolls_back_first(self):
        original = self.api.items.copy()
        mutate = self.api.mutate

        def fail_second(change):
            if change.target.hwnd == 2:
                raise OSError("second blocked")
            mutate(change)

        self.command("/win split 1 2")
        with patch.object(self.api, "mutate", fail_second), self.assertRaisesRegex(ToolError, "Original state verified"):
            self.approve()
        self.assertEqual(self.api.items, original)
        self.assertEqual(self.api.calls, [("placement", 1), ("placement", 1)])
        self.assertFalse(self.desktop.previous)

    def test_failure_preserves_external_change(self):
        external = Placement("maximized", Rect(25, 25, 800, 500))

        def race(change):
            self.api.items[1] = replace(self.api.items[1], placement=external)
            raise OSError("window changed")

        self.command("/win minimize 1")
        with patch.object(self.api, "mutate", race), self.assertRaisesRegex(ToolError, "uncertain"):
            self.approve()
        self.assertEqual(self.api.items[1].placement, external)

    def test_priorities_and_stale_undo(self):
        self.command("/win priority 1 below-normal")
        self.approve()
        self.assertEqual(self.api.items[1].priority, 16384)
        self.api.items[1] = replace(self.api.items[1], priority=64)
        with self.assertRaisesRegex(ToolError, "Target changed"):
            self.command("/win undo")
        self.assertEqual(len(self.api.calls), 1)

    def test_no_explorer_or_elevated_priority_changes(self):
        for win in [replace(self.api.items[1], image="explorer.exe"), replace(self.api.items[1], priority=128)]:
            self.api.items[1] = win
            with self.assertRaises(ToolError):
                self.command("/win priority 1 idle")

    def test_power_plan_and_custom_plan_restoration(self):
        original = "35db0540-3441-4eb7-9cd4-8c1691e57116"
        self.api.active = original
        self.command("/win plan saver")
        self.approve()
        self.assertEqual(self.api.active, SCHEMES["saver"])
        self.command("/win undo")
        self.approve()
        self.assertEqual(self.api.active, original)
        with self.assertRaisesRegex(ToolError, "not installed"):
            self.command("/win plan performance")

    def test_admin_requires_fresh_consent_denial_keeps_system_unchanged(self):
        self.api.denied = "cancel"
        self.command("/win plan saver")
        first = self.desktop.pending.token
        self.approve()
        self.assertTrue(self.desktop.pending.elevated)
        self.assertNotEqual(first, self.desktop.pending.token)
        self.assertIn("powercfg.exe /setactive", self.tasks.status())
        self.assertEqual(len(self.api.calls), 1)
        with self.assertRaisesRegex(ToolError, "cancelled"):
            self.approve()
        self.assertEqual(self.api.active, SCHEMES["balanced"])
        self.assertIsNone(self.desktop.pending)
        self.assertFalse(self.desktop.previous)
        self.assertEqual(len(self.api.calls), 2)

    def test_admin_permission_only_for_explicit_plan(self):
        self.api.denied = True
        self.command("/win plan saver")
        self.approve()
        self.approve()
        self.assertEqual(self.api.calls[-1], ("plan", SCHEMES["saver"], True))
        self.command("/win minimize 1")
        with patch.object(self.api, "mutate", side_effect=ElevationRequired()), self.assertRaises(ToolError):
            self.approve()
        self.assertIsNone(self.desktop.pending)

    def test_apps_no_parameters_or_silent_close(self):
        for name in ("charmap", "mixer"):
            self.command("/win open " + name)
            self.approve()
            self.assertEqual(self.api.calls[-1], ("launch", name))
            with self.assertRaises(ToolError):
                self.command("/win undo")

    def test_lease_lifetime_and_stale_timer(self):
        self.command("/win awake 2 display")
        self.approve()
        old = self.desktop._request
        first = self.desktop._timer
        self.assertTrue(first.is_alive())
        self.assertEqual(self.api.calls, [("hold", True)])
        self.command("/win awake off")
        self.approve()
        self.command("/win awake 1")
        self.approve()
        self.desktop._expire(old)
        self.assertEqual(self.desktop._awake, (1, False))
        self.desktop._expire(self.desktop._request)
        self.assertEqual(self.desktop._awake, (0, False))
        self.desktop.close()
        self.assertEqual(sum(c[0] == "release" for c in self.api.calls), 2)

    def test_lease_limits_and_cleanup(self):
        for value in (0, -1, 241, True):
            with self.assertRaises(ToolError):
                self.desktop.keep_awake(value)
        self.desktop.keep_awake(1)
        with self.assertRaises(ToolError):
            self.desktop.keep_awake(1)
        self.desktop.close()
        self.assertEqual(self.api.calls[-1][0], "release")

    def test_no_replayed_launch_after_timeout(self):
        self.command("/win open mixer")
        with patch.object(self.api, "launch", side_effect=TimeoutError("timeout")) as start:
            with self.assertRaises(ToolError):
                self.approve()
            with self.assertRaises(ToolError):
                self.command("/resume")
            start.assert_called_once()

    def test_pasted_approval_does_not_execute(self):
        model, proc = Mock(), Mock()
        proc.poll.return_value = None
        model.count.return_value = 50
        model.reply.return_value = ("/win approve 12345678", "stop")
        inputs = ["/win minimize 1", "/paste", "/win approve 12345678", "/end", "/reset", "/exit"]
        with patch("src.interfaces.cli.chat.inference") as server, \
                patch("src.interfaces.cli.chat.WindowsControls", return_value=self.desktop), \
                patch("src.application.windows.secrets.token_hex", return_value="12345678"), \
                patch("builtins.input", side_effect=inputs), redirect_stdout(io.StringIO()):
            server.return_value.__enter__.return_value = model, proc
            chat("3", enabled=False)
        self.assertFalse(self.api.calls)
        model.reply.assert_called_once()
        self.assertIsNone(self.desktop.pending)


@unittest.skipUnless(os.name == "nt", "Windows APIs")
class NativeTests(unittest.TestCase):
    def test_cli_with_piped_input_is_preview_only(self):
        result = subprocess.run([sys.executable, "-S", "-B", "main.py", "--tools", "--no-memory"],
                                cwd=DEFAULT_ROOT, input="/win system\n/win awake 3\n/win approve 11111111\n/exit\n",
                                capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Windows build", result.stdout)
        self.assertIn("Preview only. Use chat", result.stdout)
        self.assertIn("No valid local approval", result.stderr)

    def test_normal_user_and_fail_closed_elevation(self):
        from src.infrastructure.tools import win32
        win32.require_standard_user()
        with patch.object(win32, "_identity", side_effect=ToolError("Elevated")):
            with self.assertRaisesRegex(ToolError, "Elevated"):
                win32.Windows()

    def test_invalid_hwnd_and_own_process_denied(self):
        from src.infrastructure.tools import win32
        with self.assertRaises((ToolError, OSError)):
            win32.Windows().window(0)
        with self.assertRaises(ToolError), win32._process(os.getpid()):
            self.fail()

    def test_native_approval_cancellation_uses_only_fixed_helper(self):
        import ctypes as c
        from src.infrastructure.tools import win32

        def decline(address):
            request = c.cast(address, c.POINTER(win32.Execute)).contents
            self.assertEqual(request.verb, "runas")
            self.assertEqual(request.file, str(win32.system_directory() / "powercfg.exe"))
            self.assertEqual(request.parameters, "/setactive " + SCHEMES["balanced"])
            c.set_last_error(1223)
            return False

        with patch.object(win32, "_execute", decline):
            with self.assertRaisesRegex(ToolError, "cancelled"):
                win32._power_helper(SCHEMES["balanced"])
            with self.assertRaises(ValueError):
                win32._power_helper("evil /setactive")
