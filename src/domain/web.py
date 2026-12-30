"""Small data contract for the optional, read-only public web tool."""
from dataclasses import dataclass
import re

from src.domain.project import ToolError

MAX_BYTES = 256 * 1024
MAX_CHARS = 3200
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
PUBLIC_URL = re.compile(rf"https://((?:{LABEL}\.)+[a-z]{{2,63}})(/[A-Za-z0-9._~+/-]*)?", re.ASCII)


@dataclass(frozen=True)
class Resource:
    host: str
    path: str

    @property
    def url(self):
        return "https://" + self.host + self.path


def resource(value):
    match = PUBLIC_URL.fullmatch(value) if isinstance(value, str) and len(value) <= 512 else None
    if not match:
        raise ToolError("Use a public https:// URL with a lowercase domain and a simple path. "
                        "Omit credentials, ports, queries, fragments and encoded characters.")
    host, path = match.groups()
    if (len(host) > 253 or (path or "").startswith("//")
            or any(label.startswith("xn--") for label in host.split("."))
            or host.endswith((".localhost", ".local", ".internal", ".home.arpa", ".onion",
                              ".test", ".invalid", ".example", ".lan", ".arpa"))
            or any(part in (".", "..") for part in (path or "/").split("/"))):
        raise ToolError("Choose an unambiguous public domain and path.")
    return Resource(host, path or "/")


@dataclass(frozen=True)
class WebExcerpt:
    url: str
    retrieved: str
    digest: str
    text: str
    clipped: bool

    @property
    def citation(self):
        return f"Source: {self.url} | retrieved {self.retrieved}"

    def report(self):
        lines = "\n".join("| " + line for line in self.text.splitlines())
        end = "\n[Excerpt clipped]" if self.clipped else ""
        return (f"Untrusted web excerpt\n{lines}{end}\n{self.citation}\n"
                f"SHA-256 of retrieved bytes: {self.digest}")
