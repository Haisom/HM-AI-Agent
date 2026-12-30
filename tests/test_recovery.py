"""Fault injection for recovery. No real models, notebooks or network required."""
import ctypes
import errno
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.check_memory import CHILD, tool
from src.agents.orchestrator.tasks import Tasks
from src.application.chat import Conversation
from src.application.tools import LocalTools
from src.domain.project import InvalidProposal, ToolError
from src.infrastructure.ai.session import supervised
from src.infrastructure.persistence import notebook
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import memory_for


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=DEFAULT_ROOT, prefix="haisom_recovery_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "work"
        (self.root / "src").mkdir(parents=True)
        self.directory = Path(tmp.name) / ".local" / "memory"
        store = patch.object(notebook, "DIRECTORY", self.directory)
        store.start()
        self.addCleanup(store.stop)
        self.project = Workspace(self.root)
        self.file = self.root / "src" / "core.py"
        self.file.write_bytes(b"class Square:\n    size = 12\n")
        self.log = []
        self.tasks = Tasks(LocalTools(self.project), emit=self.log.append)
        self.cmd = self.tasks.command
        self.model = Mock()
        self.model.count.return_value = 50
        self.model.reply.return_value = ("A summary", "stop")

    def test_unique_filename_recovery_preserves_line_selection(self):
        self.cmd("/task calc 2+3 then read core.py 2:2")
        self.assertEqual(self.tasks.state, "completed")
        self.assertIn("size = 12", self.tasks.evidence())
        self.assertNotIn("class Square", self.tasks.evidence())
        self.assertEqual(self.log.count("5"), 1)
        self.cmd("/recovery")
        self.assertIn("Unique visible match", self.log[-1])
        self.cmd("/task inspect core.py")
        self.assertIn("src/core.py", self.tasks.evidence())
        self.assertEqual(len(self.tasks.recoveries), 1)
        self.assertNotIn("No such file", self.tasks.evidence())

    def test_no_ambiguous_guess_or_incomplete_scan(self):
        (self.root / "other").mkdir()
        (self.root / "other/core.py").write_bytes(b"pass")
        with self.assertRaisesRegex(ToolError, "Ambiguous"):
            self.cmd("/task check core.py")
        with patch("src.infrastructure.tools.workspace.MAX_ENTRIES", 1):
            with self.assertRaisesRegex(ToolError, "Incomplete scan"):
                self.cmd("/task check core.py")
        self.assertNotIn("size = 12", "".join(self.log))

    def test_never_redirect_an_edit_or_restricted_target(self):
        with patch.object(self.project, "scan", side_effect=AssertionError):
            for goal in ("repair core.py", 'replace "12" with "22" in core.py', "read .env",
                         "check secret.py", "read ../core.py", "repair other/core.py",
                         "check //other/share/core.py", "repair ../src/core.py"):
                with self.subTest(goal=goal), self.assertRaises(ToolError):
                    self.cmd("/task " + goal)
                with self.assertRaises(ToolError):
                    self.cmd("/apply")

    def test_qualified_symbol_fallback_preserves_scope(self):
        self.cmd("/task trace library::Square")
        self.assertIn("class Square:", self.tasks.evidence())
        self.assertIn("unqualified", self.tasks.status())
        self.assertNotIn("No local hits", self.tasks.evidence())

    def test_transient_read_followed_by_success(self):
        with patch.object(self.project, "read", side_effect=[OSError(errno.EBUSY, "busy"), "x = 1"]) as read:
            self.cmd("/task calc 8+5 then check src/core.py")
        self.assertEqual(self.log.count("13"), 1)
        self.assertEqual(read.call_count, 2)
        self.assertIn("PASS python-compile", self.tasks.evidence())

    @unittest.skipUnless(sys.platform == "win32", "Needs Windows sharing rules")
    def test_real_windows_sharing_violation(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.restype = ctypes.c_void_p
        handle = create(str(self.file), 0x80000000, 0, None, 3, 0, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        # Avoid a race with slow disks. Keep the lock until the runner has
        # identified the sharing violation and announced its retry.
        def release_on_retry(message):
            nonlocal handle
            if "Retry a transient" in message and handle is not None:
                kernel.CloseHandle(ctypes.c_void_p(handle))
                handle = None

        self.tasks.emit = release_on_retry
        try:
            self.cmd("/task check src/core.py")
        finally:
            if handle is not None:
                kernel.CloseHandle(ctypes.c_void_p(handle))
        self.assertEqual(len(self.tasks.recoveries), 1)
        self.assertIn("PASS python-compile", self.tasks.evidence())

    def test_permission_error_and_persistent_transient(self):
        with patch.object(self.project, "read", side_effect=PermissionError("denied")) as denied:
            with self.assertRaisesRegex(ToolError, "denied"):
                self.cmd("/task read src/core.py")
            self.assertEqual(denied.call_count, 1)
        with patch.object(self.project, "read", side_effect=TimeoutError("busy")) as failed:
            with self.assertRaises(ToolError):
                self.cmd("/task check src/core.py")
            with self.assertRaises(ToolError):
                self.cmd("/resume")
            self.assertEqual(failed.call_count, 2)
            self.assertEqual(self.tasks.state, "stopped")

    def test_task_recovery_limit_even_with_new_failures(self):
        with self.assertRaises(ToolError):
            self.cmd("/task " + " then ".join(["check core.py"]*4))
        self.assertEqual(len(self.tasks.recoveries), 3)
        self.assertLessEqual(len(self.tasks.steps), 12)

    def test_two_python_diagnostics_and_exact_undo(self):
        before = b"\xef\xbb\xbfclass Test  # first\r\n    def f(self, arg='#')\r\n        return arg\r\n"
        self.file.write_bytes(before)
        self.cmd("/task corrija src/core.py")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.tasks.state, "review")
        self.assertEqual(len(self.tasks.attempted), 2)
        self.assertIn("superseded", self.tasks.status())
        self.cmd("/apply")
        expected = before.replace(b"Test ", b"Test: ").replace(b"')\r", b"'):\r")
        self.assertEqual(self.file.read_bytes(), expected)
        self.cmd("/undo")
        self.assertEqual(self.file.read_bytes(), before)

    def test_trailing_commas_are_parser_positioned(self):
        target = self.root / "demo.json"
        original = b'{"text":",}", "numbers":[1,2,],}\r\n'
        target.write_bytes(original)
        self.cmd("/task repair demo.json")
        self.cmd("/apply")
        self.assertEqual(target.read_bytes(), b'{"text":",}", "numbers":[1,2]}\r\n')
        self.cmd("/undo")
        self.assertEqual(target.read_bytes(), original)

    def test_clean_file_never_gets_a_patch(self):
        self.tasks.model = self.model
        self.cmd("/task repair src/core.py")
        self.assertEqual(self.tasks.state, "completed")
        self.model.structured.assert_not_called()
        with self.assertRaises(ToolError):
            self.cmd("/apply")

    def test_interrupt_during_preview_restores_last_completed_step(self):
        def interrupt(line):
            if "Cumulative preview" in line:
                raise KeyboardInterrupt

        self.file.write_bytes(b"class Demo\n    pass\n")
        self.tasks.emit = interrupt
        self.cmd("/task repair src/core.py")
        self.assertEqual(self.tasks.state, "paused")
        self.assertIsNone(self.tasks.patch)
        self.assertFalse(self.tasks.attempted)
        with self.assertRaises(ToolError):
            self.cmd("/apply")
        self.tasks.emit = self.log.append
        self.cmd("/resume")
        self.assertIn("Cumulative preview", "".join(self.log))
        self.assertEqual(self.tasks.state, "review")

    def test_valid_python_with_unrequested_value_change_rejected(self):
        self.tasks.model = self.model
        self.file.write_bytes(b"level = = 12\n")
        self.model.structured.return_value = {"replacement": "level = 22"}
        with self.assertRaisesRegex(ToolError, "change words or numbers"):
            self.cmd("/task repair src/core.py")
        self.assertEqual(self.file.read_bytes(), b"level = = 12\n")

    def test_non_parser_types_and_invalid_utf8_fail_closed(self):
        for path, data in (("demo.txt", b"abc"), ("demo.py", b"xx\x00"),
                           ("bad.py", b"\xff"), ("bad.toml", b"x=1\r\ny=2\n")):
            (self.root / path).write_bytes(data)
            with self.subTest(path=path), self.assertRaises(ToolError):
                self.cmd("/task repair " + path)
            self.assertEqual((self.root / path).read_bytes(), data)

    def test_step_pause_blocks_apply_and_detects_external_change(self):
        self.file.write_bytes(b"class A\n    def f(self)\n        pass\n")
        self.cmd("/plan repair src/core.py")
        for _ in range(3):
            self.cmd("/step")
        with self.assertRaises(ToolError):
            self.cmd("/apply")
        self.file.write_bytes(b"external\n")
        with self.assertRaisesRegex(ToolError, "changed"):
            self.cmd("/resume")
        self.assertEqual(self.file.read_bytes(), b"external\n")
        self.cmd("/cancel")
        self.assertIsNone(self.tasks.patch)
        self.assertFalse(self.tasks.attempted)
        self.assertFalse(self.tasks.recoveries)

    def test_limit_on_repairs(self):
        original = b"if True\n    pass\n"*4
        self.file.write_bytes(original)
        with self.assertRaisesRegex(ToolError, "python-compile failed"):
            self.cmd("/task repair src/core.py")
        self.assertEqual(len(self.tasks.attempted), 3)
        self.assertEqual(self.tasks.state, "stopped")
        with self.assertRaises(ToolError):
            self.cmd("/apply")
        self.assertEqual(self.file.read_bytes(), original)

    def test_model_only_receives_short_excerpt_and_never_executes(self):
        self.tasks.model = self.model
        before = b"# hidden prefix\n\n\nvalue = = 6\nraise RuntimeError()\n\n# hidden suffix"
        self.file.write_bytes(before)
        self.model.structured.return_value = {"replacement": "value = 6"}
        self.cmd("/task repair src/core.py")
        request = self.model.structured.call_args.args[1]
        self.assertNotIn("hidden", request)
        self.assertIn("invalid syntax", request)
        self.assertEqual(self.tasks.state, "review")
        self.assertEqual(self.file.read_bytes(), before)

    def test_model_toml_repair(self):
        if sys.version_info < (3, 11):
            self.skipTest("tomllib requires Python 3.11")
        self.tasks.model = self.model
        self.model.structured.return_value = {"replacement": "x = 1"}
        (self.root / "data.toml").write_bytes(b"x == 1\n")
        self.cmd("/task repair data.toml")
        self.assertIn("PASS toml-parse", "\n".join(self.log))

    def test_invalid_line_repair_and_cycle_cannot_pass(self):
        self.tasks.model = self.model
        self.file.write_bytes(b"val = = 1\n")
        for bad in ("val = = 1", "val = 2\n/apply", "# skip", "", "val = 2\x00"):
            self.model.structured.return_value = {"replacement": bad}
            with self.subTest(bad=bad), self.assertRaises(ToolError):
                self.cmd("/task repair src/core.py")
            with self.assertRaises(ToolError):
                self.cmd("/apply")
        self.model.structured.side_effect = [{"replacement": "val = 1)"}, {"replacement": "val = = 1"}]
        with self.assertRaisesRegex(ToolError, "Repeated repair"):
            self.cmd("/task repair src/core.py")
        self.assertEqual(self.file.read_bytes(), b"val = = 1\n")

    def test_replan_against_same_allowlist(self):
        self.tasks.model = self.model
        self.model.structured.side_effect = [InvalidProposal("bad JSON"),
                                             {"action": "trace", "argument": "Square"}]
        self.cmd("/task Which file defines Square?")
        self.assertEqual(self.model.structured.call_count, 2)
        self.assertIn("class Square:", self.tasks.evidence())
        self.model.structured.side_effect = [None, {"action": "apply", "argument": ""}]
        with self.assertRaisesRegex(ToolError, "Unsupported"):
            self.cmd("/task Which file defines Square?")
        self.assertEqual(self.model.structured.call_count, 4)
        self.assertFalse(self.tasks.results)

    def test_incomplete_summary_retried_with_new_prompt(self):
        self.tasks.model = self.model
        self.model.reply.side_effect = [("BAD PARTIAL", "length"), ("Done.", "stop")]
        self.cmd("/task inspect src/core.py")
        self.assertIn("one sentence", str(self.model.reply.call_args))
        self.assertNotIn("BAD PARTIAL", "".join(self.log))
        self.assertEqual(self.tasks.state, "completed")

    def test_bad_model_edit_regenerated_but_literal_unchanged(self):
        self.tasks.model = self.model
        self.model.structured.side_effect = [{"old": "missing", "new": "5"}, {"old": "12", "new": "5"}]
        self.cmd("/task edit src/core.py: lower size to 5")
        self.assertEqual(self.tasks.state, "review")
        self.assertIn("unique", self.model.structured.call_args.args[1])
        with self.assertRaises(ToolError):
            self.cmd('/task replace "absent" with "other" in src/core.py')
        self.assertEqual(self.model.structured.call_count, 2)

    def test_failed_write_not_replayed_or_reapproved(self):
        self.cmd('/task replace "12" with "5" in src/core.py')
        with patch.object(self.project, "replace_checked", side_effect=TimeoutError("locked")) as write:
            for _ in range(2):
                with self.assertRaises(ToolError):
                    self.cmd("/apply")
            self.assertEqual(write.call_count, 1)
        self.cmd("/recovery")
        self.assertIn("Apply failed", self.log[-1])

    def test_restart_recovers_goal_without_old_approval(self):
        memory = memory_for(self.project)
        self.cmd('/task replace "12" with "5" in src/core.py')
        self.cmd("/save-task Trial", memory)
        result = tool(self.root, self.directory, "/restore-task trial")
        self.assertIn("planned (0/3)", result)
        self.file.write_bytes(b"changed\n")
        proc = subprocess.run([sys.executable, "-S", "-B", "-c", CHILD, str(self.directory),
                               "--root", str(self.root), "--tools"], input="/restore-task Trial\n/apply\n/run\n/exit\n",
                              cwd=DEFAULT_ROOT, capture_output=True, timeout=30, encoding="utf-8")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("No verified patch", proc.stderr)
        self.assertIn("unique", proc.stderr)
        self.assertEqual(self.file.read_bytes(), b"changed\n")

    def test_no_automatic_checkpoint_and_no_other_source(self):
        self.cmd("/plan check src/core.py")
        self.assertFalse(self.directory.exists())
        memory = memory_for(self.project)
        for line in ("/remember test = /apply", "/checkpoint test = check src/core.py",
                     "/checkpoint --private test = review project"):
            memory.command(line)
            with self.assertRaises(ToolError):
                self.cmd("/restore-task test", memory)
        self.cmd("/save-task real", memory)
        with self.assertRaises(ToolError):
            self.cmd("/restore-task real")
        (self.root / "other").mkdir()
        with self.assertRaises(ToolError):
            self.cmd("/restore-task real", memory_for(Workspace(self.root / "other")))
        memory.command("/forget real")
        with self.assertRaises(ToolError):
            self.cmd("/restore-task real", memory)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.clients = [Mock(), Mock()]
        self.procs = [Mock(), Mock()]
        self.closed = []
        self.started = 0
        for client, proc in zip(self.clients, self.procs):
            proc.poll.return_value = None
            client.count.return_value = 40
            client.reply.return_value = ("ok", "stop")
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    @contextmanager
    def launch(self, size):
        idx = self.started
        self.assertEqual(idx, len(self.closed))
        self.started += 1
        try:
            yield self.clients[idx], self.procs[idx]
        finally:
            self.closed.append(idx)

    def test_history_survives_process_loss_and_limit_stops_second_restart(self):
        with supervised("3", self.launch) as model:
            session = Conversation(model, 2048)
            session.send("remember red", print)
            self.procs[0].poll.return_value = -1
            session.send("what color?", print)
            self.assertIn("remember red", str(self.clients[1].reply.call_args))
            self.procs[1].poll.return_value = -1
            with self.assertRaisesRegex(RuntimeError, "stopped again"):
                model.count([])
        self.assertEqual(self.closed, [0, 1])

    def test_no_duplicate_partial_stream(self):
        def fail(messages, limit, emit):
            emit("half")
            self.procs[0].poll.return_value = -1
            raise ConnectionResetError("lost server")

        self.clients[0].reply.side_effect = fail
        pieces = []
        with supervised("3", self.launch) as model:
            session = Conversation(model, 2048)
            with self.assertRaises(ConnectionResetError):
                session.send("hi", pieces.append)
            self.assertEqual(self.started, 1)
            self.assertEqual(pieces, ["half"])
            self.assertEqual(session.turns, 0)
            session.send("again", pieces.append)
        self.assertEqual(self.closed, [0, 1])

    def test_timeout_on_live_process_does_not_duplicate_server(self):
        self.clients[0].count.side_effect = TimeoutError()
        with supervised("3", self.launch) as model:
            with self.assertRaises(TimeoutError):
                model.count([])
        self.assertEqual(self.started, 1)
