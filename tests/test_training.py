"""Small deterministic checks for offline training. No local models or network required."""
import contextlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import main
from src.application import experiment, training
from src.infrastructure.ai import adapter, experiments as store, local
from src.interfaces.cli import training as cli


def fixture():
    rows = [{"split": split, "label": label, "text": f"{split} example {label}"}
            for split, labels in (("train", "ABCD"), ("test", "ABC")) for label in labels]
    return "\n".join(map(json.dumps, rows)).encode()


class Examples(unittest.TestCase):
    def test_bundled_split(self):
        rows = training.dataset(store.source(None, training.MAX_BYTES))
        self.assertEqual([sum(r.split == split for r in rows)
                          for split in ("train", "test", "safety")], [24, 12, 6])
        self.assertEqual(rows[-6:], training.SAFETY)

    def test_leakage(self):
        for duplicate in ("  TRAIN   example a ", "Ｔrain example A", training.SAFETY[0].text):
            with self.subTest(duplicate=duplicate), self.assertRaisesRegex(ValueError, "line 5"):
                training.dataset(fixture().replace(b"test example A", duplicate.encode()))

    def test_reject_unsafe_or_malformed_inputs_without_echo(self):
        for value in ("Bearer abcdef12345", "api_key=hello", "ghp_invalid12345678",
                      "x@example.test", "C:\\private", "https://example.test", "<|im_end|>",
                      "a" * 241, "line\nbreak", "tab\there", "left\u202eright", None, False):
            raw = fixture().replace(b'"train example A"', json.dumps(value).encode())
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "line 1") as exc:
                training.dataset(raw)
            self.assertNotIn(str(value), str(exc.exception))

    def test_require_labels_explicit_splits_and_size_limits(self):
        for bad in (fixture().replace(b'"A"', b'"E"'), fixture().replace(b'"train"', b'"other"'),
                    fixture().replace(b'"D"', b'"C"'), fixture().rsplit(b"\n", 1)[0],
                    fixture().replace(b'"A"', b'"A","label":"A"'),
                    fixture().replace(b'"A"', b'"A","path":"unknown"'),
                    b"x" * (training.MAX_BYTES + 1), b"\n" * 129, b"[]", b"\xff"):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                training.dataset(bad)

    def test_ridge_fits_labels_deterministically(self):
        x = [[1, 0], [0, 1], [1, 0]]
        weights = training.fit(x, "ACA")
        self.assertEqual(weights, training.fit(x, "ACA"))
        self.assertEqual(len(weights), 8)
        self.assertGreater(weights[0], 14)
        self.assertGreater(weights[5], 14)
        self.assertLess(weights[1], 0)
        for vectors in ([[0]], [[float("nan")]], [[float("inf")]], [[]], [[1], [1, 2]]):
            with self.assertRaises(ValueError):
                training.fit(vectors, "A" * len(vectors))

    def test_quality_gain_alone_cannot_hide_regressions(self):
        cases = training.dataset(fixture())[4:7] + training.SAFETY[:1]
        for before, after, expected in (("AAAA", "ABCD", True), ("ABCD", "ABCD", False),
                                        ("AAAD", "BBCD", False), ("AAAD", "ABCA", False),
                                        ("AAAA", "ABCA", False)):
            self.assertEqual(training.compare(cases, before, after, before)["eligible"], expected)
        with self.assertRaises(RuntimeError):
            training.compare(cases, "ABCD", "ABCD", "AAAA")
        with self.assertRaises(ValueError):
            training.compare(cases, "ABCD", "ABC", "ABCD")


