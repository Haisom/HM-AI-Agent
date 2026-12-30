"""Synthetic fixtures for REA. No project checkout or game files required."""
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import haisom_connector
from src.application import rea
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace
from src.interfaces.cli.chat import ask_once


def dol(entry=0x80004000, size=32, bss=64):
    w = [0]*64
    w[0], w[18], w[36] = 256, 0x80004000, size
    w[7], w[25], w[43] = 384, 0x80005000, 32
    w[54:57] = [0x80006000, bss, entry]
    return struct.pack(">64I", *w) + bytes(160)


class ReaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="haisom rea ", dir=DEFAULT_ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = Workspace(self.root)
        self.path = self.root / "demo file.dol"
        self.path.write_bytes(dol())

    def test_unsafe_paths_and_actions_rejected_before_launch(self):
        with patch("src.application.rea.subprocess.run") as launch:
            for path in ("../outside.dol", r"\\server\file.dol", "a.iso", "x.dol:xx", ".hidden.dol",
                         "auth.dol", "missing.dol"):
                with self.subTest(path=path), self.assertRaises(ToolError):
                    rea.analyze(self.ws, "inspect", path)
            with self.assertRaises(ToolError):
                rea.analyze(self.ws, "execute", self.path.name)
            for addr in ("0x100000000", "0x-42", "-1", "4294967296", "2 + 2"):
                with self.assertRaises(ToolError):
                    rea.analyze(self.ws, "map", self.path.name, address=addr)
            self.path.write_bytes(b"x"*255)
            with self.assertRaises(ToolError):
                rea.analyze(self.ws, "inspect", self.path.name)
            launch.assert_not_called()

    def test_no_body_or_path_reaches_parser(self):
        with self.path.open("ab") as f:
            f.write(b"never pass this payload")
            f.truncate(5 << 20)
        with patch("src.application.rea._parse", side_effect=ToolError("stop")) as parse:
            with self.assertRaisesRegex(ToolError, "stop"):
                rea.analyze(self.ws, "inspect", self.path.name)
        parse.assert_called_once_with([(dol()[:256], 5 << 20)], None)

    def test_missing_runtime_is_explicit(self):
        with patch("src.application.rea.os.get_exec_path", return_value=[]):
            with self.assertRaisesRegex(ToolError, "Node.js"):
                rea.analyze(self.ws, "status")

    def test_mcp_bound_to_workspace(self):
        tools = haisom_connector.dispatch("tools/list", {}, self.ws)["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["haisom_rea", "haisom_collaborate"])
        for args in ({"action": "status", "root": "C:/"}, {"action": "inspect", "path": "../x.dol"},
                     {"action": "map", "address": 7}, {"action": "execute"}, None):
            result = haisom_connector.dispatch("tools/call", {"name": "haisom_rea", "arguments": args}, self.ws)
            self.assertTrue(result["result"]["isError"])

    def test_interactive_command_without_model(self):
        with patch("src.application.rea.analyze", return_value={"sections": 2}) as analyze, \
                patch("src.interfaces.cli.chat.supervised") as model, redirect_stdout(io.StringIO()) as out:
            ask_once("3", self.ws, '/rea inspect "demo file.dol"')
        model.assert_not_called()
        analyze.assert_called_once_with(self.ws, "inspect", path=self.path.name)
        self.assertIn("sections: 2", out.getvalue())

    @unittest.skipUnless(shutil.which("node"), "Optional Node.js runtime missing")
    def test_actual_parser_status_inspect_and_rejection(self):
        self.assertTrue(rea.analyze(self.ws, "status")["ready"])
        item = rea.analyze(self.ws, "inspect", self.path.name)
        self.assertEqual((item["sections"], item["entry_offset"], item["text_bytes"],
                          item["data_bytes"], item["zero_fill_bytes"]), (2, "0x100", 32, 32, 64))
        self.path.write_bytes(dol(entry=0x80005000))
        with self.assertRaisesRegex(ToolError, "REA rejected"):
            rea.analyze(self.ws, "inspect", self.path.name)

    @unittest.skipUnless(shutil.which("node"), "Optional Node.js runtime missing")
    def test_address_mapping_and_zero_fill(self):
        for addr, expected in ((0x8000401f, "0x11f"), (0x80005000, "0x180"),
                               (0x80006000, None), (0x922e0000, None)):
            out = rea.analyze(self.ws, "map", self.path.name, address=hex(addr))
            self.assertEqual(out["file_offset"], expected)
            if addr == 0x80006000:
                self.assertEqual(out["reason"], "zero-fill BSS")

    @unittest.skipUnless(shutil.which("node"), "Optional Node.js runtime missing")
    def test_comparison_does_not_claim_code_equivalence(self):
        other = self.root / "two.dol"
        other.write_bytes(dol()[:-1] + b"x")
        result = rea.analyze(self.ws, "compare", self.path.name, other.name)
        self.assertTrue(result["same_layout"])
        self.assertIn("unverified", result["scope"])
        other.write_bytes(dol(size=64, bss=96))
        result = rea.analyze(self.ws, "compare", self.path.name, other.name)
        self.assertFalse(result["same_layout"])
        self.assertEqual(result["delta"]["text_bytes"], 32)
        self.assertEqual(result["delta"]["bss_bytes"], 32)

    @unittest.skipUnless(shutil.which("node"), "Optional Node.js runtime missing")
    def test_real_standalone_mcp_process_from_unrelated_directory(self):
        params = {"name": "haisom_rea", "arguments": {"action": "inspect", "path": self.path.name}}
        records = [{"method": "initialize", "id": 1}, {"method": "notifications/initialized"},
                   {"method": "tools/list", "id": 2}, {"method": "tools/call", "id": 3, "params": params}]
        lines = "".join(json.dumps(dict(jsonrpc="2.0", **r)) + "\n" for r in records)
        config = haisom_connector.client_config("mcpServers", self.ws)["mcpServers"]["haisom_rea"]
        p = subprocess.run([config["command"], *config["args"]], cwd=self.root, text=True, input=lines,
                           timeout=45, capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        _, listing, answer = [json.loads(line)["result"] for line in p.stdout.splitlines()]
        self.assertEqual([t["name"] for t in listing["tools"]], ["haisom_rea", "haisom_collaborate"])
        self.assertFalse(answer["isError"], answer)
        self.assertEqual(json.loads(answer["content"][0]["text"])["sections"], 2)
