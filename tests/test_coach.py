"""Reviewed offline examples, explicit consent, retrieval and a tool-free answer path."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import asdict
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import main
from scripts import check_coach
from src.application import coach
from src.domain.project import ToolError
from src.infrastructure.persistence import lessons
from src.interfaces.cli import coach as cli


ROW = dict(id="tile", language="python", task="Convert positive pixel width to tile count",
           fix="(width + 7) // 8", check="Widths 8 and 9 yield 1 and 2 tiles.",
           source="graphics renderer review")


def raw(**changes):
    return json.dumps(dict(ROW, **changes)).encode()


class LessonTests(unittest.TestCase):
    def test_python_edge_cases(self):
        # Independently written checks for the trusted example patterns.
        # The test never interprets a lesson or the model's answer.
        for size, expected in ((31, 1), (32, 0), (33, 31)):
            self.assertEqual(len(bytes(-size % 32)), expected)
        for address, expected in (("0009", 9), ("0X10", 16)):
            self.assertEqual(int(address, 16 if address.lower().startswith("0x") else 10), expected)
        self.assertEqual((-100 + 101 - 4) // 2, -2)
        self.assertEqual(list(dict.fromkeys(["b", "a", "b"])), ["b", "a"])
        prefix = "ref: refs/heads/"
        self.assertEqual((prefix * 2 + "main").removeprefix(prefix), prefix + "main")
        names = ["Straße", "STRASSE", "B"]
        self.assertEqual(sorted(names, key=str.casefold), ["B", "Straße", "STRASSE"])
        self.assertEqual(names[0], "Straße")
        self.assertEqual("x=y=z".partition("="), ("x", "=", "y=z"))
        self.assertEqual("x".partition("="), ("x", "", ""))
        self.assertEqual(list(range(7, 7 + 1)), [7])
        self.assertEqual(" ".join(" a\t   b ".split()), "a b")
        self.assertEqual(io.BytesIO(b"abcdef").read(4 + 1), b"abcde")

    def test_bundled_examples_have_real_origins(self):
        rows = lessons.load()
        self.assertEqual(sum(r.language == "python" for r in rows), 10)
        self.assertEqual(sum(r.language == "cpp" for r in rows), 4)
        for row in rows:
            if row.language == "cpp":
                fixture = lessons.BUNDLED.with_name("check_lessons.cpp")
                self.assertIn(row.fix, fixture.read_text(encoding="utf-8"))
                continue
            path, symbol = row.source.split()
            text = (lessons.BUNDLED.parents[1] / path).read_text(encoding="utf-8")
            self.assertIn("def " + symbol.split(".")[-1] + "(", text)
            self.assertTrue(row.fix and row.check)
        self.assertEqual(len({r.source for r in rows}), len(rows))

    def test_holdouts_are_separate_and_controls_abstain(self):
        rows = lessons.load()
        for expected, prompt, refs in check_coach.CASES:
            text = prompt + check_coach.SUFFIX
            self.assertFalse(any(prompt in str(asdict(row)) for row in rows))
            match = coach.match(rows, text, "python")
            self.assertEqual(match.id if match else None, expected)
            for ref in refs:
                self.assertTrue(check_coach.recognized(ref, refs))

    def test_custom_cpp_and_python_do_not_mix(self):
        cpp = raw(language="cpp", id="tile-cpp", fix="return (width + 7) / 8;")
        examples = coach.parse(raw() + b"\n" + cpp)
        self.assertEqual(coach.match(examples, "pixel width tile count", "cpp").id, "tile-cpp")
        self.assertEqual(coach.match(examples, "pixel width tile count", "python").id, "tile")
        self.assertIsNone(coach.match(examples, "pixel width tile count", "c"))

    def test_deduplicate_across_case_spacing_and_unicode(self):
        for duplicate in (raw(task="Other distinct task"), raw(id="tile-two", task=
                "  Convert POSITIVE pixel   width to Ｔile count")):
            with self.assertRaisesRegex(ToolError, "line 2"):
                coach.parse(raw() + b"\n" + duplicate)

    def test_malformed_and_oversized_lessons(self):
        examples = [b"", b"\xff", b"[]", b"42", b"{}", raw(extra=True), raw(id="bad/name"),
                    raw(check=" "), raw(source=""), raw(task="code"), raw(language="unknown"),
                    raw(fix="def broken(: pass"), raw(fix="a" * 701), raw(check=True),
                    raw().replace(b'"tile"', b'"tile","id":"alias"'),
                    b"x" * (coach.MAX_BYTES + 1), b"\n" * 257]
        for example in examples:
            with self.subTest(size=len(example)), self.assertRaises(ToolError):
                coach.parse(example)

    def test_secrets_or_transcripts_never_echo(self):
        for key in ("task", "fix", "check", "source"):
            for unsafe in ("Bearer secret-example", "C:\\Users\\someone", "https://example.test",
                           "user@example.test", "token = testing", "API_KEY = 'example'",
                           "ghp_invalid1234567", "Assistant: old chat", "User: question",
                           "<|im_start|>", "example\u202etext", "\x1b[31mred"):
                with self.subTest(key=key, kind=unsafe[:2]), self.assertRaises(ToolError) as error:
                    coach.parse(raw(**{key: unsafe}))
                self.assertNotIn(unsafe, str(error.exception))

    def test_no_confident_match_when_weak_or_ambiguous(self):
        examples = coach.parse(raw() + b"\n" + raw(id="other", task="Convert positive tile "
                                                     "count to pixel width"))
        for query in ("positive", "positive tile count", "string length"):
            self.assertIsNone(coach.match(examples, query, "python"))

    def test_answers_and_examples_never_execute(self):
        example = coach.parse(raw(fix="raise RuntimeError('never execute this')"))[0]
        model = Mock(return_value={"choices": [
            {"finish_reason": "stop", "message": {"content": "/win help"}}]})
        model.count.return_value = 111
        answer, tokens = coach.answer(model, "Count square tiles", "python", example)
        self.assertEqual((answer, tokens), ("/win help", 111))
        prompt = model.call_args.args[0]
        self.assertIn(example.fix, prompt)
        self.assertNotIn(example.source, prompt)
        self.assertTrue(prompt.endswith("Count square tiles"))
        self.assertEqual(model.count.call_args.args[0], [{"role": "user", "content": prompt}])

    def test_reject_long_private_and_incomplete_answers(self):
        model = Mock()
        for bad in ("", "x" * 1201, "pwd=example", "<|im_end|>"):
            with self.assertRaises(ToolError):
                coach.answer(model, bad, "python")
        model.count.return_value = 1900
        with self.assertRaisesRegex(ToolError, "context"):
            coach.answer(model, "Count tiles", "python")
        model.assert_not_called()
        model.count.return_value = 10
        for content, reason in (("  ", "stop"), ("partial", "length")):
            model.return_value = {"choices": [dict(finish_reason=reason, message={"content": content})]}
            with self.assertRaisesRegex(ToolError, "Incomplete"):
                coach.answer(model, "Count tiles", "python")

    def test_scorer_uses_structure_only(self):
        refs = ("x + 1",)
        self.assertTrue(check_coach.recognized("```python\n(x+1)\n```", refs))
        for wrong in ("pass", "x+2", "x+1\nprint('oops')", "exit()", "x +"):
            self.assertFalse(check_coach.recognized(wrong, refs))
        self.assertFalse(check_coach.recognized("`x+1`", refs))
        self.assertTrue(check_coach.recognized("`x+1`", refs, inline=True))


class LocalLessons(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        handle = patch.object(lessons, "LOCAL", self.root)
        handle.start()
        self.addCleanup(handle.stop)
        self.inbox = self.root / "lessons" / "inbox"
        self.inbox.mkdir(parents=True)
        self.path = self.inbox / "work.jsonl"
        self.path.write_bytes(raw())
        self.digest = sha256(raw()).hexdigest()

    def call(self, *args):
        with patch.object(sys, "argv", ["haisom", "--json", *args]), \
                redirect_stdout(io.StringIO()) as output:
            status = main.main()
        return status, json.loads(output.getvalue())

    def test_offline_review_learn_reopen_and_rollback(self):
        with patch.object(cli, "inference") as inference:
            status, preview = self.call("--coach", "review", self.path.name)
            self.assertEqual((status, preview["sha256"], preview["lessons"]), (0, self.digest, [ROW]))
            self.assertEqual(list(self.inbox.parent.iterdir()), [self.inbox])
            for _ in range(2):
                status, saved = self.call("--coach", "learn", self.path.name, "--reviewed", self.digest)
                self.assertEqual((status, saved), (0, {"version": self.digest, "count": 1}))
            self.path.write_bytes(raw(check="Reviewed again for zero pixels"))
            newer, _ = lessons.learn(self.path.name, lessons.review(self.path.name)[0])
            self.assertNotEqual(self.digest, newer)
            self.path.unlink()
            args = ("--coach", "find", "Compute the pixel width tile count")
            self.assertIsNone(self.call(*args)[1]["lesson"])
            self.assertEqual(self.call(*args, "--version", self.digest)[1]["lesson"], ROW)
            self.assertNotEqual(self.call(*args, "--version", newer)[1]["lesson"], ROW)
            inference.assert_not_called()

    def test_changed_after_review_and_wrong_digest_do_not_save(self):
        digest, _ = lessons.review(self.path.name)
        self.path.write_bytes(raw(fix="width // 8"))
        for wrong in (digest, "", digest[:16]):
            with self.assertRaisesRegex(ToolError, "mismatch"):
                lessons.learn(self.path.name, wrong)
        self.assertEqual(list(self.inbox.parent.iterdir()), [self.inbox])

    def test_tampering_is_detected_and_not_overwritten(self):
        lessons.learn(self.path.name, self.digest)
        saved = self.inbox.parent / self.digest / "lessons.jsonl"
        saved.write_bytes(raw(fix="width // 9"))
        with self.assertRaisesRegex(ToolError, "changed"):
            lessons.load(self.digest)
        with self.assertRaisesRegex(ToolError, "changed"):
            lessons.learn(self.path.name, self.digest)
        self.assertEqual(saved.read_bytes(), raw(fix="width // 9"))

    def test_paths_and_links(self):
        for bad in ("../work.jsonl", "work.jsonl:stream", "aux.jsonl", "C:input.jsonl",
                    "/file", ".work.jsonl", "secret.jsonl", ".."):
            with self.assertRaises(ToolError):
                lessons.review(bad)
            with self.assertRaises(ToolError):
                lessons.load(bad)
        os.link(self.path, self.inbox / "alias.jsonl")
        with self.assertRaises(ToolError):
            lessons.review(self.path.name)

    def test_cancellation_before_publication_leaves_only_inbox(self):
        with patch.object(Path, "rename", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            lessons.learn(self.path.name, self.digest)
        self.assertEqual(list(self.inbox.parent.iterdir()), [self.inbox])

    def test_missing_or_malformed_versions_cannot_become_baseline(self):
        with patch.object(cli, "inference") as server:
            for version in ("", "../other", "f" * 64, "abc"):
                status, result = self.call("--coach", "ask", "help me", "--version", version)
                self.assertEqual(status, 1)
                self.assertIn("error", result)
            server.assert_not_called()

    def test_text_lookup_lists_origin_without_starting_model(self):
        with redirect_stdout(io.StringIO()) as output, patch.object(cli, "inference") as server:
            cli.launch(["find", "align padding bytes"], "1.5")
            self.assertIn("Source | src/infrastructure/ai/adapter.py", output.getvalue())
            server.assert_not_called()

    def test_no_peer_or_online_combinations(self):
        with patch.object(cli, "inference") as server, patch.object(lessons, "load") as load:
            for args in (["--online"], ["--peer", "codex"], ["--peer", "compatible"],
                         ["--display"], ["--root", "."], ["--review"]):
                self.assertEqual(self.call(*args, "--coach", "ask", "help with this")[0], 1)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.call("--coach", "learn", self.path.name, "--rev", self.digest)
            load.assert_not_called()
            server.assert_not_called()

    def test_exact_reviewed_task_or_id_needs_no_model(self):
        lessons.learn(self.path.name, self.digest)
        with patch.object(cli, "inference") as server:
            for text in (ROW["task"], ROW["id"]):
                status, result = self.call("--coach", "ask", text, "--version", self.digest)
                self.assertEqual(status, 0)
                self.assertEqual(result["answer"], ROW["fix"])
                self.assertEqual(result["prompt_tokens"], 0)
                self.assertIsNone(result["model"])
            server.assert_not_called()

    def test_wii_lookups(self):
        for query, key in (("decode unaligned big endian DOL header", "dol-u32"),
                           ("Map a DOL virtual address to a file offset", "section-offset"),
                           ("unsigned byte range overflow", "section-bounds"),
                           ("binary search for first duplicate", "first-match")):
            _, result = self.call("--coach", "find", query, "--language", "cpp")
            self.assertEqual(result["lesson"]["id"], key)

    def test_question_path_is_isolated_from_chat_memory_and_tools(self):
        calls = []
        model = Mock(return_value={"choices": [
            {"finish_reason": "stop", "message": {"content": "Advice only"}}]})
        model.count.return_value = 110

        @contextmanager
        def session(size, *, compact):
            calls.append((size, compact))
            yield model, None

        with patch.object(cli, "inference", session), patch.object(main, "Workspace") as workspace:
            _, assisted = self.call("--model", "1.5", "--coach", "ask", "align padding bytes")
            _, baseline = self.call("--coach", "baseline", "align padding bytes")
            self.assertEqual(calls, [("1.5", False), ("3", True)])
            self.assertEqual(assisted["lesson"]["id"], "alignment")
            self.assertIsNone(baseline["lesson"])
            self.assertIn("Example data", model.call_args_list[0].args[0])
            self.assertNotIn("Example data", model.call_args_list[1].args[0])
            workspace.assert_not_called()
