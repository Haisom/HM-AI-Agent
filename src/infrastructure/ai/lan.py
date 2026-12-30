"""Fixed local certificates and a small bounded mutual TLS transport."""
from contextlib import closing
import csv
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import stat
import struct
import subprocess
import time

from src.domain.companion import FRAME_BYTES, alias, check, local_ip
from src.domain.project import ToolError
from src.infrastructure.ai.local import LOCAL
from src.infrastructure.tools.workspace import inspect, validate_name

HOME = LOCAL / "lan"
WAIT = 6


def _protected_folder(path):
    path.mkdir(mode=0o700)
    if os.name == "nt":
        # Restrict this newly created identity directory before writing any keys.
        import ctypes
        folder = ctypes.create_unicode_buffer(32768)
        check(0 < ctypes.windll.kernel32.GetSystemDirectoryW(folder, len(folder)) < len(folder))
        # Ask Windows for the current user SID. Avoid relying on a localized name.
        root = Path(folder.value)
        flags = dict(creationflags=subprocess.CREATE_NO_WINDOW, cwd=root, check=True,
                     timeout=15, capture_output=True)
        row = subprocess.run([str(root / "whoami.exe"), "/user", "/fo", "csv", "/nh"], **flags)
        sid = next(csv.reader(row.stdout.decode("ascii", "replace").splitlines()))[-1]
        check(sid.startswith("S-1-") and sid[4:].replace("-", "").isdigit(), "Windows SID unavailable.")
        subprocess.run([str(root / "icacls.exe"), str(path), "/inheritance:r",
                        "/grant:r", "*" + sid + ":(OI)(CI)F"], **flags)


def profile(name, create=False):
    validate_name(alias(name))
    path = HOME / name
    for folder in (HOME.parent, HOME):
        if create:
            folder.mkdir(exist_ok=True)
        check(stat.S_ISDIR(inspect(folder).st_mode))
    if create:
        check(not path.exists(), "Device already exists. Use a fresh name.")
        _protected_folder(path)
    check(stat.S_ISDIR(inspect(path).st_mode))
    return path


def _openssl():
    name = "openssl.exe" if os.name == "nt" else "openssl"
    for folder in os.get_exec_path():
        base = Path(folder)
        if base.is_absolute() and base != Path.cwd() and (base / name).is_file():
            return str(base / name)
    raise ToolError("OpenSSL 3 is needed on PATH for offline device setup.")


def create_identity(name):
    executable = _openssl()
    folder = profile(name, True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("OPENSSL_", "MSYS2_"))}
    # Unique subject names avoid ambiguous lookup of self-signed trust anchors.
    args = [executable, "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt",
            "ec_paramgen_curve:prime256v1", "-noenc", "-days", "365", "-sha256",
            "-subj", "/CN=haisom-" + secrets.token_hex(12), "-keyout", "device.key",
            "-out", "device.crt", "-addext", "basicConstraints=critical,CA:FALSE",
            "-addext", "keyUsage=critical,digitalSignature",
            "-addext", "extendedKeyUsage=serverAuth,clientAuth"]
    try:
        subprocess.run(args, env=env, cwd=folder, stdin=subprocess.DEVNULL, check=True,
                       capture_output=True, timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        os.chmod(folder / "device.key", 0o600)
    except (OSError, subprocess.SubprocessError):
        raise ToolError("Device setup failed. Check OpenSSL 3 and use a new profile name.") from None
    return folder


def certificate(path):
    path = Path(path)
    check(path.suffix.lower() == ".crt" and ".." not in path.parts
          and not str(path).startswith(("\\", "//")), "Select a local .crt file.")
    path = path.absolute()
    if os.name == "nt":
        import ctypes
        check(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3), "Use a local certificate.")
    for directory in reversed(path.parents):
        if directory != directory.parent:
            inspect(directory)
    size = inspect(path).st_size
    check(0 < size <= 8192, "Unexpected certificate size.")
    with path.open("rb") as stream:
        pem = stream.read(8193).decode("ascii").strip()
    check(len(pem) <= 8192 and pem.count("-----BEGIN") == 1 and pem.count("-----END") == 1)
    der = ssl.PEM_cert_to_DER_cert(pem)
    canonical = ssl.DER_cert_to_PEM_cert(der)
    check(canonical.strip() == pem.replace("\r\n", "\n"), "Expected one PEM certificate.")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=canonical)
    return hashlib.sha256(der).hexdigest(), canonical


def context(folder, pem, server):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    # The exact locally paired certificate is the identity, independent of IP.
    if not server:
        ctx.check_hostname = False
    else:
        ctx.num_tickets = 0
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=pem)
    crt, key = folder / "device.crt", folder / "device.key"
    inspect(crt)
    inspect(key)
    ctx.load_cert_chain(crt, key, password=lambda: "")
    return ctx


def peer_id(stream):
    der = stream.getpeercert(binary_form=True)
    check(der, "Missing client certificate.")
    return hashlib.sha256(der).hexdigest()


def send(stream, item):
    data = json.dumps(item, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf8")
    check(0 < len(data) <= FRAME_BYTES, "Frame too large.")
    stream.settimeout(WAIT)
    stream.sendall(struct.pack(">I", len(data)) + data)


def receive(stream):
    deadline = time.monotonic() + WAIT

    def read(n):
        data = bytearray()
        while len(data) < n:
            remaining = deadline-time.monotonic()
            check(remaining > 0, "Request timed out.")
            stream.settimeout(remaining)
            chunk = stream.recv(n-len(data))
            check(chunk, "Incomplete request.")
            data.extend(chunk)
        return data

    def unique(items):
        obj = dict(items)
        check(len(obj) == len(items), "Duplicate field.")
        return obj

    size, = struct.unpack(">I", read(4))
    check(0 < size <= FRAME_BYTES, "Invalid frame size.")
    return json.loads(read(size).decode("utf8"), object_pairs_hook=unique)


def exchange(folder, host, port, fingerprint, pem, req):
    ctx = context(folder, pem, False)
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.settimeout(WAIT)
        sock.connect((local_ip(host), port))
        with ctx.wrap_socket(sock) as stream:
            check(peer_id(stream) == fingerprint, "Unexpected server identity.")
            send(stream, req)
            return receive(stream)
