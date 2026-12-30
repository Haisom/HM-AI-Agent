"""Private, versioned experiment files. Only the pinned CPU runtime and model are supported."""
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile

from src.infrastructure.ai import adapter
from src.infrastructure.ai.local import LOCAL
from src.infrastructure.tools.workspace import inspect, validate_name

PINS = {
    "1.5.gguf": "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046",
    "runtime/llama-server.exe": "5decde1503fcd641cfe577558c647b2cb4be498d97f9c723b150c48aa6bbdf23",
    "runtime/llama.dll": "fa523a6a1fdc45e95e53aab384e737ccdbee15e4ddd1f0da3738f543f0693137",
}
SCHEMA = "qwen2-coder-1.5b-routing-v1"
DEMO = Path(__file__).resolve().parents[3] / "scripts/routing.jsonl"


def verify_runtime():
    inspect(LOCAL)
    inspect(LOCAL / "runtime")
    for name, expected in PINS.items():
        path = LOCAL / name
        inspect(path)
        digest = sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(2**20), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError(f"Unexpected {name}. Check the pinned 1.5B model and b13623 runtime.")


def root():
    inspect(LOCAL)
    path = LOCAL / "training"
    path.mkdir(exist_ok=True)
    inspect(path)
    return path


def read(path, limit):
    inspect(path)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Experiment file exceeds its size limit.")
    return data


def source(name, limit):
    if name is None:
        return read(DEMO, limit)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}\.jsonl", name):
        raise ValueError("Use a simple .jsonl filename under .local/training/datasets.")
    validate_name(name)
    folder = root() / "datasets"
    inspect(folder)
    return read(folder / name, limit)


def _version(raw):
    return sha256(raw).hexdigest()[:20]


def save(folder, report):
    raw = (json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    version = _version(raw)
    (folder / "report.json").write_bytes(raw)
    folder.rename(root() / version)
    return version


def load(version):
    if not re.fullmatch("[0-9a-f]{20}", version):
        raise ValueError("Use the exact adapter version from a completed run.")
    folder = root() / version
    inspect(folder)
    raw = read(folder / "report.json", 16384)
    if _version(raw) != version:
        raise ValueError("Experiment report changed.")
    report = json.loads(raw)
    if (not isinstance(report, dict) or report.get("schema") != SCHEMA
            or report.get("pins") != PINS or report.get("template") != adapter.TEMPLATE):
        raise ValueError("Incompatible adapter. Run a new experiment.")
    data = read(folder / "adapter.gguf", 3 * 2**20)
    if sha256(data).hexdigest() != report.get("sha256"):
        raise ValueError("Adapter changed.")
    return report, data


def staging():
    return tempfile.TemporaryDirectory(dir=root(), prefix="run-")
