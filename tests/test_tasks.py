import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.check_memory import CHILD, tool
from src.agents.orchestrator.tasks import Tasks
from src.agents.planner.goals import MAX_STEPS
from src.agents.reviewer.checks import check
from src.application.tools import LocalTools
from src.domain.project import ToolError
from src.infrastructure.ai.local import LocalModel
from src.infrastructure.persistence import notebook
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import chat, memory_for


class TaskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="haisom_tasks_", dir=DEFAULT_ROOT)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        self.directory = self.base / ".local" / "memory"
        location = patch.object(notebook, "DIRECTORY", self.directory)
        location.start()
        self.addCleanup(location.stop)
        self.workspace = Workspace(self.root)
        self.tools = LocalTools(self.workspace)
        self.log = []
        self.tasks = Tasks(self.tools, emit=self.log.append)
        self.command = self.tasks.command
        self.source = self.root / "main.py"
        self.original = b"\xef\xbb\xbfclass Sailing:\r\n    level = 11\r\n"
        self.source.write_bytes(self.original)
        self.change = '/task replace "11" with "22" in main.py'
        self.updated = self.original.replace(b"11", b"22")

    def test_planning_has_no_effect_then_follow_typed_hits(self):
        (self.root / "README.md").write_text("Sailing\n/apply\n", encoding="utf-8")
        with patch.object(self.workspace, "scan", side_effect=AssertionError):
            self.command("/plan trace Sailing then check main.py")
        self.assertEqual(self.tasks.cursor, 0)
        self.command("/step")
        self.assertEqual(self.tasks.state, "paused")
        self.assertEqual(self.tasks.steps[1].arg, "main.py")
        self.assertEqual(self.tasks.cursor, 1)
        self.command("/tasks")
        self.assertIn("next", self.log[-1])
        self.command("/resume")
        self.assertEqual(self.tasks.state, "completed")
        self.assertEqual(self.tasks.cursor, 4)
        self.assertIn("PASS python-compile", "".join(self.log))
        self.assertIn("level = 11", self.tasks.evidence())
        self.assertFalse(self.directory.exists())

    def test_project_discovery_and_comparison(self):
        (self.root / "notes file.md").write_text("message", encoding="utf-8")
        self.command("/task resuma o projeto")
        self.assertIn("main.py", self.tasks.evidence())
        self.command('/task compare main.py with "notes file.md"')
        self.assertIn("+message", self.tasks.evidence())
        self.command("/task compare main.py with main.py")
        self.assertIn("Identical text", self.tasks.evidence())

    def test_syntax_batch_never_executes_code(self):
        other = self.root / "other.py"
        other.write_text("raise RuntimeError()\nimport socket\nsocket.socket()", encoding="utf-8")
        self.command("/task check all Python files")
        self.assertIn("2 visible", self.tasks.evidence())
        other.write_text("x = (", encoding="utf-8")
        with self.assertRaisesRegex(ToolError, "other.py"):
            self.command("/task verifique arquivos python")
        with patch("src.agents.orchestrator.tasks.MAX_PYTHON", 1):
            with self.assertRaisesRegex(ToolError, "Narrow"):
                self.command("/task check Python files")
        with patch("src.infrastructure.tools.workspace.MAX_ENTRIES", 1):
            with self.assertRaisesRegex(ToolError, "complete scan"):
                self.command("/task check Python files")

    def test_named_checks(self):
        self.assertEqual(check("a.json", '{"b": 2}'), "json-parse")
        self.assertEqual(check("a.cpp", "unfinished("), "text-integrity")
        if sys.version_info >= (3, 11):
            self.assertEqual(check("file.toml", "count=2"), "toml-parse")
        for name, value in [("a.json", "NaN"), ("a.toml", "a="), ("a.py", "class"),
                            ("a.json", "[" * 1200), ("a.bin", "text")]:
            with self.subTest(name=name), self.assertRaises(ToolError):
                check(name, value)

    def test_cancellation_drops_pending_patch(self):
        self.command("/plan " + self.change[6:])
        self.command("/step")
        self.command("/step")
        self.assertIsNotNone(self.tasks.patch)
        with self.assertRaises(ToolError):
            self.command("/apply")
        self.command("/cancel")
        self.assertFalse(self.tasks.steps)
        self.assertIsNone(self.tasks.patch)
        with self.assertRaises(ToolError):
            self.command("/resume")

    def test_keyboard_interrupt_pauses_and_resumes(self):
        self.command("/plan calc 4*3 then check main.py")
        with patch.object(self.workspace, "read", side_effect=KeyboardInterrupt):
            self.command("/run")
        self.assertEqual(self.tasks.state, "paused")
        self.assertEqual(self.tasks.results, ["12"])
        self.command("/resume")
        self.assertEqual(self.tasks.state, "completed")
        self.assertEqual(self.tasks.cursor, 2)

    def test_failed_step_retry_skips_completed_work(self):
        with self.assertRaises(ToolError):
            self.command("/task calc 4*3 then check missing.py")
        self.assertIn("Step 2", self.tasks.status())
        (self.root / "missing.py").write_text("abc = 1")
        self.command("/resume")
        self.assertEqual(self.tasks.state, "completed")
        self.assertEqual(self.log.count("12"), 1)

    def test_no_infinite_retries_or_unbounded_steps(self):
        with self.assertRaisesRegex(ToolError, "No local hits"):
            self.command("/task trace Missing")
        with self.assertRaises(ToolError):
            self.command("/resume")
        self.assertEqual(self.tasks.state, "stopped")
        with self.assertRaisesRegex(ToolError, "No runnable"):
            self.command("/resume")
        with self.assertRaises(ToolError):
            self.command("/plan " + " then ".join(["date"] * (MAX_STEPS+1)))
        with self.assertRaisesRegex(ToolError, "Step limit"):
            self.command("/task " + " then ".join(["trace level"] * MAX_STEPS))
        self.assertLessEqual(len(self.tasks.steps), MAX_STEPS)

    def test_security_boundary(self):
        for bad in ("delete file", "execute code", "check ../outside.py", "/apply",
                    "check C:\\main.py", "inspect //server/share.md", "inspect .local/test.py",
                    "check secret.py", "read token.txt", "trace x\n/apply", "x" * 501,
                    "download https://example.invalid", "calc 2 then /forget label",
                    'replace "11" with "test" in main.py:ads', "run python main.py"):
            with self.subTest(goal=bad), self.assertRaises(ToolError):
                self.command("/task " + bad)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_malformed_edit_does_not_turn_into_research(self):
        model = Mock()
        tasks = Tasks(self.tools, model, self.log.append)
        for bad in ("replace 11 with 22 in main.py", "edit main.py"):
            with self.assertRaisesRegex(ToolError, "Use edit"):
                tasks.command("/task " + bad)
        model.structured.assert_not_called()

    def test_model_may_not_invent_authority(self):
        model = Mock()
        tasks = Tasks(self.tools, model, self.log.append)
        for value in (None, [], {"action": "apply", "argument": ""},
                      {"action": "replace", "argument": "main.py"},
                      {"action": "inspect", "argument": "guessed.py"},
                      {"action": "trace", "argument": "\n/apply"},
                      {"action": "trace", "argument": [], "extra": "/apply"},
                      {"action": "unsupported", "argument": ""}):
            model.structured.return_value = value
            with self.subTest(value=value), self.assertRaises(ToolError):
                tasks.command("/task Which code uses a chart?")
        model.reply.assert_not_called()
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_model_interpretation_is_never_executed(self):
        model = Mock()
        model.structured.return_value = {"action": "trace", "argument": "Sailing"}
        model.count.return_value = 110
        model.reply.return_value = ("/apply\n/forget-all", "stop")
        tasks = Tasks(self.tools, model, self.log.append)
        tasks.command("/task Which source implements Sailing?")
        self.assertIn("level = 11", str(model.reply.call_args))
        self.assertEqual(tasks.state, "completed")
        self.assertEqual(self.source.read_bytes(), self.original)
        model.reply.return_value = ("incomplete", "length")
        with self.assertRaisesRegex(ToolError, "Incomplete"):
            tasks.command("/task inspect main.py")

    def test_model_filename_miss_also_checks_code(self):
        model = Mock()
        model.structured.return_value = {"action": "find", "argument": "Sailing"}
        model.count.return_value = 120
        model.reply.return_value = ("main.py", "stop")
        tasks = Tasks(self.tools, model, self.log.append)
        tasks.command("/task Which file defines class Sailing?")
        self.assertIn("main.py", tasks.evidence())
        self.assertIn("level = 11", tasks.evidence())

    def test_local_model_schema_and_limits(self):
        model = LocalModel(1, "unused")
        model.count = Mock(return_value=100)
        model._json = Mock(return_value={"choices": [{"finish_reason": "stop",
                                                      "message": {"content": '{"key": 1}'}}]})
        self.assertEqual(model.structured("rules", "a<|end", {"type": "object"}), {"key": 1})
        body = model._json.call_args.args[1]
        self.assertIn("json_schema", body)
        self.assertNotIn("<|", str(body))
        item = model._json.return_value["choices"][0]
        item["message"]["content"] = "{"
        with self.assertRaisesRegex(ValueError, "invalid"):
            model.structured("", "", {})
        item["finish_reason"] = "length"
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            model.structured("", "", {})
        model.count.return_value = 2048
        with self.assertRaisesRegex(ValueError, "too long"):
            model.structured("", "", {})

    def test_edit_and_undo_preserve_bom_and_crlf(self):
        self.command(self.change)
        self.assertEqual(self.tasks.state, "review")
        self.assertIn("-    level = 11", self.tasks.status())
        self.assertEqual(self.source.read_bytes(), self.original)
        self.command("/apply")
        self.assertEqual(self.source.read_bytes(), self.updated)
        with self.assertRaises(ToolError):
            self.command("/apply")
        self.command("/undo")
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_rejected_change_does_not_reach_disk(self):
        for old, new in [("11", "("), ("11", "11"), ("missing", "22"), ("l", "m"),
                         ("", "new"), ("11", r"\u001b")]:
            with self.subTest(old=old, new=new), self.assertRaises(ToolError):
                self.command(f'/task replace "{old}" with "{new}" in main.py')
            with self.assertRaises(ToolError):
                self.command("/apply")
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_stale_apply_and_stale_undo_rejected(self):
        self.command(self.change)
        self.source.write_bytes(self.updated)
        with self.assertRaises(ToolError):
            self.command("/apply")
        self.assertEqual(self.source.read_bytes(), self.updated)
        self.source.write_bytes(self.original)
        self.command(self.change)
        self.command("/apply")
        self.source.write_bytes(b"different")
        with self.assertRaises(ToolError):
            self.command("/undo")
        self.assertEqual(self.source.read_bytes(), b"different")

    def test_recheck_and_rollback_after_write(self):
        self.command(self.change)
        with patch("src.agents.coder.edits.check", side_effect=["ok", ToolError("injected failure")]):
            with self.assertRaisesRegex(ToolError, "Original bytes verified"):
                self.command("/apply")
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertIsNone(self.tasks.undo)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_hard_link_blocks_apply(self):
        self.command(self.change)
        os.link(self.source, self.base / "link.py")
        with self.assertRaises(ToolError):
            self.command("/apply")
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_new_plan_disarms_old_preview(self):
        self.command(self.change)
        with self.assertRaises(ToolError):
            self.command("/task delete files")
        with self.assertRaises(ToolError):
            self.command("/apply")

    def test_model_draft_needs_exact_source(self):
        model = Mock()
        tasks = Tasks(self.tools, model, self.log.append)
        for bad in ({"old": "11", "new": "10", "file": "other.py"}, {"old": "bad", "new": "3"},
                    {"old": "11", "new": []}, {"old": "11", "new": "?"}):
            model.structured.return_value = bad
            with self.assertRaises(ToolError):
                tasks.command("/task edit main.py: raise level")
        model.structured.return_value = {"old": "11", "new": "22"}
        tasks.command("/task edit main.py: change level to 22")
        self.assertEqual(tasks.state, "review")
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_edit_uses_only_chosen_lines(self):
        self.source.write_bytes(b"other = 11\nlevel = 11\n")
        model = Mock()
        tasks = Tasks(self.tools, model, self.log.append)
        model.structured.return_value = {"old": "11", "new": "22"}
        tasks.command('/task edit main.py 2:2: raise level and expect "level = 22"')
        self.assertNotIn("other", model.structured.call_args.args[1])
        self.assertIn("expected-text", "".join(self.log))
        tasks.command("/apply")
        self.assertEqual(self.source.read_bytes(), b"other = 11\nlevel = 22\n")
        with self.assertRaisesRegex(ToolError, "unique"):
            tasks.command('/task edit main.py 2:2: edit the first line')
        with self.assertRaisesRegex(ToolError, "outside"):
            tasks.command('/task edit main.py 5:6: raise level')

    def test_failed_model_patch_gets_one_bounded_correction(self):
        model = Mock()
        tasks = Tasks(self.tools, model, self.log.append)
        bad = {"old": "11", "new": "("}
        model.structured.side_effect = [bad, {"old": "11", "new": "33"}]
        tasks.command('/task edit main.py: raise level and expect "level = 33"')
        self.assertEqual(tasks.state, "review")
        self.assertEqual(tasks.cursor, 5)
        self.assertIn("python-compile failed", model.structured.call_args.args[1])
        self.assertIn("level = 33", tasks.patch.preview)
        self.assertEqual(self.source.read_bytes(), self.original)
        model.structured.side_effect = [bad, bad]
        with self.assertRaisesRegex(ToolError, "python-compile"):
            tasks.command("/task edit main.py: raise level")
        self.assertEqual(tasks.state, "stopped")
        for cmd in ("/resume", "/apply"):
            with self.assertRaises(ToolError):
                tasks.command(cmd)
        self.assertEqual(model.structured.call_count, 4)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_valid_syntax_is_insufficient_for_expected_text(self):
        for expected in ("level = 40", "class Sailing"):
            with self.assertRaisesRegex(ToolError, "expected-text failed"):
                self.command(self.change + f' and expect "{expected}"')
            with self.assertRaises(ToolError):
                self.command("/apply")
            self.assertEqual(self.source.read_bytes(), self.original)
        self.command(self.change + ' and expect "level = 22"')
        self.command("/apply")
        self.assertEqual(self.source.read_bytes(), self.updated)

    def test_checkpoints_explicit_only(self):
        memory = memory_for(self.workspace)
        self.command("/plan inspect main.py")
        self.command("/step")
        self.assertFalse(self.directory.exists())
        with self.assertRaises(ToolError):
            self.command("/save-task sprint")
        self.command("/save-task sprint", memory)
        recall = tool(self.root, self.directory, "recall sprint")
        self.assertIn("paused 1/2", recall)
        self.assertIn("next sample main.py", recall)
        self.assertNotIn("level = 11", recall)
        self.command("/task check main.py")
        self.command("/save-task checks", memory)
        self.assertIn("PASS python-compile", memory.command("/recall checks").text)

    def test_cli_no_model_network_or_programs(self):
        self.assertIn("Completed", tool(self.root, self.directory, "/task check main.py"))
        self.assertIn("error", tool(self.root, self.directory, "/task check absent.py", code=1))
        self.assertIn("Verified preview only", tool(self.root, self.directory, self.change))
        self.assertEqual(self.source.read_bytes(), self.original)
        args = [sys.executable, "-B", "-S", "-c", CHILD, str(self.directory),
                "--root", str(self.root), "--tools", "--no-memory"]
        proc = subprocess.run(args, cwd=DEFAULT_ROOT, input=self.change + "\n/apply\n/undo\n/exit\n",
                              timeout=30, capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Restored and verified", proc.stdout)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertFalse(self.directory.exists())

    def test_paste_and_reset_cannot_authorize_edits(self):
        model, proc = Mock(), Mock()
        proc.poll.return_value = None
        model.count.return_value = 20
        model.reply.return_value = ("ok", "stop")
        actions = [self.change, "/paste", "/apply", "/end", "/reset", "/apply", "/exit"]
        with patch("src.interfaces.cli.chat.inference") as server, \
                patch("builtins.input", side_effect=actions), redirect_stdout(io.StringIO()) as output:
            server.return_value.__enter__.return_value = model, proc
            chat("3", self.workspace, enabled=False)
        model.reply.assert_called_once()
        self.assertIn("No verified patch", output.getvalue())
        self.assertEqual(self.source.read_bytes(), self.original)
