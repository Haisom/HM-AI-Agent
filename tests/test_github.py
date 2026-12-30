"""GitHub App tests use only synthetic credentials and disposable fixtures."""
import base64
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from src.application import github as flow
from src.domain.github import operation, repository
from src.domain.project import ToolError
from src.infrastructure.ai.local import LOCAL
from src.infrastructure.tools import github as api
from src.infrastructure.tools import https
from src.infrastructure.tools.workspace import DEFAULT_ROOT
from src.interfaces.cli import github as cli

REPO = "example/project"
CLIENT = "Iv1.abcdef1234567890"
USER = "ghu_" + "a"*32
APP = "ghs_1234_" + "b"*650 + ".test.signature"
SHA = "f"*40
INFO = {"user_code": "TEST-CODE", "verification_uri": api.VERIFY, "device_code": "c"*40,
        "interval": 5, "expires_in": 900}
INSTALL = {"id": 42, "account": {"login": "example"}}
CONFIG = {"HAISOM_GITHUB_JOB_REPO": REPO, "HAISOM_GITHUB_JOB_CLIENT_ID": CLIENT,
          "HAISOM_GITHUB_CLIENT_ID": CLIENT}


def reply(obj):
    return "application/json", json.dumps(obj).encode()


def approve(prompt):
    return " ".join(prompt.split()[1:3])


class Boundaries(unittest.TestCase):
    def test_offline_piped_and_noninteractive_writes_cannot_connect(self):
        code = """
import sys
def audit(event, args):
    if event.startswith(('socket.', 'subprocess.')):
        raise AssertionError(event)
sys.addaudithook(audit)
from main import main
sys.exit(main())
"""
        for args, error in [
                (["--github", REPO], "Offline"),
                (["--github", REPO, "--read", "repo"], "Offline"),
                (["--online", "--github", REPO], "interactive"),
                (["--online", "--github", REPO, "--read", "comment", "1", "hello"], "one read"),
                (["--peer", "codex", "--online", "--github", REPO], "separately")]:
            with self.subTest(args=args):
                p = subprocess.run([sys.executable, "-S", "-B", "-c", code, *args], cwd=DEFAULT_ROOT,
                                   input="approve abcdef\n", text=True, capture_output=True, timeout=45)
                self.assertEqual(p.returncode, 1)
                self.assertIn(error, p.stderr)
                self.assertNotIn("AssertionError", p.stderr)

    def test_no_arbitrary_hosts_paths_refs_or_actions(self):
        for value in ("a/b/c", "../x", "/x", "org/..", "org/.", "a/x?token=abc", "x/a#b", "x/x\r\n"):
            with self.assertRaises(ToolError):
                repository(value)
        for value in ("merge 1", "push origin main", "delete 1", "issue 01", "pull -1", "comment 1",
                      "checks ../x", "checks x?query", "checks x:y", "branch a/b deadbeef",
                      "pr fork:x main title", "pr main main loop", "pr a b title\ncommand", "comment 2 \x1b[31m"):
            with self.subTest(value=value), self.assertRaises(ToolError):
                operation(value)
        for ref in (".name", "x.lock", "a//b", "x.", "x/../b", "refs@{x}", "-arg", "name\\x", "HEAD"):
            with self.assertRaises(ToolError):
                operation(f"branch {ref} {SHA}")

    def test_session_approval_and_no_persistent_or_displayed_token(self):
        answers = iter(["repo", "comment 2 hello", "exit"])
        def read(prompt):
            return approve(prompt) if prompt.startswith("Type") else next(answers)
        with patch("sys.stdin.isatty", return_value=True), redirect_stdout(io.StringIO()) as out, \
                patch.object(out, "isatty", return_value=True), patch("builtins.input", side_effect=read), \
                patch.object(cli, "device_login", return_value=("operator", USER)), \
                patch.object(api, "exchange", side_effect=[reply({"full_name": REPO, "description": USER}),
                                                         reply({"id": 78})]) as wire:
            self.assertEqual(cli.launch([REPO], enabled=True), 0)
        self.assertEqual(wire.call_count, 2)
        self.assertIn("operator", out.getvalue())
        self.assertIn("/issues/2#issuecomment-78", out.getvalue())
        self.assertNotIn(USER, out.getvalue())

    def test_no_writes_from_app_jobs_and_no_ambient_authority(self):
        with patch.object(api, "_app_jwt") as sign, patch.object(api, "exchange") as send, \
                patch.object(api, "LOCAL", LOCAL / "missing-test-profile"):
            for text in ("comment 1 post", "branch feature " + SHA, "pr topic main Title"):
                with self.assertRaises(ToolError):
                    flow.job(REPO, text)
                with self.assertRaises(ToolError):
                    api.request(REPO, operation(text), APP)
            with patch.dict(os.environ, CONFIG), self.assertRaises(ToolError):
                flow.job("other/project", "repo")
            with patch.dict(os.environ, {}, clear=True), self.assertRaises(ToolError):
                flow.job(REPO, "issues")
            sign.assert_not_called()
            send.assert_not_called()

    def test_local_app_settings_support_pinned_owner_with_per_repo_tokens(self):
        LOCAL.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=LOCAL) as tmp, patch.object(api, "LOCAL", Path(tmp)), \
                patch.dict(os.environ, {}, clear=True), patch.object(api, "_app_jwt", return_value="test") as sign:
            folder = Path(tmp)/"github"
            folder.mkdir()
            (folder/"interactive.json").write_text(json.dumps({"CLIENT_ID": CLIENT}), encoding="utf8")
            config = {"JOB_CLIENT_ID": CLIENT, "JOB_REPO": "Example/*"}
            (folder/"job.json").write_text(json.dumps(config), encoding="utf8")
            self.assertEqual(api._client_id("CLIENT_ID"), CLIENT)
            for repo in ("other/project", "example2/project", "example/../outside"):
                with self.assertRaises(ToolError):
                    flow.job(repo, "repo")
            sign.assert_not_called()
            for name in ("project", "different"):
                repo = "example/" + name
                grant = {"token": APP, "permissions": {"metadata": "read"}}
                with patch.object(api, "_request", side_effect=[INSTALL, grant, {"full_name": repo}]) as send:
                    self.assertEqual(flow.job(repo, "repo")["repository"], repo)
                    self.assertEqual(send.call_args_list[1].kwargs["payload"]["repositories"], [name])
            with patch.dict(os.environ, {"HAISOM_GITHUB_JOB_REPO": REPO}), self.assertRaises(ToolError):
                flow.job("example/different", "repo")
            (folder/"job.json").write_text("{", encoding="utf8")
            with self.assertRaises(ToolError):
                flow.job(REPO, "repo")


