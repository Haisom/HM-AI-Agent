"""Opt-in PC gateway and desktop companion. No routes to chat or Windows control."""
import argparse
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from src.application.companion import Device
from src.domain.companion import PERMISSIONS, check, local_ip
from src.domain.project import ToolError
from src.infrastructure.ai import lan

PORT = 49312


class Gateway:
    def __init__(self, device, host="127.0.0.1", port=PORT):
        self.device = device
        self.host = local_ip(host)
        check(type(port) is int and 0 <= port < 65536, "Invalid port.")
        self.port = port
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.slots = threading.BoundedSemaphore(4)

    def _handle(self, sock):
        try:
            with sock:
                pem = self.device.trust()
                if not pem:
                    return
                ctx = lan.context(self.device.folder, pem, True)
                sock.settimeout(lan.WAIT)
                with ctx.wrap_socket(sock, server_side=True) as stream:
                    peer = lan.peer_id(stream)
                    req = lan.receive(stream)
                    reply = self.device.answer(peer, req)
                    lan.send(stream, reply)
        except (OSError, ValueError, RecursionError, sqlite3.Error):
            # Do not leak identities, validation details or request content to a peer.
            pass
        finally:
            self.slots.release()

    def run(self, seconds, announced=None):
        check(1 <= seconds <= 86400, "Choose a duration from 1 second to 24 hours.")
        trust = self.device.trust()
        check(trust, "Pair at least one device before starting a gateway.")
        lan.context(self.device.folder, trust, True)  # Confirm the key before advertising readiness.
        with ThreadPoolExecutor(max_workers=4) as workers, socket.socket(socket.AF_INET) as server:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            server.bind((self.host, self.port))
            server.listen(8)
            server.settimeout(.25)
            self.port = server.getsockname()[1]
            self.ready.set()
            if announced:
                announced(self.host, self.port)
            deadline = time.monotonic()+seconds
            while not self.stop.is_set() and time.monotonic() < deadline:
                try:
                    sock, remote = server.accept()
                except socket.timeout:
                    continue
                try:
                    local_ip(remote[0])
                except ToolError:
                    sock.close()
                    continue
                if self.slots.acquire(blocking=False):
                    workers.submit(self._handle, sock)
                else:
                    sock.close()


def parse(args):
    parser = argparse.ArgumentParser(prog="haisom --lan", allow_abbrev=False,
                                     description="Offline companion pairing and status")
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("init", "identity", "pair", "peers", "revoke", "serve", "status", "send", "publish",
                 "cancel", "sync", "inbox", "outbox"):
        p = sub.add_parser(name, allow_abbrev=False)
        p.add_argument("device")
        if name in ("pair", "status", "send", "publish", "revoke", "sync"):
            p.add_argument("peer")
        if name == "pair":
            p.add_argument("certificate", type=Path)
            p.add_argument("fingerprint")
            p.add_argument("--allow", nargs="+", choices=sorted(PERMISSIONS), default=[])
        if name == "serve":
            p.add_argument("--bind", default="127.0.0.1")
            p.add_argument("--seconds", type=int, default=600)
        if name in ("status", "sync"):
            p.add_argument("host")
        if name in ("status", "serve", "sync"):
            p.add_argument("--port", type=int, default=PORT)
        if name == "sync":
            p.add_argument("--watch", type=int, default=0, metavar="SECONDS")
        if name in ("send", "publish"):
            p.add_argument("text")
            p.add_argument("--ttl", type=int, default=120)
        if name == "cancel":
            p.add_argument("id")
    return parser.parse_args(args)


def launch(args):
    a = parse(args)
    try:
        return execute(a)
    except (sqlite3.Error, subprocess.SubprocessError):
        raise ToolError("Device setup or local pairing storage unavailable.") from None
    except (FileNotFoundError, FileExistsError):
        raise ToolError("Check the local profile and certificate paths.") from None
    except (OSError, ValueError) as exc:
        if isinstance(exc, ToolError):
            raise
        raise ToolError("Companion operation failed. Check the certificate, permissions and connection.") from None


def execute(a):
    action = a.action
    device = Device(a.device, create=action == "init")
    if action in ("init", "identity"):
        print("Public certificate", device.folder / "device.crt")
        print("SHA-256", device.identity)
        print("Share only device.crt. Keep device.key private.")
    elif action == "pair":
        device.pair(a.peer, a.certificate, a.fingerprint, a.allow)
        print("Paired", a.peer, "| allowed", ", ".join(a.allow) or "no incoming actions")
    elif action == "revoke":
        device.revoke(a.peer)
        print("Revoked", a.peer)
    elif action in ("peers", "outbox", "inbox"):
        rows = {"peers": device.paired, "inbox": device.inbox, "outbox": device.outbox}[action]()
        print(json.dumps(rows, indent=2))
    elif action == "serve":
        Gateway(device, a.bind, a.port).run(
            a.seconds, lambda host, port: print(f"hAIsom listening on {host}:{port} for {a.seconds}s. "
                                               "Ctrl+C to stop.", flush=True))
    elif action == "send":
        print("Queued", device.queue(a.peer, a.text, a.ttl))
    elif action == "publish":
        device.publish(a.peer, a.text, a.ttl)
        print("Status published for", a.peer, "|", a.ttl, "seconds")
    elif action == "cancel":
        device.cancel(a.id)
        print("Cancelled", a.id)
    else:
        check(1 <= a.port <= 65535, "Invalid port.")
        if action == "status":
            print(json.dumps(device.request(a.peer, a.host, a.port, "status")))
        elif action == "sync":
            check(0 <= a.watch <= 3600, "Choose a watch time of 0 to 3600 seconds.")
            deadline = time.monotonic() + a.watch
            while True:
                state = device.sync(a.peer, a.host, a.port,
                                    lambda text: print(f"[{a.peer}] {text}", flush=True))
                if not a.watch or state != "empty":
                    print(state, flush=True)
                if time.monotonic()+2 >= deadline:
                    break
                time.sleep(2)
    return 0