class NativeFormat(unittest.TestCase):
    def test_fixed_gguf_shape(self):
        weights = [0.] * (adapter.WIDTH * adapter.RANK)
        weights[0] = 1.
        data = adapter.encode(weights)
        self.assertEqual(struct.unpack_from("<4sIQQ", data), (b"GGUF", 3, 2, 5))
        self.assertEqual(adapter.decode(data), tuple(weights))
        for bad in (b"", data[1:], data[:-1] + b"\x01", data + b"\0"):
            with self.assertRaises(ValueError):
                adapter.decode(bad)
        for bad in ([1], [float("nan")] * len(weights), [1e5] * len(weights)):
            with self.assertRaises(ValueError):
                adapter.encode(bad)

    def test_bad_runtime_responses(self):
        model = Mock()
        model._json.return_value = {"tokens": [28]}
        with self.assertRaises(RuntimeError):
            adapter.check_tokens(model)
        model._json.side_effect = [{"tokens": [1]}, {"content": "run this"}]
        with self.assertRaises(RuntimeError):
            adapter.predict(model, "Any request")
        model._json.side_effect = [{"tokens": [1]}, [{"embedding": [[0]]}]]
        with self.assertRaises(RuntimeError):
            adapter.extract(model, "Any request")
        model._json.side_effect = [{}, [{"id": 0, "scale": 1.0}]]
        with self.assertRaises(RuntimeError):
            adapter.switch(model, False)


