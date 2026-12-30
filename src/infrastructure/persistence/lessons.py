"""Read a bounded lesson file or save the exact reviewed bytes as a local version."""
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from src.application.coach import MAX_BYTES, parse
from src.domain.project import ToolError
from src.infrastructure.ai.local import LOCAL
from src.infrastructure.tools.workspace import inspect, validate_name

BUNDLED = Path(__file__).resolve().parents[3] / "scripts" / "lessons.jsonl"


def _directory():
    inspect(LOCAL)
    folder = LOCAL / "lessons"
    inspect(folder)
    if not folder.is_dir():
        raise ToolError("Expected the local lessons directory.")
    return folder


def _read(path):
    inspect(path)
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    return data, sha256(data).hexdigest(), parse(data)


def _inbox(filename):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}\.jsonl", filename):
        raise ToolError("Provide a simple JSONL filename under .local/lessons/inbox.")
    validate_name(filename)
    folder = _directory() / "inbox"
    inspect(folder)
    return folder / filename


def review(filename):
    _, digest, lessons = _read(_inbox(filename))
    return digest, lessons


def learn(filename, reviewed):
    raw, digest, lessons = _read(_inbox(filename))
    if reviewed != digest:
        raise ToolError("Review digest mismatch. Review the current file before learning.")
    folder = _directory()
    destination = folder / digest
    with TemporaryDirectory(dir=folder, prefix="lesson-") as tmp:
        path = Path(tmp) / "snapshot"
        path.mkdir()
        (path / "lessons.jsonl").write_bytes(raw)
        # Publish a complete directory. Repeated imports must never replace a version.
        try:
            path.rename(destination)
        except OSError:
            if not destination.exists():
                raise
            load(digest)
    return digest, len(lessons)


def load(version="bundled"):
    if version == "bundled":
        return _read(BUNDLED)[2]
    if not re.fullmatch("[a-f0-9]{64}", version):
        raise ToolError("Use bundled or the full lesson version printed after learning.")
    folder = _directory() / version
    inspect(folder)
    _, digest, lessons = _read(folder / "lessons.jsonl")
    if digest != version:
        raise ToolError("Saved lesson version changed. Refusing to use it.")
    return lessons
