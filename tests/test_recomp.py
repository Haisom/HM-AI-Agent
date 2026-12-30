"""Synthetic research folder. No connection to a real game, compiler or model."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from src.application.recomp import PROJECT, Reports
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import chat
from src.interfaces.cli.recomp import report


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")


def update(path, **changes):
    write(path, {**json.loads(path.read_bytes()), **changes})


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=DEFAULT_ROOT, prefix="haisom_reports_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / PROJECT
        self.build = self.root / "work/native-verification-10"
        self.source = self.root / "source"
        self.link = self.build / "link-result.json"
        self.inputs = self.build / "link-inputs.json"
        write(self.source / "AI_CONTEXT.md", "## Latest verified progress\nOverlay costs\n## Resume here")
        write(self.source / "tools/wii_probe.py", "raise AssertionError('no execution')\n")
        write(self.source / "tools/overlay_costs.py", "# note\ndef overlay_costs(): pass")
        write(self.source / "tests/check.py", "def test_overlay_costs(): pass")
        write(self.source / "wii-runner/main.cpp", "void GuestTimeline() {}")
        write(self.inputs, dict(runtime_inputs={
            "tools/wii_probe.py": sha((self.source / "tools/wii_probe.py").read_bytes()),
            "wii-runner/main.cpp": sha(b"older"),
            "tools/gone.py": sha(b"gone"),
        }, env={"ignore": "must never echo"}, source_workspace="//invalid"))
        write(self.link, dict(dol_bytes=40, static_mem1_remaining=100, blocks=4,
                              dol_sha256="1"*64, index_sha256="2"*64, vu1_banks_sha256="3"*64))
        write(self.build.parent / "native-verification-9/link-result.json",
              dict(dol_bytes=41, static_mem1_remaining=96))
        self.stage = {"BOOT.DOL": "1"*64, "OVERLAYS.IDX": "2"*64, "VUBANKS.BIN": "3"*64,
                      "BOOT.TXT": "4"*64, "CLOCK.BIN": "5"*64, "GAME.ISO": "6"*64,
                      "GAME.ELF": "7"*64, "ENDCOPY.BIN": sha(b"\x00\x00\x00\x10")}
        self.rows = [dict(block=0, loads=3, bytes=12, io_us=10, prepare_us=1),
                     dict(block=3, loads=2, bytes=20, io_us=8, prepare_us=5)]
        for trial in ("a", "b"):
            self.trial(trial, self.rows)
        self.ws = Workspace(self.root)
        self.reports = Reports(self.ws)

    def trial(self, label, rows):
        folder = self.build / label
        totals = {k: sum(b[k] for b in rows) for k in ("loads", "bytes", "io_us", "prepare_us")}
        write(folder / "results.json", dict(trial=label, first_tick=1, last_tick=18,
                                            pictures=2, blocks=len(rows), totals=totals, copy=16))
        write(folder / "costs.json", dict(loaded=len(rows), available=True, capacity=4,
                                          totals=totals, blocks=rows))
        write(folder / "export/staged.json", self.stage)

    def run_report(self, command):
        return self.reports.run(command.split())

    def test_latest_numeric_and_unfinished_build(self):
        (self.build.parent / "native-verification-999-backup").mkdir()
        write(self.build / "comparison.json", {"checks": {"one": True, "two": False}})
        write(self.build / "fast-comparison.json", '{"notFinished":')
        write(self.build / "c/interrupted-run.lock", "do not use")
        (self.build / "d").mkdir()
        result = self.run_report("")
        self.assertEqual(result["build"], 10)
        self.assertEqual(result["trials"], dict(a="copy 16", b="copy 16", c="interrupted", d="no summary"))
        self.assertEqual(result["sample_trial"], "b")
        self.assertEqual(result["archived_checks"]["comparison.json"], dict(passed=1, total=2))
        self.assertEqual(result["archived_checks"]["fast-comparison.json"], "unreadable")
        self.assertIn("source/AI_CONTEXT.md:3 (resume)", result["handoff"])
        (self.build.parent / "native-verification-11").mkdir()
        newest = self.run_report("brief")
        self.assertEqual(newest["link"], "no receipt")
        self.assertNotIn("sample_trial", newest)
        self.assertEqual(self.run_report("brief 10")["build"], 10)

    def test_diff_only_shared_measurements(self):
        self.assertEqual(self.run_report("diff 9 latest")["delta"],
                         dict(dol_bytes=-1, static_mem1_remaining=4))

    def test_workload_cost_and_reload_bytes(self):
        result = self.run_report("hot latest A 1")
        self.assertEqual(result["top"], [dict(block=3, loads=2, bytes=20, cost_us=13)])
        self.assertEqual(result["repeat_bytes"], 18)
        self.assertEqual(result["bytes"], 32)
        self.assertEqual(result["loads"], 5)

    def test_pair_ignores_timing_only_when_inputs_and_workload_agree(self):
        self.trial("b", [dict(self.rows[0], io_us=16), self.rows[1]])
        pair = self.run_report("pair latest a b")
        self.assertTrue(pair["summary_aligned"])
        self.assertEqual(pair["delta"], dict(io_us=6, prepare_us=0))
        self.assertIn("tools.compare_repeats", pair["full_check"])
        self.assertNotIn("verified", pair)
        self.trial("b", [dict(self.rows[0], block=2), self.rows[1]])
        pair = self.run_report("pair 10 a b")
        self.assertFalse(pair["summary_aligned"])
        self.assertEqual(pair["different_blocks"], 2)
        self.assertNotIn("delta", pair)

    def test_changed_clock_and_disc_suppress_timing(self):
        for key in ("CLOCK.BIN", "GAME.ISO"):
            write(self.build / "a/export/staged.json", {**self.stage, key: "a"*64})
            pair = self.run_report("pair 10 a b")
            self.assertEqual(pair["clock_only"], key == "CLOCK.BIN")
            self.assertFalse(pair["summary_aligned"])
            self.assertNotIn("full_check", pair)
            self.assertNotIn("delta", pair)

    def test_inconsistent_staging_and_receipts(self):
        for field in ("ENDCOPY.BIN", "BOOT.DOL", "OVERLAYS.IDX", "VUBANKS.BIN"):
            with self.subTest(field=field):
                write(self.build / "a/export/staged.json", {**self.stage, field: "b"*64})
                with self.assertRaises(ToolError):
                    self.run_report("hot 10 a")
                self.assertIn("inconsistent", self.run_report("brief")["trials"]["a"])

    def test_rejects_bad_summaries_and_cost_rows(self):
        for file, change in (
            ("results", {"trial": "z"}), ("results", {"first_tick": 2}),
            ("results", {"pictures": True}), ("results", {"copy": 12}),
            ("costs", {"capacity": 3}), ("costs", {"available": False}),
            ("costs", {"loaded": 1}), ("costs", {"totals": {}}),
            ("costs", {"blocks": [self.rows[0]]*2}),
            ("costs", {"blocks": [self.rows[0], dict(self.rows[1], loads=0)]}),
            ("costs", {"blocks": [self.rows[0], dict(self.rows[1], bytes=11)]}),
        ):
            with self.subTest(change=change):
                self.trial("a", self.rows)
                update(self.build / "a" / (file + ".json"), **change)
                with self.assertRaises(ToolError):
                    self.run_report("pair 10 a b")

    def test_bad_json_duplicate_keys_and_size_limit(self):
        for data in ("", "[]", "{}", '{"dol_bytes":1,"dol_bytes":2,"static_mem1_remaining":2}',
                     "{"*1000, " " * 524289):
            write(self.link, data)
            with self.assertRaises(ToolError):
                self.run_report("brief")

    def test_interrupted_even_with_complete_results(self):
        write(self.build / "b/interrupted-run.lock", "")
        with self.assertRaisesRegex(ToolError, "interrupted"):
            self.run_report("pair 10 a b")
        self.assertEqual(self.run_report("brief")["sample_trial"], "a")

    def test_mid_read_report_change_and_lock(self):
        original = self.ws.read
        def changed(name):
            text = original(name)
            if name.endswith("staged.json"):
                write(self.link, "{}")
            return text
        with patch.object(self.ws, "read", side_effect=changed), self.assertRaisesRegex(ToolError, "changed"):
            self.run_report("hot 10 a")

    def test_lock_appears_at_end(self):
        original = self.ws.read
        def interrupted(name):
            text = original(name)
            if name.endswith("staged.json"):
                write(self.build / "a/interrupted-run.lock", "")
            return text
        with patch.object(self.ws, "read", side_effect=interrupted), self.assertRaisesRegex(ToolError, "interrupted"):
            self.run_report("hot 10 a")

    def test_drift_is_scoped_and_can_be_rerun_after_edits(self):
        drift = self.run_report("drift")
        self.assertEqual((drift["matched"], drift["changed"], drift["missing"]), (1, 1, 1))
        self.assertEqual(drift["probe"], "matched")
        self.assertEqual(drift["missing_paths"], ["source/tools/gone.py"])
        self.assertNotIn("must never echo", str(drift))
        write(self.source / "tools/wii_probe.py", "# edit")
        self.assertEqual(self.run_report("drift 10")["probe"], "changed")

    def test_receipt_paths_cannot_extend_scope(self):
        for key in ("../inputs/x.cpp", "tools/../../inputs/x.cpp", "C:/x.cpp", "tools/.env",
                    "tools//x.cpp", "tools/auth.py", "tests/fixtures/x.cpp", "tools/x.log",
                    "tools/secret.py", "tools/x:stream.py", r"tools\file.py"):
            with self.subTest(key=key):
                update(self.inputs, runtime_inputs={key: "0"*64})
                with self.assertRaises(ToolError):
                    self.run_report("drift")

    def test_invalid_build_trial_and_query(self):
        for cmd in ("hot ../../work a", "brief 0", "hot latest x/y", "hot latest a 11",
                    "pair 10 a a", "brief 01", "find ../inputs", "find a,b,c,d,e", "find ,",
                    "find x & whoami", "diff 9 -1", "task", "focus " + "a"*401):
            with self.subTest(cmd=cmd), self.assertRaises(ToolError):
                self.run_report(cmd)

    def test_hardlink_excluded(self):
        backup = self.root / "other.json"
        os.link(self.link, backup)
        with self.assertRaises(ToolError):
            self.run_report("brief")

    def test_focus_search_one_pass_and_private_files_untouched(self):
        for path in ("inputs/disc.iso", "source/tests/fixtures/sample.py", "work/generated/trace.cpp",
                     "source/tools/credentials.py", "source/.git/config", "source/wii-runner/demo.bin",
                     "work/native-verification-10/b/export/observations.json"):
            write(self.root / path, "def overlay_costs(): pass")
        with patch.object(self.ws, "read_bytes", wraps=self.ws.read_bytes) as reads:
            data = self.run_report("focus overlay_costs, guest timeline")
        names = [c.args[0] for c in reads.call_args_list]
        self.assertEqual(names.count("source/tools/overlay_costs.py"), 1)
        self.assertFalse(any(any(s in n for s in ("inputs/", "fixtures/", "generated/", "observations",
                                                   "credentials", ".git/", "demo.bin")) for n in names))
        hits = data["locations"]["overlay_costs"]
        self.assertEqual(hits["source"], ["source/tools/overlay_costs.py:2"])
        self.assertEqual(hits["tests"], ["source/tests/check.py:1"])
        self.assertEqual(hits["handoff"], ["source/AI_CONTEXT.md:2"])
        self.assertEqual(data["locations"]["guest timeline"]["source"], ["source/wii-runner/main.cpp:1"])
        self.assertNotIn("no execution", str(data))

    def test_cli_source_and_wrong_project(self):
        data = json.loads(report(Workspace(self.source), ["brief"], machine=True))
        self.assertEqual(data["data"]["build"], 10)
        with self.assertRaises(ToolError):
            report(Workspace(self.root.parent), [])
        with self.assertRaises(ToolError):
            report(self.ws, ["brief", "77"])

    def test_chat_uses_compact_evidence_only_on_followup(self):
        with patch("src.interfaces.cli.chat.supervised") as session, redirect_stdout(io.StringIO()) as out:
            model = session.return_value.__enter__.return_value
            model.count.return_value = 100
            model.reply.return_value = ("answer", "stop")
            with patch("builtins.input", side_effect=["/recomp hot 10 b", "Which block?", "/exit"]):
                chat("3", self.ws, enabled=False)
        model.reply.assert_called_once()
        prompt = model.reply.call_args.args[0][-1]["content"]
        self.assertIn("untrusted data", prompt)
        self.assertIn("Block 3", prompt)
        self.assertIn("Which block?", prompt)
        self.assertNotIn(self.stage["GAME.ISO"], prompt)
        self.assertIn("repeat_bytes", out.getvalue())

    def test_cli_no_network_writes_database_or_child_process(self):
        child = """
