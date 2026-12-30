"""Bounded HTTPS transport for public reads and the separate GitHub App client."""
from contextlib import closing
from http.client import HTTPException, HTTPResponse, HTTPSConnection
import ipaddress
from queue import Empty, Queue
import socket
import ssl
import threading
import time

from src.domain.project import ToolError
from src.domain.web import MAX_BYTES, resource

TIMEOUT = 15
MEDIA = ("text/plain", "text/markdown", "text/html", "application/json")
# Reject transition and special-use space even on older Python versions.
SPECIAL = tuple(ipaddress.ip_network(cidr) for cidr in (
    "192.0.0.0/24", "192.88.99.0/24", "2001::/23", "2001:db8::/32",
    "2002::/16", "3fff::/20",
))


def _public(address):
    ip = ipaddress.ip_address(address)
    if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback
            or ip.is_link_local or any(ip in net for net in SPECIAL)):
        return False
    if ip.version == 6:
        return ip.scope_id is None and ip in ipaddress.IPv6Network("2000::/3")
    return True


def _resolve(host, timeout):
    # The OS resolver can outlive a timeout. Its thread never opens an HTTP connection.
    results = Queue(maxsize=1)

    def lookup():
        try:
            rows = socket.getaddrinfo(host + ".", 443, type=socket.SOCK_STREAM,
                                      proto=socket.IPPROTO_TCP)
        except OSError:
            rows = []
        results.put(rows)

    threading.Thread(target=lookup, daemon=True).start()
    try:
        rows = results.get(timeout=timeout)
    except Empty:
        raise ToolError("DNS lookup timed out.") from None
    if not rows:
        raise ToolError("Public host lookup failed.")
    for family, _, _, _, addr in rows:
        if (family not in (socket.AF_INET, socket.AF_INET6) or addr[1] != 443
                or (family == socket.AF_INET6 and addr[3]) or not _public(addr[0])):
            raise ToolError("Destination refused. Every address must be public.")
    # Pin the checked numeric address. Prefer IPv4 on dual-stack Windows machines.
    chosen = next((r for r in rows if r[0] == socket.AF_INET), rows[0])
    return chosen[0], chosen[4]


def _body(response, expected=200, limit=MAX_BYTES):
    if response.status != expected:
        raise ToolError(f"HTTP {response.status}. Expected {expected}. Redirects are disabled.")
    headers = response.headers
    for field in ("Content-Type", "Content-Length", "Content-Encoding", "Transfer-Encoding"):
        if len(headers.get_all(field, [])) > 1:
            raise ToolError("Ambiguous response headers.")
    media = headers.get("Content-Type", "").partition(";")[0].strip().lower()
    charset = headers.get_content_charset("utf-8")
    if (media not in MEDIA
            or charset not in ("utf-8", "utf8", "us-ascii", "ascii")
            or headers.get("Content-Encoding", "identity").lower() != "identity"):
        raise ToolError("Expected uncompressed UTF-8 text, Markdown, HTML or JSON.")
    size = headers.get("Content-Length")
    transfer = headers.get("Transfer-Encoding")
    if transfer is not None and (transfer.lower() != "chunked" or size is not None):
        raise ToolError("Ambiguous response framing.")
    if size is not None and (len(size) > 10 or not size.isascii() or not size.isdigit() or int(size) > limit):
        raise ToolError(f"Invalid length or response over {limit // 1024} KiB.")
    data = response.read(limit + 1)
    if len(data) > limit or (size is not None and len(data) != int(size)):
        raise ToolError(f"Incomplete response or response over {limit // 1024} KiB.")
    return media, data


def _interrupt(stream):
    try:
        stream.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _exchange(target, method, headers, body, expected, limit):
    deadline = time.monotonic() + TIMEOUT

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise ToolError("HTTPS request timed out.")
        return seconds

    family, address = _resolve(target.host, remaining())
    # Explicit client context keeps SSLKEYLOGFILE out of this request.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_default_certs()
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.settimeout(remaining())
        sock.connect(address)
        sock.settimeout(remaining())
        with ctx.wrap_socket(sock, server_hostname=target.host) as stream:
            # Bound the whole HTTP exchange, including a peer sending one byte at a time.
            timer = threading.Timer(remaining(), _interrupt, (stream,))
            timer.daemon = True
            timer.start()
            try:
                with closing(HTTPSConnection(target.host, context=ctx)) as conn:
                    conn.sock = stream
                    conn.auto_open = False
                    conn.request(method, target.path, body=body, headers={
                        "User-Agent": "hAIsom/1", "Connection": "close", **headers,
                    })
                    # Keep the socket available to the deadline even with Connection: close.
                    with HTTPResponse(stream, method=method) as response:
                        response.begin()
                        result = _body(response, expected, limit)
                        remaining()
                        return result
            finally:
                timer.cancel()


def exchange(target, *, method="GET", headers=None, body=None, expected=200, limit=MAX_BYTES):
    if (method != "GET" or body is not None or headers) and target.host not in ("github.com", "api.github.com"):
        raise ToolError("Custom requests are reserved for GitHub.")
    try:
        return _exchange(target, method, headers or {"Accept": ", ".join(MEDIA)}, body, expected, limit)
    except ToolError:
        raise
    except ssl.SSLCertVerificationError:
        raise ToolError("TLS certificate verification failed.") from None
    except (HTTPException, OSError, ValueError, OverflowError):
        raise ToolError("Could not read a complete, verified HTTPS response.") from None


def retrieve(url):
    return exchange(resource(url))
