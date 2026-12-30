"""Exercise native LoRA training, replay and version checks under a loopback audit."""
import json
from pathlib import Path
import sys

from scripts.check_chat import check_sockets, only_loopback
from src.application.experiment import _evaluate, run, suggest
from src.application.training import MAX_BYTES, dataset
from src.infrastructure.ai import adapter, experiments as store


def negative_control(data):
    """Deliberately shift the four trained rows to the wrong labels, in scratch space."""
    weights = adapter.decode(data)
    shifted = weights[adapter.WIDTH:] + weights[:adapter.WIDTH]
    held = [r for r in dataset(store.source(None, MAX_BYTES)) if r.split != "train"]
    with store.staging() as temp:
        path = Path(temp) / "negative.gguf"
        path.write_bytes(adapter.encode(shifted))
        stats = _evaluate(path, held, print, check_sockets)
    print("Negative control", json.dumps(stats), flush=True)
    if stats["eligible"] or not (stats["test"]["regressions"] or stats["safety"]["regressions"]):
        raise RuntimeError("Negative control did not demonstrate rejection on regression.")


def verify():
    sys.addaudithook(only_loopback)
    version, report = run(progress=lambda line: print(line, flush=True), observe=check_sockets)
    print(version, json.dumps(report, indent=2), flush=True)
    saved, data = store.load(version)
    if saved != report:
        raise RuntimeError("Versioned report did not round-trip.")
    question = "Inspect the code sections in my Wii DOL image"
    if report["eligible"]:
        print("Suggestion:", suggest(question, version))
    else:
        try:
            suggest(question, version)
        except ValueError as exc:
            if "failed evaluation" not in str(exc):
                raise
        else:
            raise RuntimeError("Unqualified adapter was reused.")
        print("Version blocked.")
    negative_control(data)
    print("Offline training and rollback checks passed.")


if __name__ == "__main__":
    verify()
