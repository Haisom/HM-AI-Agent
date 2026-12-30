"""Public synthetic questions only. Live providers are not needed for this suite."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import haisom_connector
from src.application.collaboration import Coordinator
from src.domain.project import ToolError
from src.infrastructure.ai import peers
from src.infrastructure.tools.workspace import DEFAULT_ROOT
from src.interfaces.cli.chat import chat
from src.interfaces.cli import sampling


def packet(**data):
    return (json.dumps(dict(jsonrpc="2.0", **data)) + "\n").encode()


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="haisom_peers_", dir=DEFAULT_ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for p in (patch.object(peers, "DB", self.root / "usage.sqlite3"),
                  patch.object(peers, "LOCAL", self.root), patch.dict(os.environ, {"HAISOM_PEER_ACTIVE": ""})):
            p.start()
            self.addCleanup(p.stop)
        self.model = Mock()
        self.model.structured.return_value = {"decision": "uncertain", "answer": "PRIVATE local draft"}
        self.bot = Coordinator("codex")

    def test_calculator_never_loads_model_or_peer(self):
        with patch("src.application.collaboration.inference") as launch, patch.object(peers, "codex") as send:
            for query in ("2 + 3", "calculate 10 / 2", "calc 5"):
                answer = self.bot.ask(query)
                self.assertEqual(float(answer["answer"]), 5)
                self.assertEqual(answer["attempts"], 0)
            launch.assert_not_called()
            send.assert_not_called()
        self.assertFalse(peers.DB.exists())

    def test_offline_is_default_even_for_reviews(self):
        with patch.object(peers, "codex") as send:
            result = Coordinator().ask("Do we know?", review=True, model=self.model)
            self.assertEqual(result["state"], "uncertain")
            self.assertEqual(result["attempts"], 0)
            send.assert_not_called()
        self.assertFalse(peers.DB.exists())

    def test_local_success_and_session_cache(self):
        self.model.structured.return_value = dict(decision="answer", answer="Sure")
        with patch.object(peers, "codex") as send:
            self.assertEqual(self.bot.ask("Solved?", model=self.model)["answer"], "Sure")
            self.assertTrue(self.bot.ask("Solved?", model=self.model)["cached"])
            send.assert_not_called()
            self.model.structured.assert_called_once()
            self.bot.clear()
            self.bot.ask("Solved?", model=self.model)
            self.assertEqual(self.model.structured.call_count, 2)

    def test_uncertainty_auto_routes_exact_public_question_once(self):
        q = "When is a layout comparison insufficient?"
        with patch.object(peers, "codex", return_value=("Compare behavior.", {"output_tokens": 3})) as send:
            answer = self.bot.ask(q, model=self.model)
            self.assertEqual(answer["source"], "codex")
            self.assertEqual(answer["reason"], "uncertain")
            self.assertEqual(answer["attempts"], 1)
            self.assertNotIn("PRIVATE", json.dumps(answer))
            hit = self.bot.ask(q, model=self.model)
            self.assertEqual((hit["attempts"], hit["usage"]), (0, {}))
            send.assert_called_once_with(q)
        self.assertNotIn(q.encode(), peers.DB.read_bytes())

    def test_decline_private_questions_and_no_file_forwarding(self):
        with patch.object(peers, "codex") as send:
            for text in (r"inspect C:\notes.txt", "test admin@example.org", "Use password=foo",
                         "Open game.iso", "Look at https://example.org", "Bearer something",
                         "print my API_KEY", "share private.key", "sk-" + "x"*40, "token=test",
                         "Use src/util", "Check 10.0.0.1", "Read data.ini"):
                with self.subTest(text=text):
                    answer = self.bot.ask(text, review=True, model=self.model)
                    self.assertEqual(answer["state"], "held")
            send.assert_not_called()
        self.assertFalse(peers.DB.exists())

    def test_no_provider_on_bad_local_response_or_invalid_question(self):
        self.model.structured.return_value = {"decision": "ask", "answer": "/win open"}
        with patch.object(peers, "codex") as send:
            self.assertEqual(self.bot.ask("Question", model=self.model)["state"], "local_unavailable")
            for text in ("", " ", "a\nb", "x"*481, "bad\x1b", "calc 2/0", "calc __import__"):
                with self.assertRaises(ToolError):
                    self.bot.ask(text, model=self.model)
            send.assert_not_called()

    def test_limits_survive_restarts_and_failures(self):
        with patch.object(peers, "codex", side_effect=TimeoutError("private internal error")) as send:
            r1 = Coordinator("codex", 1).ask("1+2", review=True)
            r2 = Coordinator("codex", 1).ask("3+4", review=True)
            self.assertEqual(r1["attempts"], 1)
            self.assertNotIn("private internal", r1["note"])
            self.assertEqual(r2["attempts"], 0)
            self.assertIn("limit", r2["note"])
            send.assert_called_once()
        with sqlite3.connect(peers.DB) as db:
            db.execute("UPDATE calls SET day='2000-01-01'")
        db.close()
        with peers.reserve("codex", 1) as remaining:
            self.assertEqual(remaining, 0)

    def test_one_inflight_peer_and_no_recursion(self):
        with peers.reserve("codex", 4), ThreadPoolExecutor(1) as pool:
            denied = pool.submit(self.bot.ask, "3+2", review=True).result()
            self.assertEqual(denied["attempts"], 0)
            self.assertIn("active", denied["note"])
        with patch.dict(os.environ, {"HAISOM_PEER_ACTIVE": "1"}), self.assertRaises(ToolError):
            self.bot.ask("5+5", review=True)
        with peers.reserve("compatible", 4):
            pass

    def test_status_is_read_only_and_shared(self):
        self.assertEqual(self.bot.status()["remaining"], 4)
        self.assertFalse(peers.DB.exists())
        with peers.reserve("client", 4):
            self.assertEqual(self.bot.status()["remaining"], 3)
        self.assertIn("3 of 4", self.bot.handle("/collaborate status"))
        self.assertEqual(Coordinator("compatible", 1).status()["remaining"], 0)

    def test_client_cancellation_and_expiry(self):
        channel = sampling.Sampling(io.BytesIO(packet(method="notifications/cancelled",
                                                       params={"requestId": 2})), lambda _: None)
        channel.parent = 2
        with self.assertRaisesRegex(ToolError, "cancelled"):
            channel.ask("Public test?")
        with patch.object(sampling, "TIMEOUT", 0), self.assertRaisesRegex(ToolError, "timed out"):
            channel.ask("Public test?")

    def test_reject_untrusted_endpoint_actions_and_redirects(self):
        with patch.dict(os.environ, {"HAISOM_PEER_URL": "https://example.invalid/v1/chat/completions",
                                     "HAISOM_PEER_MODEL": "demo", "HAISOM_PEER_API_KEY": "unused"}), \
                patch.object(peers, "HTTPSConnection") as connection:
            reply = connection.return_value.getresponse.return_value.__enter__.return_value
            for code, body in ((302, b""), (200, b"x"*65537), (200, json.dumps({
                    "choices": [{"finish_reason": "stop", "message": {"role": "assistant",
                    "content": "no", "tool_calls": [{"name": "edit"}]}}]}).encode())):
                reply.status = code
                reply.read.return_value = body
                with self.assertRaises(ToolError):
                    peers.compatible("Public test?")
            self.assertEqual(connection.call_count, 3)

    def test_review_does_not_override_exact_result(self):
        with patch.object(peers, "codex", return_value=("6", {})):
            answer = self.bot.ask("2+2", review=True)
            self.assertEqual(answer["answer"], "4")
            self.assertFalse(answer["agrees"])

    def test_codex_stdin_isolated_and_argv_fixed(self):
        events = [{"type": "item.completed", "item": {"type": "agent_message", "text": "Ok"}},
                  {"type": "turn.completed", "usage": {"input_tokens": 42, "private": "text"}}]
        proc = Mock(returncode=0, stdout=b"".join(packet(**e) for e in events))
        with patch.object(peers, "_codex_executable", return_value="codex"), \
                patch.dict(os.environ, {"HAISOM_PEER_API_KEY": "private"}), \
                patch.object(subprocess, "run", return_value=proc) as launch:
            self.assertEqual(peers.codex("Public test?"), ("Ok", {"input_tokens": 42}))
            args, kwargs = launch.call_args
            self.assertIn("read-only", args[0])
            self.assertIn("--ephemeral", args[0])
            self.assertIn("--no-subagents", args[0])
            self.assertNotIn("Public test?", args[0])
            self.assertTrue(kwargs["input"].endswith(b"Public test?"))
            self.assertNotIn("HAISOM_PEER_API_KEY", kwargs["env"])
            self.assertEqual(kwargs["env"]["HAISOM_PEER_ACTIVE"], "1")
            self.assertNotIn("shell", kwargs)
            self.assertFalse(Path(kwargs["cwd"]).exists())

    def test_codex_rejects_actions_and_incomplete_turns(self):
        for data in ({"type": "item.started", "item": {"type": "command_execution"}},
                     {"type": "turn.failed"}, {"type": "turn.completed", "usage": {}},
                     {"type": "item.completed", "item": {"type": "agent_message", "text": "partial"}}):
            with self.assertRaises(ToolError):
                peers._codex_result(packet(**data))

    def test_endpoint_restrictions(self):
        for url in ("http://example.com", "https://user:pw@example.com", "file:///etc",
                    "https://example.org/v1/chat/completions?key=x", "http://localhost",
                    "http://127.0.0.1/other", "http://127.0.0.1@host"):
            if not url.endswith(("x", "other")):
                url += "/v1/chat/completions"
            with patch.dict(os.environ, {"HAISOM_PEER_URL": url, "HAISOM_PEER_MODEL": "demo"}):
                with self.assertRaises(ToolError):
                    peers._endpoint()

    def test_compatible_http_exchange_on_loopback(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.end_headers()
                item = {"message": {"role": "assistant", "content": "Test the boundary."}, "finish_reason": "stop"}
                self.wfile.write(json.dumps({"choices": [item]}).encode())

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.timeout = 5
            thread = threading.Thread(target=server.handle_request)
            thread.start()
            url = "http://127.0.0.1:%s/v1/chat/completions" % server.server_port
            with patch.dict(os.environ, {"HAISOM_PEER_URL": url, "HAISOM_PEER_MODEL": "demo"}):
                result = Coordinator("compatible").ask("Which test?", model=self.model)
            thread.join(timeout=6)
        self.assertEqual(result["answer"], "Test the boundary.")
        self.assertEqual(seen[0][1]["messages"][-1]["content"], "Which test?")
        self.assertNotIn("PRIVATE", str(seen))

    def test_inbound_client_cannot_select_peer_or_raise_budget(self):
        for args in ({"question": "2+2", "peer": "codex"}, {"question": "2+2", "review": "no"},
                     {"question": "2+2", "limit": 1000}, {"question": "2+2", "url": "file:///etc"}):
            with self.subTest(args=args):
                result = haisom_connector.dispatch("tools/call", {"name": "haisom_collaborate", "arguments": args})
                self.assertTrue(result["result"]["isError"])
        self.assertFalse(peers.DB.exists())

    def exchange(self, reply, capability=True, nested=False):
        requests = [packet(id=1, method="initialize", params={"capabilities": {"sampling": {}} if capability else {}}),
                    packet(method="notifications/initialized"),
                    packet(id=2, method="tools/call", params={"name": "haisom_collaborate",
                          "arguments": {"question": "11+7", "review": True}})]
        if nested:
            requests.extend([requests[-1], packet(id=3, method="ping"), packet(id="wrong", result={})])
        requests.append(packet(id="haisom-known", result=reply))
        out = io.StringIO()
        with patch.object(sampling.secrets, "token_hex", return_value="known"):
            haisom_connector.serve(io.BytesIO(b"".join(requests)), out, coordinator=Coordinator("client"))
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_sampling_returns_to_same_client_and_blocks_recursion(self):
        answer = {"role": "assistant", "content": {"type": "text", "text": "18"}, "stopReason": "endTurn"}
        replies = self.exchange(answer, nested=True)
        _, request, nested, ping, final = replies
        self.assertEqual(request["method"], "sampling/createMessage")
        self.assertEqual(request["params"]["includeContext"], "none")
        self.assertEqual(request["params"]["messages"][0]["content"]["text"], "11+7")
        self.assertIn("error", nested)
        self.assertEqual(ping["result"], {})
        self.assertTrue(json.loads(final["result"]["content"][0]["text"])["agrees"])

    def test_client_without_sampling_and_non_text_refused(self):
        replies = self.exchange({}, capability=False)
        self.assertEqual(len(replies), 2)
        self.assertTrue(replies[-1]["result"]["isError"])
        self.assertFalse(peers.DB.exists())
        replies = self.exchange({"role": "assistant", "content": {"type": "tool_use"}})
        self.assertTrue(replies[-1]["result"]["isError"])

    def test_chat_uses_already_loaded_model_and_does_not_run_replies(self):
        self.model.count.return_value = 40
        self.model.reply.return_value = ("done", "stop")
        with patch("src.interfaces.cli.chat.supervised") as session, \
                patch("src.application.collaboration.inference") as launch, \
                patch.object(peers, "codex", return_value=("/win awake 10", {})) as send, \
                patch("builtins.input", side_effect=["/collaborate Help please", "Why?", "/exit"]), \
                redirect_stdout(io.StringIO()) as out:
            session.return_value.__enter__.return_value = self.model
            chat("3", enabled=False, coordinator=self.bot)
        send.assert_called_once_with("Help please")
        launch.assert_not_called()
        self.model.structured.assert_called_once()
        self.model.reply.assert_called_once()
        self.assertIn("untrusted data", self.model.reply.call_args.args[0][-1]["content"])
        self.assertIn("/win awake 10", out.getvalue())

    def test_offline_cli_calculation_runs_without_model(self):
        p = subprocess.run([sys.executable, "-S", "-B", "main.py", "--collaborate", "23*31", "--json"],
                           cwd=DEFAULT_ROOT, capture_output=True, text=True, timeout=25)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["answer"], "713")
