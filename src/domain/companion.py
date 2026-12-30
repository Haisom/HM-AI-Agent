"""Phase 8 wire contract. No model instructions or system operations."""
import ipaddress
import re
import secrets
import time
import unicodedata

from src.domain.project import ToolError

VERSION = 1
FRAME_BYTES = 4096
MAX_TTL = 300
ACTIONS = {"status", "poll", "display", "ack", "reply"}
PERMISSIONS = {"status", "display"}


def check(ok, message="Invalid companion request."):
    if not ok:
        raise ToolError(message)


def alias(name):
    check(isinstance(name, str) and re.fullmatch("[a-z][a-z0-9-]{0,30}", name),
          "Use a short lowercase device name with letters, numbers and hyphens.")
    return name


def local_ip(host):
    check(isinstance(host, str), "Expected a numeric address.")
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        raise ToolError("Choose a numeric loopback or private LAN IPv4 address.") from None
    allowed = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    check(any(ip in ipaddress.IPv4Network(block) for block in allowed),
          "Use loopback or a private LAN address. Wildcards and public addresses are disabled.")
    return str(ip)


def identifier(value, size=32):
    check(isinstance(value, str) and len(value) == size and re.fullmatch("[0-9a-f]+", value),
          "Invalid request ID or certificate fingerprint.")
    return value


def message(text):
    check(isinstance(text, str) and 1 <= len(text) <= 160 and text.strip()
          and all(c.isprintable() and not unicodedata.category(c).startswith("C") for c in text),
          "Choose a single line of 1 to 160 printable characters.")
    return text


def envelope(origin, target, action, payload, ttl=30):
    now = int(time.time())
    return dict(v=VERSION, origin=origin, target=target, action=action, payload=payload,
                id=secrets.token_hex(16), issued=now, expires=now+ttl)


def validate(req, origin, target, allowed):
    check(type(req) is dict and set(req) == {"v", "origin", "target", "action", "payload",
                                           "id", "issued", "expires"})
    check(type(req["v"]) is int and req["v"] == VERSION)
    check(identifier(req["origin"], 64) == origin and identifier(req["target"], 64) == target,
          "Unexpected device identity.")
    check(isinstance(req["action"], str) and req["action"] in ACTIONS and req["action"] in allowed,
          "Action not permitted.")
    identifier(req["id"])
    start, end, now = req["issued"], req["expires"], int(time.time())
    check(type(start) is int and type(end) is int and start <= now + 5 and now < end
          and 1 <= end-start <= MAX_TTL, "Expired or invalid request. Check both device clocks.")
    data = req["payload"]
    check(type(data) is dict)
    if req["action"] in ("status", "poll"):
        check(not data)
    elif req["action"] == "ack":
        check(set(data) == {"display_id"})
        identifier(data["display_id"])
    elif req["action"] == "display":
        check(set(data) == {"text"})
        message(data["text"])
    return data
