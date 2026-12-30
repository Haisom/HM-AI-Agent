"""Minimal local MCP client plus offline delegation tests."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import haisom_connector as bridge
from src.application.delegate import delegate, MAX_RESULT
from src.domain.project import ToolError
from src.infrastructure.ai.local import _model_slot
from src.infrastructure.tools.workspace import Workspace, DEFAULT_ROOT


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="haisom_job_", dir=DEFAULT_ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "folder with spaces" / "PS2-to-Wii-Recomp"
        (self.root / "work").mkdir(parents=True)
        code = self.root / "source/tools/quad.py"
        code.parent.mkdir(parents=True)
        code.write_text("def quad(x):\n    return 4*x\n", encoding="utf-8")
        self.ws = Workspace(self.root)

    def invoke_cli(self, *args, status=0):
        proc = subprocess.run([sys.executable, "-I", "-S", "-B", str(DEFAULT_ROOT/"haisom_connector.py"),
                               *map(str, args)], cwd=self.root.parent, input="", text=True,
                              capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return json.loads(proc.stdout)

    def test_one_shot_machine_result_and_errors(self):
        ok = self.invoke_cli("--root", self.root, "--json", "find quad")
        self.assertTrue(ok["ok"])
        self.assertIn("source/tools/quad.py:1", ok["result"])
        for root, command in ((self.root.parent, "find quad"), (self.root, "hot latest bad")):
            result = self.invoke_cli("--root", root, "--json", command, status=1)
            self.assertFalse(result["ok"])
            self.assertIn("error", result)
            self.assertNotIn(str(self.root), result["error"])

    def test_generated_configs_launch_with_fixed_root_from_unrelated_folder(self):
        for layout in ("mcpServers", "servers"):
            with self.subTest(layout=layout):
                config = self.invoke_cli("--root", self.root, "--config", layout)
                spec = config[layout]["haisom_recomp"]
                self.assertTrue(Path(spec["command"]).is_absolute())
                self.assertEqual(spec.get("type", "stdio"), "stdio")
                def request(i, **args):
                    return json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                       "params": {"name": "haisom_delegate", "arguments": args}}) + "\n"
                data = request(1, task="find quad") + request(2, task="find quad", root="C:/")
                proc = subprocess.run([spec["command"], *spec["args"]], input=data,
                                      cwd=DEFAULT_ROOT, text=True, capture_output=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                ok, rejected = [json.loads(line)["result"] for line in proc.stdout.splitlines()]
                self.assertIn("quad.py:1", ok["content"][0]["text"])
                self.assertFalse(ok["isError"])
                self.assertTrue(rejected["isError"])

    def test_isolated_stdio_discovery_and_ping(self):
        requests = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                    {"id": 3, "method": "ping"}]
        data = "".join(json.dumps(dict(jsonrpc="2.0", **r))+"\n" for r in requests)
        child = subprocess.run([sys.executable, "-I", "-B", "-S", str(DEFAULT_ROOT/"haisom_connector.py")],
                               input=data, text=True, capture_output=True, cwd=self.root, timeout=15)
        self.assertEqual(child.returncode, 0, child.stderr)
        replies = [json.loads(line) for line in child.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        tools = replies[1]["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["haisom_delegate", "haisom_rea", "haisom_collaborate"])
        self.assertEqual(replies[2]["result"], {})

    def test_previous_tool_name_remains_callable(self):
        result = bridge.dispatch("tools/call", {"name": "hm_collaborate", "arguments": {"question": "6*7"}})
        self.assertEqual(json.loads(result["result"]["content"][0]["text"])["answer"], "42")

    def test_fast_call_no_model(self):
        params = {"name": "haisom_delegate", "arguments": {"task": "find quad"}}
        with patch.object(bridge, "_project", return_value=self.ws), patch("src.application.delegate.inference") as model:
            result = bridge.dispatch("tools/call", params)["result"]
        model.assert_not_called()
        self.assertFalse(result["isError"])
        self.assertIn("source/tools/quad.py:1", result["content"][0]["text"])

    def test_no_unrequested_methods_paths_or_execution(self):
        with patch.object(bridge, "_project", return_value=self.ws), patch("src.application.delegate.inference") as model:
            for args in ({"task": "find quad", "root": "C:/"}, {"task": "x", "topic": "source/../inputs/x:1"},
                         {"task": "x", "topic": "source/tools/quad.py:99"}, {"task": "brief\nnext"}, {},
                         {"task": "x"*501}, {"task": 3}, {"task": "find ../secret"}):
                self.assertTrue(bridge.call(args)[1], args)
            model.assert_not_called()
        self.assertIn("error", bridge.dispatch("tools/call", {"name": "exec"}))
        self.assertIn("error", bridge.dispatch("shell", {}))

    def test_local_review_only_sees_selected_code_and_is_capped(self):
        with patch("src.application.delegate.inference") as launch:
            model = Mock()
            launch.return_value.__enter__.return_value = (model, None)
            model.count.return_value = 80
            model.reply.return_value = ("x"*4000, "length")
            for topic in ("quad", "source/tools/quad.py:2", ""):
                text = delegate(self.ws, "What does quad return?", topic)
                self.assertIn("unverified", text)
                self.assertLessEqual(len(text), MAX_RESULT)
                self.assertIn("return 4*x", model.reply.call_args.args[0][-1]["content"])
            self.assertEqual(launch.call_count, 3)
            self.assertEqual(launch.call_args.args, ("3",))
            self.assertIn("No matching", delegate(self.ws, "look up", "nonexistent"))
            self.assertEqual(launch.call_count, 3)

    def test_invalid_request_does_not_break_next_message(self):
        stream = io.BytesIO(b"not json\n" + b"x"*70000 + b'\n{"jsonrpc":"2.0","id":4,"method":"ping"}\n')
        out = io.StringIO()
        bridge.serve(stream, out)
        a, b, c = map(json.loads, out.getvalue().splitlines())
        self.assertTrue("error" in a and "error" in b)
        self.assertEqual(c["result"], {})

    @unittest.skipUnless(os.name == "nt", "Windows local runtime")
    def test_exclusive_model_lease(self):
        with _model_slot():
            with self.assertRaisesRegex(ToolError, "busy"), _model_slot():
                self.fail()
            self.assertIn("quad.py", delegate(self.ws, "find quad"))
        with _model_slot():
            pass