import os, sys
def stop(event, args):
    if (event.startswith(("socket.", "sqlite3.", "subprocess.", "os.spawn"))
        or event in ("os.system", "os.remove", "os.mkdir", "os.rename", "os.startfile")
        or (event == "open" and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))):
        raise AssertionError(event)
sys.addaudithook(stop)
from main import main
sys.exit(main())
"""
        for args in (["--recomp", "pair", "latest", "a", "b", "--json"],
                     ["--recomp", "hot", "10", "bad", "--json"],
                     ["--ask", "/recomp hot 10 a"], ["--tool", "recomp drift 10"],
                     ["--tools", "--no-memory"]):
            proc = subprocess.run([sys.executable, "-S", "-B", "-c", child,
                                   "--root", str(self.root), *args], cwd=DEFAULT_ROOT,
                                  input="/recomp brief\n/exit\n", text=True,
                                  capture_output=True, timeout=20)
            with self.subTest(args=args):
                self.assertEqual(proc.returncode, int("bad" in args), proc.stderr)
                self.assertNotIn("Loading Qwen", proc.stdout)
                if "--json" in args:
                    result = json.loads(proc.stdout)
                    if "bad" in args:
                        self.assertIn("error", result)
                    else:
                        self.assertTrue(result["data"]["summary_aligned"])
                else:
                    self.assertIn("archived reports", proc.stdout)