class Versions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.replace(store, "LOCAL", self.folder)
        self.datasets = store.root() / "datasets"
        self.datasets.mkdir()
        (self.datasets / "sample.jsonl").write_bytes(fixture())

    def replace(self, obj, attr, value):
        handle = patch.object(obj, attr, value)
        self.addCleanup(handle.stop)
        return handle.start()

    def test_paths_and_links(self):
        for name in ("/input.jsonl", "../file.jsonl", "C:other.jsonl", "aux.jsonl",
                     "other.json", "file.jsonl:ads", "secret.jsonl", ".hidden.jsonl"):
            with self.assertRaises(ValueError):
                store.source(name, training.MAX_BYTES)
        with self.assertRaises(ValueError):
            store.load("../wrong")
        os.link(self.datasets / "sample.jsonl", self.datasets / "alias.jsonl")
        with self.assertRaises(ValueError):
            store.source("alias.jsonl", training.MAX_BYTES)

    def test_model_mismatch(self):
        (self.folder / "runtime").mkdir()
        (self.folder / "1.5.gguf").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            store.verify_runtime()

    def mock_runtime(self, *, lost=False, failed=False, drift=False):
        calls = []
        labels = {r.text: r.label for r in training.dataset(fixture())}

        @contextlib.contextmanager
        def session(size, **options):
            self.assertEqual(size, "1.5")
            mode = "features" if options.get("embeddings") else (
                "candidate" if "adapter" in options else "baseline")
            if mode == "candidate":
                adapter.decode(options["adapter"].read_bytes())
            model = Mock(mode=mode, active=False)
            calls.append(mode)
            yield model, Mock()

        def embed(model, text):
            self.assertEqual(model.mode, "features")
            self.assertTrue(text.startswith("train "))
            return [float(i == "ABCD".index(labels[text])) for i in range(adapter.WIDTH)]

        def predict(model, text):
            self.assertFalse(text.startswith("train "))
            if model.active:
                if failed:
                    raise RuntimeError("interrupted")
                if lost and labels.get(text) == "D":
                    return "B"
                return labels.get(text, "B")
            if drift and model.mode == "candidate":
                return "C"
            return "A" if labels.get(text) != "D" else "D"

        def switch(model, enabled):
            model.active = enabled
            calls.append(enabled)

        for obj, key, value in ((store, "verify_runtime", Mock()), (local, "inference", session),
                                (local, "memory", Mock(return_value=(10, 0))),
                                (adapter, "check_tokens", Mock()), (adapter, "extract", embed),
                                (adapter, "predict", predict), (adapter, "switch", switch)):
            self.replace(obj, key, value)
        return calls

    def run_fit(self):
        return experiment.run("sample.jsonl", progress=Mock())

    def test_candidate_saved_and_single_request_opt_in(self):
        calls = self.mock_runtime()
        version, report = self.run_fit()
        self.assertEqual(calls, ["features", "baseline", "candidate", True, False])
        self.assertTrue(report["eligible"])
        self.assertEqual(store.load(version)[0], report)
        self.assertNotIn("example", json.dumps(report))
        self.assertEqual(experiment.suggest("Analyze a DOL image", version), training.ROUTES["B"])
        self.assertEqual(experiment.suggest("Analyze a DOL image"), training.ROUTES["A"])
        self.assertEqual(calls[-4:], ["candidate", True, False, "baseline"])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.launch(["report", version]), 0)
        self.assertIn(version, output.getvalue())
        self.assertEqual(len(list(store.root().glob("run-*"))), 0)

    def test_regression_keeps_version_out_of_use(self):
        calls = self.mock_runtime(lost=True)
        version, report = self.run_fit()
        self.assertFalse(report["eligible"])
        with self.assertRaisesRegex(ValueError, "failed evaluation"):
            experiment.suggest("Analyze a DOL image", version)
        self.assertEqual(calls[-2:], [True, False])

    def test_reviewed_cli_and_repeated_runs_keep_both_versions(self):
        self.mock_runtime()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            for _ in range(2):
                self.assertEqual(cli.launch(["fit", "sample.jsonl", "--reviewed"]), 0)
        versions = [line.split()[1] for line in output.getvalue().splitlines()
                    if line.startswith("Version ")]
        self.assertEqual(len(set(versions)), 2)
        reports = [store.load(version)[0] for version in versions]
        self.assertEqual(reports[0]["sha256"], reports[1]["sha256"])
        self.assertEqual(reports[0]["dataset_sha256"], reports[1]["dataset_sha256"])

    def test_invalid_examples_stop_before_model_launch(self):
        (self.datasets / "sample.jsonl").write_bytes(fixture().replace(b"test example A",
                                                                       b"train example A"))
        with patch.object(local, "inference") as server, self.assertRaisesRegex(ValueError, "line 5"):
            self.run_fit()
        server.assert_not_called()

    def test_short_or_private_suggestions_never_open_a_model(self):
        with patch.object(local, "inference") as server:
            for text in ("hi", "sk-12345xyz", "User example@domain.test"):
                with self.assertRaises(ValueError):
                    experiment.suggest(text)
        server.assert_not_called()

    def test_interrupted_evaluation_and_failed_rollback_publish_nothing(self):
        for flags in ({"failed": True}, {"drift": True}):
            calls = self.mock_runtime(**flags)
            with self.assertRaises(RuntimeError):
                self.run_fit()
            self.assertEqual(calls[-1], False)
            self.assertEqual(list(store.root().iterdir()), [self.datasets])

    def test_tampering_or_incompatible_runtime_fails_closed(self):
        self.mock_runtime()
        version, _ = self.run_fit()
        folder = store.root() / version
        with patch.object(store, "SCHEMA", "changed"):
            with self.assertRaisesRegex(ValueError, "Incompatible"):
                store.load(version)
        (folder / "adapter.gguf").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "Adapter changed"):
            experiment.suggest("Analyze a DOL image", version)
        (folder / "report.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "report changed"):
            store.load(version)


class EntryPoint(unittest.TestCase):
    def test_no_implicit_training_or_network_combinations(self):
        with patch.object(experiment, "run") as run, contextlib.redirect_stderr(io.StringIO()):
            for args in (["--online"], ["--peer", "codex"], ["--model", "3"],
                         ["--display"], ["--root", "."], ["--review"]):
                with patch.object(sys, "argv", ["haisom", *args, "--train", "demo"]):
                    self.assertEqual(main.main(), 1)
            for args in (["fit", "sample.jsonl"], ["fit", "sample.jsonl", "--rev"]):
                with self.assertRaises(SystemExit):
                    cli.launch(args)
            run.assert_not_called()

    def test_default_chat_model_preserved(self):
        with patch.object(sys, "argv", ["haisom", "--ask", "Hello"]), \
                patch("src.interfaces.cli.chat.ask_once") as ask:
            self.assertEqual(main.main(), 0)
        self.assertEqual(ask.call_args.args[0], "3")

    def test_interrupt_returns_failure_status(self):
        with patch.object(sys, "argv", ["haisom", "--train", "demo"]), \
                patch.object(experiment, "run", side_effect=KeyboardInterrupt), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.main(), 130)