@patch.dict(os.environ, CONFIG)
class Authentication(unittest.TestCase):
    def test_device_polling_backoff_and_fixed_destinations(self):
        responses = [INFO, {"error": "authorization_pending"}, {"error": "slow_down", "interval": 12},
                     {"access_token": USER, "refresh_token": "ignored"}, {"login": "operator"}]
        with patch.object(api, "exchange", side_effect=map(reply, responses)) as wire, \
                patch.object(api.time, "sleep") as wait, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(api.device_login(), ("operator", USER))
        self.assertEqual([c.args[0] for c in wait.call_args_list], [5, 5, 12])
        self.assertNotIn(USER, output.getvalue())
        self.assertNotIn(INFO["device_code"], output.getvalue())
        self.assertIn("TEST-CODE", output.getvalue())
        calls = wire.call_args_list
        self.assertEqual(calls[0].args[0].url, "https://github.com/login/device/code")
        for call in calls[:-1]:
            self.assertNotIn("Authorization", call.kwargs["headers"])
            self.assertEqual(call.kwargs["method"], "POST")
            self.assertEqual(parse_qs(call.kwargs["body"].decode())["client_id"], [CLIENT])
        self.assertEqual(calls[1].args[0].url, "https://github.com/login/oauth/access_token")
        self.assertEqual(calls[-1].args[0].url, "https://api.github.com/user")
        self.assertEqual(calls[-1].kwargs["headers"]["Authorization"], "Bearer " + USER)

    def test_device_denial_expiry_and_host_spoofing(self):
        for sequence in [[{**INFO, "verification_uri": "https://example.org/login"}],
                         [{**INFO, "user_code": "bad\ncode"}], [{**INFO, "expires_in": 1}],
                         [INFO, {"error": "access_denied"}], [INFO, {"access_token": APP}]]:
            with patch.object(api, "exchange", side_effect=map(reply, sequence)), \
                    patch.object(api.time, "sleep"), redirect_stdout(io.StringIO()), self.assertRaises(ToolError):
                api.device_login()

    def test_installation_selection_and_narrow_permissions_per_job(self):
        for command, permission, result in [
                ("repo", "metadata", {"full_name": REPO}),
                ("issues", "issues", [{"number": 4, "title": "test", "pull_request": {}}]),
                ("pulls", "pull_requests", [{"number": 3}]),
                ("commits", "contents", [{"sha": SHA}]),
                ("checks topic/x", "checks", {"check_runs": [{"name": "build", "conclusion": "success"}]}),
                ("issue 4", "issues", {"number": 4}),
                ("pull 3", "pull_requests", {"number": 3})]:
            grant = {"token": APP, "permissions": {"metadata": "read", permission: "read"},
                     "repositories": [{"full_name": REPO}]}
            with self.subTest(command=command), patch.object(api, "_app_jwt", return_value="synthetic-jwt"), \
                    patch.object(api, "exchange", side_effect=map(reply, [INSTALL, grant, result])) as wire:
                report = flow.job(REPO, command)
                self.assertEqual(report["repository"], REPO)
                self.assertIn(REPO, report["source"])
                lookup, mint, read = wire.call_args_list
                self.assertEqual(lookup.args[0].path, "/repos/example/project/installation")
                self.assertEqual(mint.args[0].path, "/app/installations/42/access_tokens")
                self.assertEqual(json.loads(mint.kwargs["body"]),
                                 {"repositories": ["project"], "permissions": grant["permissions"]})
                self.assertEqual(read.kwargs["method"], "GET")
                self.assertEqual(read.kwargs["headers"]["Authorization"], "Bearer " + APP)
                self.assertNotIn(APP, str(report))
                if command == "checks topic/x":
                    self.assertIn("topic%2Fx", read.args[0].path)
                if command == "issues":
                    self.assertEqual(report["result"][0]["kind"], "pull")

    def test_mismatched_and_excessive_grants_stop_before_the_read(self):
        grant = {"token": APP, "permissions": {"issues": "read"}}
        for responses in [
                [{**INSTALL, "account": {"login": "other"}}], [{**INSTALL, "suspended_at": "now"}],
                [INSTALL, {**grant, "permissions": {"issues": "write"}}],
                [INSTALL, {**grant, "permissions": {"issues": "read", "contents": "read"}}],
                [INSTALL, {**grant, "repositories": [{"full_name": "other/project"}]}]]:
            with patch.object(api, "_app_jwt", return_value="jwt"), \
                    patch.object(api, "exchange", side_effect=map(reply, responses)) as send, \
                    self.assertRaises(ToolError):
                flow.job(REPO, "issues")
            self.assertEqual(send.call_count, len(responses))


