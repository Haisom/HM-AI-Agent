"""Phase 8 loopback fixtures use temporary certificates and synthetic display text."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import io
from pathlib import Path
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from src.application.companion import Device
from src.domain.companion import (FRAME_BYTES, alias, envelope, local_ip, message, validate)
from src.domain.project import ToolError
from src.infrastructure.ai import lan
from src.infrastructure.tools.workspace import DEFAULT_ROOT
from src.interfaces.cli.companion import Gateway


class WireTests(unittest.TestCase):
    def test_explicit_private_ipv4_only(self):
        for host in ("0.0.0.0", "::", "localhost", "example.org", "8.8.8.8", "169.254.0.1",
                     "100.64.0.1", "224.0.0.1", "192.0.2.1", "172.32.0.1", "10.1.001.1"):
            with self.subTest(host=host), self.assertRaises(ToolError):
                local_ip(host)
        for host in ("127.0.0.1", "10.0.1.2", "172.31.1.1", "192.168.0.5"):
            self.assertEqual(local_ip(host), host)

    def test_no_paths_or_terminal_controls(self):
        for name in ("..", "C:/x", "profile/x", ".hidden", "A:thing", "a"*32, "x\n", None):
            with self.assertRaises(ToolError):
                alias(name)
        for text in ("", " ", "x\n/exit", "\x1b[31m", "\u202estatus", "a"*161, None):
            with self.assertRaises(ToolError):
                message(text)
        self.assertEqual(message("Olá, pronto!"), "Olá, pronto!")

    def test_strict_request_fields(self):
        base = envelope("a"*64, "b"*64, "status", {})
        for changes in ({"v": True}, {"action": "shell"}, {"id": "bad"}, {"payload": {"cmd": 1}},
                        {"target": "a"*64}, {"origin": "c"*64}, {"expires": 0}, {"issued": False},
                        {"issued": base["issued"]+15}, {"expires": base["issued"]+301},
                        {"action": ["status"]}, {"surprise": "extra"}):
            with self.subTest(changes=changes), self.assertRaises(ToolError):
                validate({**base, **changes}, "a"*64, "b"*64, {"status"})

    def test_bounded_frames(self):
        for raw in (b'{"id":1,"id":2}', b"\xff", b"{bad", b"", b"a"*(FRAME_BYTES+1)):
            stream = Mock()
            stream.recv = io.BytesIO(struct.pack(">I", len(raw))+raw).read
            with self.assertRaises(ValueError):
                lan.receive(stream)
        stream.recv = io.BytesIO(b"\0\0\0\5xx").read
        with self.assertRaises(ToolError):
            lan.receive(stream)
        with self.assertRaises(ToolError):
            lan.send(stream, {"x": "a"*FRAME_BYTES})

    def test_other_modes_do_not_listen(self):
        audit = """
import sys
def guard(name,args):
    if name.startswith('socket.'):
        raise AssertionError(name)
