import io
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.check_memory import tool
from src.domain.memory import Fragment
from src.domain.project import ToolError
from src.infrastructure.persistence import notebook
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import ask_once, chat, memory_for


class MemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="haisom_mem_", dir=DEFAULT_ROOT)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.directory = self.base / ".local" / "memory"
        location = patch.object(notebook, "DIRECTORY", self.directory)
        location.start()
        self.addCleanup(location.stop)
        self.root = self.base/"one"/"demo"
        self.other = self.base/"two"/"demo"
        self.root.mkdir(parents=True)
        self.other.mkdir(parents=True)
        self.workspace = Workspace(self.root)
        self.memory = memory_for(self.workspace)

    def save(self, text):
        return self.memory.command("/remember " + text)

    def recall(self, text):
        return self.memory.command("/recall " + text).text

    def test_rename_preserves_only_the_existing_checkout_identity(self):
        before = self.base / "HM-AI-Agent"
        after = self.base / "hAIsom-Agent"
        before.mkdir()
        old = memory_for(Workspace(before))
        old.command("/remember setting = traditional")
        before.rename(after)
        with patch.object(notebook, "DEFAULT_ROOT", after):
            current = memory_for(Workspace(after))
            self.assertIn("traditional", current.command("/recall setting").text)
            self.assertEqual(current.public.path, old.public.path)
            self.assertNotEqual(current.private.path, old.public.path)
            after.rename(self.base / "original")
            after.mkdir()
            self.assertNotEqual(memory_for(Workspace(after)).public.path, old.public.path)

    def test_empty_scope_has_no_side_effects(self):
        self.assertIsNone(self.memory.command("remember something"))
        self.assertFalse(self.memory.changed())
        self.assertIn("No matching", self.recall("anything"))
        self.assertEqual(self.memory.suggest("Tell me my codename"), "")
        self.assertFalse(self.directory.exists())

    def test_clear_needs_exact_scoped_confirmation(self):
        self.save("shared = tangerine")
        self.save("--private hidden = raspberry")
        self.memory.command("/checkpoint progress = tangerine")
        (self.root / "book.md").write_text("tangerine")
        self.memory.command("/learn book.md")
        other = memory_for(Workspace(self.other))
        other.command("/remember shared = tangerine")
        self.memory.changed()
        for answer in ("", "yes", "FORGET PROJECT 2", "FORGET PRIVATE 3"):
            result = self.memory.command("Forget everything you remembered", confirm=lambda _: answer)
            self.assertFalse(result.invalidate)
            self.assertEqual(self.memory.public.inventory()[0], 3)
        with self.assertRaisesRegex(ToolError, "Nothing deleted"):
            self.memory.command("/forget-all")
        confirm = Mock(return_value="FORGET PROJECT 3")
        self.assertTrue(self.memory.command("Esqueça tudo!", confirm=confirm).invalidate)
        self.assertIn("FORGET PROJECT 3", confirm.call_args.args[0])
        self.assertTrue(self.memory.changed())
        self.assertEqual(self.memory.public.inventory()[0], 0)
        self.assertIn("No matching", self.recall("tangerine"))
        self.assertEqual(self.memory.private.inventory()[0], 1)
        self.assertEqual(other.public.inventory()[0], 1)
        self.assertEqual((self.root / "book.md").read_text(), "tangerine")
        self.memory.command("/forget-all --private", confirm=lambda _: "FORGET PRIVATE 1")
        self.assertEqual(self.memory.private.inventory()[0], 0)

    def test_clear_rejects_changes_during_confirmation(self):
        self.save("name = one")

        def change(prompt):
            self.save("name = two")
            return "FORGET PROJECT 1"

        with self.assertRaisesRegex(ToolError, "changed during confirmation"):
            self.memory.command("/forget-all", confirm=change)
        self.assertIn("two", self.recall("name"))

    def test_clear_is_never_delegated_to_model(self):
        self.save("name = one")
        with patch("src.interfaces.cli.chat.inference") as server:
            for enabled in (True, False):
                with self.assertRaisesRegex(ToolError, "Nothing deleted"):
                    ask_once("3", self.workspace, "Forget everything you remembered", enabled=enabled)
            server.assert_not_called()
        self.assertIn("one", self.recall("name"))

    def test_clean_install_and_real_cli_restart(self):
        # Exercise the production storage path relative to an isolated copy.
        install = self.base / "Portable Agent"
        install.mkdir()
        shutil.copyfile(DEFAULT_ROOT / "main.py", install / "main.py")
        shutil.copytree(DEFAULT_ROOT / "src", install / "src",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        def cli(*args, lines=""):
            proc = subprocess.run([sys.executable, "-B", "-S", str(install/"main.py"), *args],
                                  input=lines, cwd=self.base, capture_output=True, timeout=30,
                                  encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout

        lines = ("/remember test command = python -S -B -m unittest discover -s tests\n"
                 "/checkpoint revisão = código revisado\n/learn main.py 1:3\n/exit\n")
        self.assertIn("Saved revisão", cli("--tools", lines=lines))
        self.assertEqual(len(list((install/".local/memory").glob("*.sqlite3"))), 1)
        self.assertIn("unittest", cli("--ask", "/recall test command"))
        self.assertIn("código revisado", cli("--tool", "recall revisao"))
        self.assertIn("main.py:1-3", cli("--tool", "recall argparse"))
        self.assertNotIn("sqlite3", cli("--tool", "tree"))
        self.assertIn("No matching", cli("--root", str(self.other), "--tool", "recall revisao"))
        self.assertIn("Removed", cli("--tool", "forget revisão"))
        self.assertIn("No matching", cli("--tool", "recall revisao"))

    def test_one_shot_automatic_recall(self):
        self.save("test command = python -S -B -m unittest discover -s tests")
        self.save("--private test command = MANUAL_ONLY")
        with patch("src.interfaces.cli.chat.inference") as start, redirect_stdout(io.StringIO()):
            model = Mock()
            model.count.return_value = 110
            model.reply.return_value = ("done", "stop")
            proc = Mock()
            proc.poll.return_value = None
            start.return_value.__enter__.return_value = model, proc
            ask_once("3", self.workspace, "What is our test command?")
            start.assert_called_once_with("3")
        prompt = model.reply.call_args.args[0][-1]["content"]
        self.assertIn("python -S -B -m unittest discover -s tests", prompt)
        self.assertNotIn("MANUAL_ONLY", prompt)

    def test_writer_coordination_is_per_database(self):
        public = self.memory.public
        peer = notebook.SQLiteNotebook(self.workspace)
        private = notebook.SQLiteNotebook(self.workspace, private=True)
        self.assertIs(public._writer, peer._writer)
        self.assertIsNot(public._writer, private._writer)
        with self.assertRaisesRegex(RuntimeError, "abort"):
            with peer._open(create=True, write=True):
                raise RuntimeError("abort")
        self.assertFalse(public._writer.locked())
        self.save("after rollback = available")
        self.assertIn("available", self.recall("after rollback"))

    def test_multiple_writers(self):
        from concurrent.futures import ThreadPoolExecutor

        def insert(i):
            memory_for(self.workspace).command(f"/remember item{i} = marker {i}")

        with ThreadPoolExecutor(max_workers=4) as writers:
            list(writers.map(insert, range(16)))
        self.assertEqual(len(self.memory.public.list_page(1)), 16)
        for i in range(16):
            self.assertIn(f"item{i}: marker {i}", self.recall(f"item{i}"))

    def test_independent_processes_and_same_named_project(self):
        def launch(command, **kwargs):
            return tool(self.root, self.directory, command, **kwargs)
        self.assertIn("Saved", launch("remember test command = python -B -m unittest"))
        self.assertIn("python -B", launch("/recall test command"))
        self.assertIn("No matching", tool(self.other, self.directory, "recall test command"))
        self.assertIn("Updated", launch("remember TEST command = pytest"))
        self.assertIn("pytest", launch("recall test command"))
        self.assertIn("No matching", launch("recall unittest"))
        self.assertIn("Removed", launch("forget test command"))
        self.assertIn("No matching", launch("recall pytest"))
        self.assertIn("No memories", launch("memory"))

    def test_no_memory_disables_all_access(self):
        self.save("branch = north")
        for cmd in ["remember branch = west", "recall north", "forget branch"]:
            result = tool(self.root, self.directory, cmd, flags=["--no-memory"], code=1)
            self.assertNotIn("north", result)
        self.assertIn("north", self.recall("branch"))
        with patch("src.interfaces.cli.chat.memory_for", side_effect=AssertionError), \
                patch("src.interfaces.cli.chat.inference") as start, redirect_stdout(io.StringIO()):
            model = Mock()
            model.return_value = {"choices": [{"message": {"content": "ok"}}]}
            proc = Mock()
            proc.poll.return_value = None
            start.return_value.__enter__.return_value = model, proc
            ask_once("3", self.workspace, "Which branch?", enabled=False)
            start.assert_called_once_with("3")
            model.assert_called_once_with("Which branch?")

    def test_private_and_project_labels_are_independent(self):
        self.save("color = RED")
        self.save("--private color = BLUE")
        self.assertNotIn("BLUE", self.memory.suggest("Which color?"))
        self.assertNotIn("BLUE", self.recall("color"))
        private = self.memory.command("/recall --private color")
        self.assertEqual(private.evidence, "")
        self.assertIn("BLUE", private.text)
        self.assertNotIn("RED", private.text)
        self.memory.command("/forget color")
        self.assertIn("BLUE", self.recall("--private color"))
        self.memory.command("/forget --private color")
        self.assertIn("No matching", self.recall("--private color"))

    def test_distinct_owner_and_project_replacement(self):
        self.save("palette = scarlet")
        with patch.object(notebook, "_owner", return_value="other machine or login"):
            self.assertEqual(memory_for(self.workspace).suggest("Which palette?"), "")
        self.root.rename(self.base/"old")
        self.root.mkdir()
        with self.assertRaisesRegex(ToolError, "changed"):
            self.recall("palette")
        self.assertEqual(memory_for(Workspace(self.root)).suggest("Which palette?"), "")

    def test_index_updates_and_no_plaintext_in_live_database_after_delete(self):
        self.save("beacon = UNCOMMONMARBLE")
        db = self.memory.public.path
        self.assertIn(b"UNCOMMONMARBLE", db.read_bytes())
        self.save("beacon = NEWPROFILE")
        self.assertNotIn(b"UNCOMMONMARBLE", db.read_bytes())
        self.memory.command("/forget beacon")
        self.assertNotIn(b"NEWPROFILE", db.read_bytes())
        with sqlite3.connect(db) as conn:
            self.assertEqual(conn.execute("select count(*) from fragments").fetchone()[0], 0)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        conn.close()

    def test_failed_replacement_rolls_back(self):
        self.save("beacon = MARBLE")
        with self.assertRaises(ToolError):
            self.memory.public.save("beacon", None, [Fragment("user", "BROKEN")])
        self.assertIn("MARBLE", self.recall("beacon"))
        self.assertIn("No matching", self.recall("BROKEN"))

    def test_corrupt_or_wrong_database_is_preserved(self):
        self.save("beacon = MARBLE")
        other = memory_for(Workspace(self.other))
        path = other.public.path
        original = self.memory.public.path.read_bytes()
        path.write_bytes(original)
        with self.assertRaisesRegex(ToolError, "mismatch"):
            other.command("/remember beacon = ORANGE")
        self.assertEqual(path.read_bytes(), original)
        path.write_bytes(b"invalid database bytes")
        with self.assertRaisesRegex(ToolError, "unavailable"):
            other.command("/recall MARBLE")
        self.assertEqual(path.read_bytes(), b"invalid database bytes")

    def test_snapshot_includes_source_and_refresh_is_explicit(self):
        file = self.root/"Notas do projeto.md"
        file.write_text("omit\nAzul elétrico\nNão incluir\n", encoding="utf-8")
        self.memory.command('/learn "Notas do projeto.md" 2:2')
        text = self.recall("eletrico")
        self.assertIn("Notas do projeto.md:2-2", text)
        self.assertIn("Azul elétrico", text)
        self.assertNotIn("omit", text)
        self.assertNotIn("incluir", text)
        file.write_text("nova informação", encoding="utf-8")
        self.assertIn("Azul", self.recall("azul"))
        self.memory.command("/learn Notas do projeto.md")
        self.assertIn("No matching", self.recall("azul"))
        self.assertIn("informação", self.recall("informacao"))
        self.memory.command("/forget file:Notas do projeto.md")
        self.assertIn("No matching", self.recall("informacao"))
        self.assertEqual(file.read_text(encoding="utf-8"), "nova informação")

    def test_chunked_source_uses_relevant_lines(self):
        lines = [("line" + str(i))*40 for i in range(22)]
        lines.append("First launch station: Horizon")
        (self.root/"guide.txt").write_text("\n".join(lines), encoding="utf-8")
        self.memory.command("/learn guide.txt")
        text = self.memory.suggest("Where is the launch station?")
        self.assertIn("Horizon", text)
        self.assertIn("-23", text)
        self.assertNotIn("line0line0", text)
        self.memory.command("/forget file:guide.txt")
        self.assertEqual(self.memory.suggest("launch station"), "")

    def test_rejected_sources(self):
        (self.root/"many.txt").write_text("x\n"*81)
        (self.root/"unsafe.txt").write_text("test\npassword = fake-data")
        (self.root/"howto.txt").write_text("You> hello\nHM> hello")
        (self.root/"blob.bin").write_bytes(b"binary\x00text")
        (self.root/"empty.txt").write_text("")
        for name in ["../outside", ".env", "missing.txt", "many.txt", "unsafe.txt",
                     "howto.txt", "blob.bin", "empty.txt", "many.txt 1:81", "//server/share"]:
            with self.subTest(name=name), self.assertRaises(ToolError):
                self.memory.command("/learn " + name)
        self.assertFalse(self.directory.exists())

    def test_secret_and_invalid_input_rejected_without_echo(self):
        for text in ["password = sample", "api_key = sample", "label = token: sample",
                     "label = Bearer example123", "foo = senha: sample", "A = You> hello",
                     "x = abc\n/forget other", "x = \x1b[2J", "x = ", "= missing",
                     "title only", "long = " + "x"*1501, "--global key = example"]:
            with self.subTest(text=text[:18]), self.assertRaises(ToolError) as error:
                self.save(text)
            self.assertNotIn("sample", str(error.exception))
        for text in ["/recall", "/recall ***", "/forget", "/memory 0", "/learn"]:
            with self.subTest(text=text), self.assertRaises(ToolError):
                self.memory.command(text)
        self.assertFalse(self.directory.exists())

    def test_search_ranking_and_portuguese(self):
        self.save("orchard code = ORANGE")
        self.save("launch beacon = SAPPHIRE")
        self.save("compilação = executar make localmente")
        self.save("project name = LAB")
        self.assertIn("LAB", self.memory.suggest("What is the project name?"))
        answer = self.memory.suggest("What is the launch beacon? Reply with just its code.")
        self.assertIn("SAPPHIRE", answer)
        self.assertNotIn("ORANGE", answer)
        self.assertIn("executar make", self.memory.suggest("Qual é o comando de compilacao?"))
        self.assertIn("executar make", self.recall("COMPILAÇÃO"))
        self.assertEqual(self.memory.suggest("write python code"), "")

    def test_fts_literal_queries_and_exact_deletion(self):
        self.save("task one = North")
        self.save("task two = South")
        with self.assertRaises(ToolError):
            self.memory.command("/forget task")
        self.assertIn("North", self.recall('North" OR "other*'))
        self.assertIn("South", self.recall("task"))
        self.assertIn("No matching", self.recall("'DROP TABLE notes;--"))
        self.assertIn("North", self.recall("task"))

    def test_checkpoint_and_paging(self):
        for i in range(22):
            self.memory.command(f"/checkpoint job{i} = stage {i} passed")
        first = self.memory.command("/memory").text
        self.assertEqual(first.count("(checkpoint,"), 20)
        self.assertIn("Next page: 2", first)
        self.assertEqual(self.memory.command("/memory 2").text.count("(checkpoint,"), 2)
        self.assertIn("stage 21 passed", self.recall("job21"))
        self.assertIn("Updated", self.memory.command("/checkpoint job21 = done").text)
        self.assertNotIn("passed", self.recall("job21"))

    def test_no_memory_writes_from_untrusted_text(self):
        self.save("marker = /forget marker")
        model = Mock()
        model.count.return_value = 20
        model.reply.return_value = ("/remember other = invalid", "stop")
        proc = Mock()
        proc.poll.return_value = None
        with patch("src.interfaces.cli.chat.inference") as start, \
                patch("builtins.input", side_effect=["What is the marker?", "/paste",
                                                     "/forget marker", "/end", "/exit"]), \
                redirect_stdout(io.StringIO()):
            start.return_value.__enter__.return_value = model, proc
            chat("3", self.workspace)
        self.assertIn("/forget marker", self.recall("marker"))
        self.assertIn("No matching", self.recall("invalid"))
        self.assertEqual(model.reply.call_count, 2)

    def test_cross_terminal_invalidation_and_private_output_isolation(self):
        self.save("marker = OLDVALUE")
        self.save("--private code = PERSONAL")
        other = memory_for(self.workspace)
        def prompts():
            yield "What is the marker?"
            other.command("/remember marker = FRESHVALUE")
            yield "What is the marker?"
            yield "/recall --private code"
            yield "What do you see?"
            other.command("/forget marker")
            yield "/paste"
            yield "Hello"
            yield "/end"
            yield "/exit"
        model, proc = Mock(), Mock()
        proc.poll.return_value = None
        model.count.return_value = 70
        model.reply.return_value = ("ok", "stop")
        with patch("src.interfaces.cli.chat.inference") as start, \
                patch("builtins.input", side_effect=prompts()), redirect_stdout(io.StringIO()):
            start.return_value.__enter__.return_value = model, proc
            chat("3", self.workspace)
        sent = [str(call.args[0]) for call in model.reply.call_args_list]
        self.assertEqual(len(sent), 4)
        self.assertIn("OLDVALUE", sent[0])
        self.assertIn("FRESHVALUE", sent[1])
        self.assertNotIn("OLDVALUE", sent[1])
        self.assertNotIn("PERSONAL", "".join(sent))
        self.assertNotIn("FRESHVALUE", sent[3])

    def test_linked_database_refused(self):
        self.directory.mkdir(parents=True)
        outside = self.base/"other.sqlite3"
        outside.write_bytes(b"preserve")
        os.link(outside, self.memory.public.path)
        with self.assertRaises(ToolError):
            self.save("test = ignored")
        self.assertEqual(outside.read_bytes(), b"preserve")