class Writes(unittest.TestCase):
    def test_exact_payload_and_per_write_local_approval(self):
        for command, path, body, response in [
                (f"branch topic/test {SHA}", "/git/refs", {"ref": "refs/heads/topic/test", "sha": SHA},
                 {"ref": "refs/heads/topic/test", "object": {"sha": SHA}}),
                ("pr feature main A title", "/pulls", {"head": "feature", "base": "main", "title": "A title"},
                 {"number": 22, "title": "A title", "base": {"ref": "main"}, "head": {"ref": "feature"}}),
                ("comment 5 Review me", "/issues/5/comments", {"body": "Review me"}, {"id": 75})]:
            with self.subTest(command=command), redirect_stdout(io.StringIO()) as out, \
                    patch.object(api, "exchange", return_value=reply(response)) as wire:
                for prompt in (None, lambda _: "", lambda _: "yes"):
                    with self.assertRaises(ToolError):
                        flow.interactive(REPO, command, "operator", USER, prompt)
                wire.assert_not_called()
                def approve_exact(prompt):
                    self.assertIn(json.dumps(body, indent=2), out.getvalue())
                    self.assertIn(REPO + path, out.getvalue())
                    self.assertIn("operator", out.getvalue())
                    return approve(prompt)
                report = flow.interactive(REPO, command, "operator", USER, approve_exact)
                self.assertIn(REPO, report["source"])
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args[0].path, "/repos/" + REPO + path)
                self.assertEqual(wire.call_args.kwargs["method"], "POST")
                self.assertEqual(wire.call_args.kwargs["expected"], 201)
                self.assertEqual(json.loads(wire.call_args.kwargs["body"]), body)

    def test_no_retry_and_no_secret_echo(self):
        with patch.object(api, "exchange", side_effect=ToolError("timeout")) as wire, \
                redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(ToolError):
                flow.interactive(REPO, "comment 1 " + USER, "operator", USER, approve)
            self.assertNotIn(USER, out.getvalue())
            wire.assert_not_called()
            with self.assertRaisesRegex(ToolError, "No retry"):
                flow.interactive(REPO, "pr topic main Title", "operator", USER, approve)
            wire.assert_called_once()