sys.addaudithook(guard)
from main import main
sys.exit(main())
"""
        run = subprocess.run([sys.executable, "-S", "-B", "-c", audit, "--tool", "calc 6*7", "--no-memory"],
                             cwd=DEFAULT_ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "42")

    def test_lan_never_accessed_from_an_mcp_request(self):
        from haisom_connector import dispatch
        with patch.object(lan, "exchange") as net:
            reply = dispatch("tools/call", {"name": "haisom_lan", "arguments": {"action": "serve"}})
            self.assertIn("error", reply)
            net.assert_not_called()


@unittest.skipUnless(shutil.which("openssl") and ssl.HAS_TLSv1_3, "Needs OpenSSL 3 and TLS 1.3")
class PairedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lan.LOCAL.mkdir(exist_ok=True)
        cls.tmp = tempfile.TemporaryDirectory(dir=lan.LOCAL, prefix="haisom_lan_")
        cls.addClassCleanup(cls.tmp.cleanup)
        root = Path(cls.tmp.name)
        cls.location = patch.object(lan, "HOME", root / "lan")
        cls.location.start()
        cls.addClassCleanup(cls.location.stop)
        cls.pc, cls.phone, cls.other = [Device(n, create=True) for n in ("pc", "phone", "other")]

    def setUp(self):
        for node in (self.pc, self.phone, self.other):
            with node.transaction() as db:
                for table in ("peers", "seen", "inbox", "outbox", "updates"):
                    db.execute("DELETE FROM " + table)
        self.pair(self.pc, self.phone, ["status"])
        self.pair(self.phone, self.pc, ["display"])

    @staticmethod
    def pair(node, peer, grants):
        node.pair(peer.name, peer.folder/"device.crt", peer.identity, grants)

    @contextmanager
    def running(self):
        gateway = Gateway(self.pc, port=0)
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(gateway.run, 45)
            try:
                self.assertTrue(gateway.ready.wait(10))
                yield gateway.host, gateway.port
            finally:
                gateway.stop.set()
                future.result(timeout=20)

    def test_pairing_requires_independent_identity_check(self):
        with self.assertRaises(ToolError):
            self.pc.pair("other", self.other.folder/"device.crt", "1"*64, [])
        with self.assertRaises(ToolError):
            self.pc.pair("same", self.pc.folder/"device.crt", self.pc.identity, [])
        with self.assertRaises(ToolError):
            self.pair(self.pc, self.phone, ["display"])
        with self.assertRaises(ToolError):
            self.pair(self.pc, self.other, ["exec"])
        self.assertEqual(len(self.pc.paired()), 1)
        with self.assertRaises(ToolError):
            Device("pc", create=True)

    def test_two_way_tls_scopes_and_clears_message_after_ack(self):
        self.pc.publish("phone", "Checks passed", 90)
        mid = self.pc.queue("phone", "Pronto! /win awake 1", 90)
        seen = []
        with self.running() as addr:
            status = self.phone.request("pc", *addr, "status")
            self.assertEqual(status["update"], "Checks passed")
            self.assertEqual(self.phone.sync("pc", *addr, seen.append), "displayed")
            self.assertEqual(self.phone.sync("pc", *addr, seen.append), "empty")
        self.assertEqual(seen, ["Pronto! /win awake 1"])
        self.assertEqual(self.phone.inbox()[0]["id"], mid)
        self.assertEqual(self.pc.outbox()[0]["state"], "acknowledged")
        with self.pc.transaction() as db:
            self.assertIsNone(db.execute("SELECT request FROM outbox").fetchone()[0])

    def test_published_status_cannot_leak_between_peers(self):
        self.pair(self.pc, self.other, ["status"])
        self.pc.publish("phone", "Only for phone", 50)
        self.pc.queue("phone", "For phone", 50)
        for verb in ("status", "poll"):
            req = envelope(self.other.identity, self.pc.identity, verb, {})
            result = self.pc.answer(self.other.identity, req)["payload"]["result"]
            self.assertNotIn("update", result)
            self.assertIsNone(result.get("display"))

    def test_wrong_peer_cannot_ack_or_spoof(self):
        self.pair(self.pc, self.other, [])
        mid = self.pc.queue("phone", "For phone", 60)
        self.pc.answer(self.phone.identity, envelope(self.phone.identity, self.pc.identity, "poll", {}))
        for sender in (self.other, self.phone):
            ack = envelope(sender.identity, self.pc.identity, "ack", {"display_id": mid})
            with self.assertRaises(ToolError):
                self.pc.answer(self.other.identity, ack)
        self.assertEqual(self.pc.outbox()[0]["state"], "sent")

    def test_client_and_server_independent_grants(self):
        self.pair(self.pc, self.other, [])
        self.pair(self.other, self.pc, ["status"])
        with patch.object(lan, "exchange") as net:
            with self.assertRaises(ToolError):
                self.other.sync("pc", "127.0.0.1", 1, print)
            net.assert_not_called()
        with self.assertRaises(ToolError):
            self.pc.answer(self.other.identity, envelope(self.other.identity, self.pc.identity, "status", {}))
        with self.assertRaises(ToolError):
            self.other.receive_display("pc", envelope(self.pc.identity, self.other.identity, "display",
                                                       {"text": "unapproved"}))
        self.assertEqual(self.other.inbox(), [])

    def test_replay_refused_after_reopen_and_concurrent_delivery(self):
        req = envelope(self.phone.identity, self.pc.identity, "status", {})
        def attempt(_):
            try:
                self.pc.answer(self.phone.identity, req)
                return True
            except ToolError:
                return False
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(6))), 1)
        with self.assertRaisesRegex(ToolError, "Duplicate"):
            Device("pc").answer(self.phone.identity, req)

    def test_lost_ack_reconnect_no_duplicate_display(self):
        self.pc.queue("phone", "Only once", 120)
        first = self.pc.answer(self.phone.identity,
                               envelope(self.phone.identity, self.pc.identity, "poll", {}))
        item = first["payload"]["result"]["display"]
        self.assertTrue(self.phone.receive_display("pc", item))
        with self.assertRaises(ToolError):
            self.phone.receive_display("pc", dict(item, payload={"text": "tampered"}))
        with self.running() as addr:
            self.assertEqual(Device("phone").sync("pc", *addr, self.fail), "already received")
        self.assertEqual(len(self.phone.inbox()), 1)
        self.assertEqual(self.pc.outbox()[0]["state"], "acknowledged")

    def test_retry_after_lost_receipt_sends_two_acks_for_one_display(self):
        self.pc.queue("phone", "Delivery", 120)
        seen, attempts = [], []
        send = lan.exchange

        def lose_first(*args):
            if args[-1]["action"] == "ack":
                attempts.append(args[-1]["payload"]["display_id"])
                if len(attempts) == 1:
                    raise ConnectionResetError("Simulated lost receipt")
            return send(*args)

        with self.running() as addr, patch.object(lan, "exchange", side_effect=lose_first):
            with self.assertRaises(ConnectionResetError):
                self.phone.sync("pc", *addr, seen.append)
            self.assertEqual(self.pc.outbox()[0]["state"], "sent")
            self.assertEqual(Device("phone").sync("pc", *addr, seen.append), "already received")
        self.assertEqual(seen, ["Delivery"])
        self.assertEqual(attempts, [self.phone.inbox()[0]["id"]] * 2)
        self.assertEqual(self.pc.outbox()[0]["state"], "acknowledged")

    def test_real_tls_rejects_unknown_and_wrong_certificate(self):
        self.pair(self.other, self.pc, [])
        with self.running() as addr:
            with self.assertRaises((OSError, ToolError)):
                self.other.request("pc", *addr, "status")
            self.pair(self.phone, self.other, [])
            with self.assertRaises((OSError, ToolError)):
                self.phone.request("other", *addr, "status")
            self.assertTrue(self.phone.request("pc", *addr, "status")["ready"])

    def test_live_revocation_rejects_new_and_already_authenticated_connections(self):
        self.pc.queue("phone", "withdraw", 90)
        self.pair(self.pc, self.other, ["status"])
        self.pair(self.other, self.pc, [])
        with self.running() as addr:
            self.assertTrue(self.phone.request("pc", *addr, "status")["ready"])
            pem = lan.certificate(self.pc.folder/"device.crt")[1]
            ctx = lan.context(self.phone.folder, pem, False)
            with socket.create_connection(addr, timeout=6) as sock, ctx.wrap_socket(sock) as tls:
                self.assertEqual(tls.version(), "TLSv1.3")
                self.pc.revoke("phone")
                with self.assertRaises((ToolError, OSError)):
                    lan.send(tls, envelope(self.phone.identity, self.pc.identity, "poll", {}))
                    lan.receive(tls)
            with self.assertRaises((ToolError, OSError)):
                self.phone.request("pc", *addr, "status")
            self.assertTrue(self.other.request("pc", *addr, "status")["ready"])
        self.assertEqual(self.pc.outbox()[0]["state"], "revoked")
        with self.assertRaises(ToolError):
            self.pair(self.pc, self.phone, ["status"])

    def test_expired_cancelled_and_already_sent(self):
        mid = self.pc.queue("phone", "first", 20)
        self.pc.cancel(mid)
        self.pc.queue("phone", "second", 20)
        with patch("time.time", return_value=time.time()+21):
            states = [item["state"] for item in self.pc.outbox()]
            self.assertEqual(states, ["expired", "cancelled"])
        self.assertFalse(self.phone.inbox())
        mid = self.pc.queue("phone", "third", 60)
        self.pc.answer(self.phone.identity, envelope(self.phone.identity, self.pc.identity, "poll", {}))
        with self.assertRaises(ToolError):
            self.pc.cancel(mid)

    def test_wrong_reply_id_and_payload_rejected(self):
        for bad in ({"for": "other", "result": {}}, {"for": "keep", "result": {"extra": "x"}}):
            def spoof(*args):
                if bad["for"] == "keep":
                    bad["for"] = args[-1]["id"]
                return envelope(self.pc.identity, self.phone.identity, "reply", bad)
            with patch.object(lan, "exchange", side_effect=spoof), self.assertRaises(ToolError):
                self.phone.request("pc", "127.0.0.1", 1, "status")

    def test_one_way_status_grant_never_allows_actions(self):
        for action in ("shell", "windows", "collaborate", "display", "read", "memory", "login"):
            with self.assertRaises(ToolError):
                self.pc.answer(self.phone.identity, envelope(self.phone.identity, self.pc.identity, action, {}))
        self.assertEqual(self.pc.inbox(), [])
