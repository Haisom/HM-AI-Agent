"""Local-first question routing. No authority to read a project or execute answers."""
from dataclasses import dataclass, field
from http.client import HTTPException
import os
import re
import subprocess
import unicodedata

from src.application.tools import _calculate, printable
from src.domain.project import ToolError
from src.infrastructure.ai import peers
from src.infrastructure.ai.local import MODELS, inference

PEERS = ("offline", "codex", "compatible", "client")
ROUTE = {
    "type": "object", "additionalProperties": False, "required": ["decision", "answer"],
    "properties": {"decision": {"type": "string", "enum": ["answer", "uncertain"]},
                   "answer": {"type": "string"}},
}
INSTRUCTION = (
    "You are hAIsom, an offline assistant. Give a concise answer in at most two sentences. "
    "Use decision answer only when you can answer reliably. Use uncertain for missing "
    "knowledge, unclear questions or anything you cannot verify. Do not invent information. "
    "Never claim to have run tools or read files. Return the requested JSON.")
PRIVATE = re.compile(
    r"(?i)(?:[a-z]:[\\/]|\\\\|(?:^|\s)(?:/|~[/\\]|\.\.?[/\\])|https?://|www\.|"
    r"[\w.+-]+@[\w.-]+|-----BEGIN|(?:sk-|gh[pousr]_|github_pat_|AKIA)[\w-]{5,}|"
    r"(?:api[_ -]?key|password|passwd|passphrase|private[_ -]?key|bearer|cookie|"
    r"credential|secret|auth[_ -]?token|access[_ -]?token|senha|authorization)\b|"
    r"\b[\w.-]+\.(?:iso|elf|dol|bin|gguf|sqlite3?|log|pem|key|env|py|cpp|ini|txt|toml|json)\b|"
    r"(?:^|\s)(?:\w+[\\/])+\w+|(?:token|pwd|auth)\s*[:=]|"
    r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)|"
    r"[a-z0-9_+=/-]{36,}|<\||[{};]|[\x00-\x1f])")
LOCAL_HELP = ("Use /collaborate QUESTION for a local-first answer. "
              "Only public questions belong here when a peer is enabled. "
              "Ordinary chat stays local. /collaborate status shows the current peer.")


def options(parser, *, mcp=False):
    parser.add_argument("--peer", choices=PEERS if mcp else PEERS[:-1], default="offline",
                        help="One fallback for public collaboration questions only. Default offline.")
    parser.add_argument("--peer-limit", type=int, default=4, metavar="N",
                        help="Maximum peer attempts per UTC day across hAIsom clients (1-100, default 4)")


def _local(question, model):
    proposal = model.structured(INSTRUCTION, question, ROUTE, limit=128)
    if (not isinstance(proposal, dict) or proposal.get("decision") not in ("answer", "uncertain")
            or not isinstance(proposal.get("answer"), str) or not proposal["answer"].strip()):
        raise ToolError("Invalid local answer.")
    return printable(proposal["answer"].strip())[:peers.REPLY_LIMIT], proposal["decision"] == "uncertain"


