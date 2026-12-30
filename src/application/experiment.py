"""Train on a frozen model and evaluate separate, short-lived llama.cpp processes."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from src.application.training import MAX_BYTES, ROUTES, clean, compare, dataset, fit
from src.infrastructure.ai import adapter, experiments as store, local


def _measure(session, rows, operation, observe):
    model, proc = session
    if observe:
        observe(proc.pid, model.port)
    adapter.check_tokens(model)
    start = perf_counter()
    values = [operation(model, row.text) for row in rows]
    seconds = perf_counter() - start
    return values, {"seconds": round(seconds, 3), "mean_ms": round(1000 * seconds / len(rows), 1),
                    "peak_server_mib": local.memory(proc)[0]}


def run(name=None, progress=print, observe=None):
    cases = dataset(store.source(name, MAX_BYTES))
    train = [r for r in cases if r.split == "train"]
    held = [r for r in cases if r.split != "train"]
    progress("Verifying the local 1.5B model and llama.cpp runtime.")
    store.verify_runtime()
    report = {"schema": store.SCHEMA, "pins": store.PINS, "template": adapter.TEMPLATE,
              "utc": datetime.now(timezone.utc).isoformat(), "train_count": len(train),
              "dataset_sha256": sha256(repr(cases).encode()).hexdigest()}

    progress(f"Extracting features for {len(train)} training requests.")
    with local.inference("1.5", embeddings=True) as session:
        features, report["features"] = _measure(session, train, adapter.extract, observe)
    start = perf_counter()
    data = adapter.encode(fit(features, [r.label for r in train]))
    report.update(fit_seconds=round(perf_counter() - start, 3),
                  sha256=sha256(data).hexdigest(), adapter_bytes=len(data))
    with store.staging() as temp:
        folder = Path(temp) / "result"
        folder.mkdir()
        path = folder / "adapter.gguf"
        path.write_bytes(data)
        report.update(_evaluate(path, held, progress, observe))
        return store.save(folder, report), report


def _evaluate(path, held, progress, observe):
    stats = {}
    progress(f"Scoring {len(held)} held-out requests on the unchanged baseline.")
    with local.inference("1.5") as session:
        baseline, stats["baseline"] = _measure(session, held, adapter.predict, observe)
    progress("Evaluating the native adapter.")
    with local.inference("1.5", adapter=path) as session:
        model, _ = session
        try:
            adapter.switch(model, True)
            candidate, stats["candidate"] = _measure(session, held, adapter.predict, observe)
        finally:
            adapter.switch(model, False)
        progress("Replaying every held-out request with the adapter disabled.")
        restored, stats["restored"] = _measure(session, held, adapter.predict, observe)
    return {**stats, **compare(held, baseline, candidate, restored)}


def suggest(text, version=None):
    text = clean(text)
    if version is None:
        store.verify_runtime()
        with local.inference("1.5") as (model, _):
            adapter.check_tokens(model)
            return ROUTES[adapter.predict(model, text)]
    report, data = store.load(version)
    if report.get("eligible") is not True or report.get("rollback_verified") is not True:
        raise ValueError("Version failed evaluation. Use baseline or train a new version.")
    adapter.decode(data)
    store.verify_runtime()
    with store.staging() as temp:
        path = Path(temp) / "adapter.gguf"
        path.write_bytes(data)
        with local.inference("1.5", adapter=path) as (model, _):
            adapter.check_tokens(model)
            try:
                adapter.switch(model, True)
                return ROUTES[adapter.predict(model, text)]
            finally:
                adapter.switch(model, False)
