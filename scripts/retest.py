"""Repeat both CPU suites with a quiet-start check and Windows load counters."""
import ctypes as c
import json
import os
import sys
import time
from datetime import datetime

from scripts.benchmark import run_cases
from scripts.coding import run_tasks
from src.infrastructure.ai.local import LOCAL, MODELS, inference


class Value(c.Structure):
    _fields_ = [("status", c.c_ulong), ("number", c.c_double)]


def check(code):
    if code:
        raise OSError(f"Windows performance counter error {code:#x}")


class Monitor:
    def __init__(self):
        self.pdh = c.windll.pdh
        self.query = c.c_void_p()
        check(self.pdh.PdhOpenQueryW(None, 0, c.byref(self.query)))
        self.fields = {}
        for name, path in {
            "cpu_pct": r"\Processor(_Total)\% Processor Time",
            "idle_disk_pct": r"\PhysicalDisk(_Total)\% Idle Time",
            "disk_bytes_s": r"\PhysicalDisk(_Total)\Disk Bytes/sec",
            "available_mib": r"\Memory\Available MBytes",
        }.items():
            handle = c.c_void_p()
            check(self.pdh.PdhAddEnglishCounterW(self.query, path, 0, c.byref(handle)))
            self.fields[name] = handle
        self.start()

    def start(self, proc=None):
        check(self.pdh.PdhCollectQueryData(self.query))
        self.t0 = time.perf_counter()
        self.cpu0 = cpu_seconds(proc)

    def read(self, proc=None):
        check(self.pdh.PdhCollectQueryData(self.query))
        elapsed = time.perf_counter() - self.t0
        sample = {"seconds": round(elapsed, 3)}
        for name, handle in self.fields.items():
            value = Value()
            check(self.pdh.PdhGetFormattedCounterValue(handle, 0x200, None, c.byref(value)))
            if value.status not in (0, 1):
                raise RuntimeError(f"Invalid counter {name}")
            sample[name] = round(value.number, 2)
        if proc:
            server = (cpu_seconds(proc) - self.cpu0) * 100 / elapsed / os.cpu_count()
            sample["other_cpu_pct"] = round(max(0, sample["cpu_pct"] - server), 2)
        return sample


def cpu_seconds(proc):
    if proc is None:
        return 0
    times = [c.c_ulonglong() for _ in range(4)]
    if not c.windll.kernel32.GetProcessTimes(c.c_void_p(int(proc._handle)),
                                             *(c.byref(t) for t in times)):
        raise c.WinError()
    return (times[2].value + times[3].value) / 1e7


def run(size, monitor, folder):
    if size not in MODELS:
        raise ValueError("Unknown model")
    with (folder / f"{size}.load.jsonl").open("x") as log:
        def record(stage, proc=None):
            data = monitor.read(proc)
            print(size, stage, data, flush=True)
            print(json.dumps(dict(stage=stage, **data)), file=log, flush=True)
            return data

        for _ in range(60):
            monitor.start()
            time.sleep(10)
            sample = record("baseline")
            if sample["cpu_pct"] < 20 and sample["idle_disk_pct"] >= 70:
                break
        else:
            raise RuntimeError("No quiet baseline in ten minutes. Retry when the PC is idle.")
        monitor.start()
        with inference(size) as (model, proc):
            record("startup")
            monitor.start(proc)
            with (folder / f"{size}.jsonl").open("x") as out:
                run_cases(model, proc, out, repeats=3)
            record("short", proc)
            monitor.start(proc)
            with (folder / f"{size}.code.jsonl").open("x") as out:
                run_tasks(model, size, out)
            record("coding", proc)


if __name__ == "__main__":
    folder = LOCAL / datetime.now().strftime("retest-%Y%m%d-%H%M%S")
    folder.mkdir()
    print(folder, flush=True)
    monitor = Monitor()
    try:
        for size in sys.argv[1:] or MODELS:
            run(size, monitor, folder)
    finally:
        monitor.pdh.PdhCloseQuery(monitor.query)
