"""Fetch one public document only after explicit, destination-specific confirmation."""
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import secrets

from src.domain.project import ToolError
from src.domain.web import MAX_CHARS, WebExcerpt, resource
from src.infrastructure.tools.https import retrieve


class _Text(HTMLParser):
    """Keep document text. Never evaluate scripts or load secondary resources."""
    hidden = {"head", "script", "style", "template", "noscript", "iframe", "svg"}

    def __init__(self):
        super().__init__()
        self.skip = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.skip.append(tag)

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _excerpt(media, data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ToolError("The response is not valid UTF-8.") from None
    if "\x00" in text:
        raise ToolError("Binary data is not supported.")
    if media == "text/html":
        parser = _Text()
        try:
            parser.feed(text)
            parser.close()
        except (ValueError, AssertionError):
            raise ToolError("Cannot extract HTML text.") from None
        text = " ".join(parser.parts)
    # Strip control codes, directional overrides and nonprinting characters.
    text = "\n".join("".join(c if c.isprintable() else " " for c in line).strip()
                     for line in text.splitlines() if line.strip()).strip()
    if not text:
        raise ToolError("No readable text was returned.")
    return text[:MAX_CHARS], len(text) > MAX_CHARS


def fetch(value, *, enabled=False, confirm=None):
    target = resource(value)
    print(f"Preview | GET {target.url}\n"
          "Public HTTPS, anonymous. The site sees your IP and path. "
          "No cookies, project data or redirects.", flush=True)
    if not enabled:
        raise ToolError("Offline. Start with --online to allow a confirmed fetch.")
    if confirm is None:
        raise ToolError("Approval requires a local interactive terminal. Nothing sent.")
    challenge = "fetch " + secrets.token_hex(3)
    if confirm(f"Type {challenge} to retrieve once, or press Enter to cancel: ") != challenge:
        raise ToolError("Fetch cancelled. Nothing sent.")
    media, data = retrieve(target.url)
    retrieved = datetime.now(timezone.utc).isoformat(timespec="seconds")
    text, clipped = _excerpt(media, data)
    return WebExcerpt(target.url, retrieved, sha256(data).hexdigest(), text, clipped)