@unittest.skipUnless(shutil.which("openssl"), "Requires OpenSSL 3")
class Signing(unittest.TestCase):
    def test_disposable_key_verifies_actual_jwt_and_no_key_overwrite(self):
        LOCAL.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="app-check-", dir=LOCAL) as name, \
                patch.object(api, "LOCAL", Path(name)):
            folder = api.prepare_folder()
            with self.assertRaises(ToolError):
                api.prepare_folder()
            with self.assertRaises(ToolError):
                api._app_jwt(CLIENT)
            def run(*args, data=None):
                return subprocess.run([api._openssl(), *args], cwd=folder, input=data, check=True,
                                      timeout=30, capture_output=True,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            run("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", "app.pem")
            (folder / "app.pem").chmod(0o600)
            run("pkey", "-in", "app.pem", "-pubout", "-out", "pub.pem")
            with patch.object(api.time, "time", return_value=5000):
                jwt = api._app_jwt(CLIENT)
            header, claims, signature = jwt.split(".")
            def unpack(value):
                return base64.urlsafe_b64decode(value+"===")
            self.assertEqual(json.loads(unpack(header))["alg"], "RS256")
            self.assertEqual(json.loads(unpack(claims)), {"iat": 4940, "exp": 5300, "iss": CLIENT})
            (folder / "sig").write_bytes(unpack(signature))
            run("dgst", "-sha256", "-verify", "pub.pem", "-signature", "sig",
                data=(header + "." + claims).encode())

    @patch.dict(os.environ, CONFIG)
    def test_end_to_end_device_and_installation_https(self):
        # Route both GitHub hostnames to a one-use local TLS fixture. No real account.
        LOCAL.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(prefix="app-tls-", dir=LOCAL)
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        with patch.object(api, "LOCAL", root):
            folder = api.prepare_folder()
        subprocess.run([api._openssl(), "req", "-x509", "-newkey", "rsa:2048", "-noenc", "-days", "1",
                        "-subj", "/CN=github.com", "-addext", "subjectAltName=DNS:github.com,DNS:api.github.com",
                        "-keyout", "app.pem", "-out", "server.crt"], cwd=folder, check=True, capture_output=True,
                       timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        (folder/"app.pem").chmod(0o600)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(folder/"server.crt", folder/"app.pem")
        calls = []
        responses = iter([(200, INFO), (200, {"access_token": USER}), (200, {"login": "operator"}),
                          (201, {"ref": "refs/heads/topic", "object": {"sha": SHA}}),
                          (201, {"number": 37, "head": {"ref": "topic"}, "base": {"ref": "main"}}),
                          (200, INSTALL), (201, {"token": APP, "permissions": {"contents": "read"}}),
                          (200, [{"sha": SHA, "commit": {"message": "sample"}}])])

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                calls.append((self.command, self.headers["Host"], self.path, self.headers.get("Authorization"), data))
                code, payload = next(responses)
                response = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)

            do_POST = do_GET

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.socket = context.wrap_socket(server.socket, server_side=True)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            def trust(ctx):
                ctx.load_verify_locations(cafile=str(folder/"server.crt"))
            commands = iter(["branch topic " + SHA, "pr topic main Test change", "exit"])
            try:
                with patch.object(api, "LOCAL", root), patch.object(api.time, "sleep"), \
                        patch.object(https, "_resolve", return_value=(socket.AF_INET, server.server_address)), \
                        patch.object(ssl.SSLContext, "load_default_certs", trust), \
                        patch("socket.getaddrinfo", side_effect=AssertionError("External DNS")), \
                        patch("sys.stdin.isatty", return_value=True), redirect_stdout(io.StringIO()) as out, \
                        patch.object(out, "isatty", return_value=True), \
                        patch("builtins.input", side_effect=lambda p: approve(p) if p.startswith("Type") else next(commands)):
                    self.assertEqual(cli.launch([REPO], enabled=True), 0)
                    self.assertEqual(cli.launch([REPO, "--read", "commits"], enabled=True), 0)
            finally:
                server.shutdown()
                worker.join(5)
        self.assertIn("/pull/37", out.getvalue())
        self.assertIn("sample", out.getvalue())
        self.assertNotIn(USER, out.getvalue())
        self.assertNotIn(APP, out.getvalue())
        self.assertEqual(len(calls), 8)
        self.assertEqual([r[1] for r in calls], ["github.com"] * 2 + ["api.github.com"] * 6)
        self.assertIsNone(calls[1][3])
        self.assertEqual(calls[3][3], "Bearer " + USER)
        self.assertEqual(json.loads(calls[3][4]), {"ref": "refs/heads/topic", "sha": SHA})
        self.assertEqual(json.loads(calls[4][4]), {"head": "topic", "base": "main", "title": "Test change"})
        self.assertEqual(calls[5][3], calls[6][3])
        self.assertEqual(calls[7][3], "Bearer " + APP)
        self.assertEqual(calls[7][0], "GET")