@dataclass
class Coordinator:
    peer: str = "offline"
    limit: int = 4
    size: str = "3"
    sample: object = None
    _cache: dict = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self):
        if (self.peer not in PEERS or type(self.limit) is not int or not 1 <= self.limit <= 100
                or self.size not in MODELS):
            raise ToolError("Choose a supported peer, local model and a daily limit from 1 to 100.")

    def ask(self, question, *, review=False, model=None):
        if (not isinstance(question, str) or not 1 <= len(question.strip()) <= 480
                or len(question) > 480 or type(review) is not bool
                or any(unicodedata.category(c).startswith("C") for c in question)):
            raise ToolError("Use a single public question of up to 480 characters.")
        if os.environ.get("HAISOM_PEER_ACTIVE"):
            raise ToolError("Nested requests are disabled.")
        question = question.strip()
        key = (question, review)
        if key in self._cache:
            return {**self._cache[key], "cached": True, "attempts": 0, "usage": {}}
        match = re.fullmatch(r"/?(?:calculate|calc|calcule)\s+(.+)", question, re.I)
        if match or re.fullmatch(r"[0-9.()+*/% -]{1,120}", question):
            answer = _calculate(match[1] if match else question)
            source, uncertain = "calculator", False
        else:
            source = "local-" + self.size + "B"
            try:
                if model is not None:
                    answer, uncertain = _local(question, model)
                else:
                    with inference(self.size) as (local, _):
                        answer, uncertain = _local(question, local)
            except (OSError, HTTPException, ValueError, RuntimeError, subprocess.SubprocessError):
                return dict(source=source, answer="", state="local_unavailable", attempts=0,
                            note="Local inference unavailable or incomplete. No question forwarded.")
        result = dict(source=source, answer=answer, state="uncertain" if uncertain else "answered", attempts=0)
        if not (review or uncertain):
            return self._remember(key, result)
        if self.peer == "offline":
            return {**result, "note": "Offline mode. No peer was contacted."}
        if PRIVATE.search(unicodedata.normalize("NFKC", question)):
            return {**result, "state": "held", "note": "Possible private data. No question forwarded."}
        if self.peer == "client" and self.sample is None:
            return {**result, "state": "held", "note": "This client did not offer MCP sampling."}
        try:
            with peers.reserve(self.peer, self.limit) as remaining:
                result.update(attempts=1, remaining=remaining)
                advisor = {"codex": peers.codex, "compatible": peers.compatible, "client": self.sample}[self.peer]
                # No local draft, file, transcript, model-generated prompt or memory leaves hAIsom.
                advice, usage = advisor(question)
                if not isinstance(advice, str) or not advice.strip():
                    raise ToolError("Empty advisory answer.")
                advice = printable(advice.strip())[:peers.REPLY_LIMIT]
        except (OSError, HTTPException, ValueError, TypeError, KeyError, IndexError, AttributeError,
                RuntimeError, subprocess.SubprocessError) as exc:
            reason = str(exc) if isinstance(exc, ToolError) else "Peer call failed or timed out."
            return {**result, "state": "peer_unavailable", "note": reason}
        result.update(source=self.peer, local_source=source, state="advisory", usage=usage,
                      answer=advice, reason="review" if review else "uncertain")
        if source == "calculator":
            result.update(answer=answer, source=source, reviewer=self.peer, advice=advice,
                          agrees=advice.strip().rstrip(".") == answer)
        return self._remember(key, result)

    def _remember(self, key, result):
        if len(self._cache) >= 16:
            del self._cache[next(iter(self._cache))]
        self._cache[key] = result.copy()
        return result

    def clear(self):
        self._cache.clear()

    def status(self):
        return dict(peer=self.peer, model=self.size, **peers.allowance(self.limit))

    def handle(self, text, model=None):
        name, _, question = text.strip().partition(" ")
        if name.casefold() != "/collaborate":
            return None
        if question.lower() == "status":
            return describe_status(self.status())
        if question.lower() in ("", "help"):
            return f"{LOCAL_HELP}\nPeer {self.peer} | daily attempt limit {self.limit}"
        review = question.startswith("--review ")
        return describe(self.ask(question.removeprefix("--review "), review=review, model=model))


def describe_status(status):
    return (f"Peer {status['peer']} | model {status['model']}B | {status['utc_day']} UTC | "
            f"{status['used']} shared attempts | {status['remaining']} of {status['limit']} remaining")


def describe(result):
    lines = [f"hAIsom | {result['source']} | {result['state']} | peer attempts {result['attempts']}"]
    if result.get("cached"):
        lines.append("Reused this session's answer.")
    if result["answer"]:
        lines.append(result["answer"])
    if result.get("advice"):
        lines.append(f"Review from {result['reviewer']} (unverified) | {result['advice']}")
    if result.get("note"):
        lines.append(result["note"])
    if result.get("attempts"):
        lines.append(f"Remaining peer attempts today (UTC) | {result['remaining']}")
    return "\n".join(lines)
