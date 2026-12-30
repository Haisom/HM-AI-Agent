"""Compact local evidence for PS2-to-Wii-Recomp. Never import the research checkout."""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from src.domain.project import ToolError

PROJECT = "PS2-to-Wii-Recomp"
PREFIX = "native-verification-"
HELP = """Offline PS2-to-Wii-Recomp evidence
  /recomp brief [BUILD]              Link receipt, trial states and handoff locations
  /recomp drift [BUILD]              Check listed software against link-inputs.json
  /recomp diff BEFORE AFTER          DOL size, MEM1, block and bank deltas
  /recomp hot BUILD TRIAL [N]        Rank 1-10 blocks by measured I/O + preparation
  /recomp pair BUILD LEFT RIGHT      Compare two trial summaries and staged manifests
  /recomp find TERM[, TERM...]       Locate source, tests and handoff lines in one pass
  /recomp focus TERM                 Latest build brief plus source and test locations
Use latest or a build number. Trials are single letters. No builds or inference."""
SIZE_FIELDS = ("dol_bytes", "static_mem1_remaining", "blocks", "banks", "vu1_programs", "resident_count")
COST_FIELDS = ("loads", "bytes", "io_us", "prepare_us")
DIGESTS = {"dol_sha256": "BOOT.DOL", "index_sha256": "OVERLAYS.IDX", "vu1_banks_sha256": "VUBANKS.BIN"}
CODE_DIRS = ("tools", "wii-runner", "wii-input", "tests",
             "third_party/ps2-native-recomp/recomp", "third_party/ps2-native-recomp/runtime")
CODE = {".py", ".c", ".cpp", ".h", ".hpp", ".cc", ".inl"}
HANDOFF = ("source/AI_CONTEXT.md", "PROJECT.md")
DECLARATION = re.compile(r"^\s*(?:class |def |struct |enum |(?:[\w:<>*&]+\s+){1,5}\w+\()")


def require(ok, reason):
    if not ok:
        raise ToolError(reason)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _number(obj, name, minimum=0, maximum=2**64-1):
    n = obj.get(name)
    require(type(n) is int and minimum <= n <= maximum, f"Missing or invalid {name}.")
    return n


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _trial(s):
    require(re.fullmatch("[a-z]", s), "Specify one trial letter, e.g. b.")
    return s


def _rank(rows, limit=3):
    ordered = sorted(rows.items(), key=lambda kv: (-kv[1]["io_us"]-kv[1]["prepare_us"], kv[0]))
    return [dict(block=idx, loads=b["loads"], bytes=b["bytes"],
                 cost_us=b["io_us"]+b["prepare_us"]) for idx, b in ordered[:limit]]


@dataclass
class Trial:
    summary: dict
    costs: dict
    manifest: dict


class Reports:
    def __init__(self, workspace):
        self.ws = workspace
        self.files = {}
        self.locks = set()

    def _present(self, name):
        try:
            return self.ws.entry(name)
        except FileNotFoundError:
            return None

    def _json(self, name):
        # Each path is a fixed report name and validated build/trial ID.
        entry = self._present(name)
        require(entry and not entry.directory and 0 < entry.size <= 524288,
                f"Missing, empty or oversized report: {name}.")
        try:
            data = json.loads(self.ws.read(name), object_pairs_hook=_unique)
        except (ValueError, RecursionError, OSError):
            raise ToolError(f"Cannot read a complete JSON report: {name}.") from None
        require(isinstance(data, dict), f"Expected a report object: {name}.")
        if name in self.files:
            require(self.files[name] == entry, "Report changed during inspection.")
        self.files[name] = entry
        return data

    def _build(self, token):
        if token == "latest":
            matches = self.ws.matching_directories("work", PREFIX + r"[1-9][0-9]{0,5}")
            require(matches, "No native verification folders in work.")
            token = str(max(int(n[len(PREFIX):]) for n in matches))
        require(re.fullmatch(r"[1-9][0-9]{0,5}", token), "Specify a build number or latest.")
        return int(token)

    def _link(self, build):
        name = f"work/{PREFIX}{build}/link-result.json"
        data = self._json(name)
        sizes = {key: _number(data, key) for key in SIZE_FIELDS if key in data}
        require(sizes.get("dol_bytes") and "static_mem1_remaining" in sizes,
                f"No DOL/MEM1 measurements in {name}.")
        return sizes, data

    def _trial(self, build, label, link):
        base = f"work/{PREFIX}{build}/{_trial(label)}"
        lock = base + "/interrupted-run.lock"
        require(not self._present(lock), f"Trial {label} marked interrupted. Excluded.")
        self.locks.add(lock)
        result = self._json(base + "/results.json")
        costs = self._json(base + "/costs.json")
        stage = self._json(base + "/export/staged.json")
        require(result.get("trial") == label and costs.get("available") is True,
                "Missing costs or wrong trial label.")
        require({"CLOCK.BIN", "ENDCOPY.BIN", "GAME.ISO", "GAME.ELF", "BOOT.TXT"} <= stage.keys()
                and all(_digest(v) for v in stage.values()), "Invalid fixed-clock manifest.")
        for field, filename in DIGESTS.items():
            if field == "vu1_banks_sha256" and not link.get(field) and filename not in stage:
                continue
            require(_digest(link.get(field)) and link[field] == stage.get(filename),
                    f"Trial {label} does not match the {field} receipt.")
        copy = _number(result, "copy", 16, 999984)
        # Matches the project's tools/wii_probe.py copy_request convention.
        require(copy % 16 == 0 and hashlib.sha256(copy.to_bytes(4, "big")).hexdigest()
                == stage["ENDCOPY.BIN"], "Checkpoint does not match the staged request.")
        first, last = _number(result, "first_tick"), _number(result, "last_tick")
        require(last >= copy and last-first+1 == min(last, 64), "Invalid tick range.")
        capacity = _number(costs, "capacity", 1, 4096)
        require(capacity == _number(link, "blocks", 1, 4096), "Block capacity differs from the build receipt.")
        blocks = costs.get("blocks")
        require(isinstance(blocks, list) and len(blocks) == _number(costs, "loaded", 1, capacity)
                == _number(result, "blocks"), "Incomplete block table.")
        rows = {}
        repeat = 0
        for b in blocks:
            require(isinstance(b, dict), "Invalid cost row.")
            idx = _number(b, "block", 0, capacity-1)
            require(idx not in rows, "Duplicate block.")
            row = {k: _number(b, k, int(k in ("loads", "bytes"))) for k in COST_FIELDS}
            require(row["bytes"] % row["loads"] == 0, "Inconsistent per-load size.")
            repeat += row["bytes"] - row["bytes"] // row["loads"]
            rows[idx] = row
        totals = {k: sum(row[k] for row in rows.values()) for k in COST_FIELDS}
        for report in (costs, result):
            require(isinstance(report.get("totals"), dict)
                    and all(_number(report["totals"], k) == v for k, v in totals.items()),
                    "Totals disagree with the block table.")
        summary = dict(trial=label, copy=copy, ticks=[first, last],
                       pictures=_number(result, "pictures", 1), blocks=len(rows),
                       **totals, repeat_bytes=repeat)
        return Trial(summary, rows, stage)

    def brief(self, build):
        base = f"work/{PREFIX}{build}"
        require(self.ws.entry(base).directory, "Expected a build directory.")
        sizes, link = self._link(build) if self._present(base + "/link-result.json") else ({}, {})
        trials = {}
        sample = None
        for label in sorted(self.ws.matching_directories(base, "[a-z]")):
            root = f"{base}/{label}"
            if self._present(root + "/interrupted-run.lock"):
                state = "interrupted"
            elif not self._present(root + "/results.json"):
                state = "no summary"
            else:
                try:
                    t = self._trial(build, label, link)
                    state = f"copy {t.summary['copy']}"
                    sample = t
                except ToolError:
                    state = "inconsistent or incomplete"
            trials[label] = state
        result = dict(build=build, link=sizes or "no receipt", trials=trials)
        if sample:
            result["sample_trial"] = sample.summary["trial"]
            result["repeat_bytes"] = sample.summary["repeat_bytes"]
            result["costliest_blocks"] = [b["block"] for b in _rank(sample.costs)]
        checks = {}
        for filename in ("comparison.json", "fast-comparison.json", "late/comparison.json", "clock-fast.json"):
            path = base + "/" + filename
            if not self._present(path):
                continue
            try:
                report = self._json(path)
                fields = report.get("checks")
                if filename == "clock-fast.json":
                    keys = ("images", "controls", "graphics", "loads")
                    require(all(type(report.get(k)) is bool for k in keys), "Missing clock checks.")
                    checks[filename] = {k: report[k] for k in keys}
                elif isinstance(fields, dict) and fields:
                    require(all(type(v) is bool for v in fields.values()), "Bad checks.")
                    checks[filename] = dict(passed=sum(fields.values()), total=len(fields))
                elif isinstance(report.get("changed_images"), list):
                    checks[filename] = dict(changed_images=len(report["changed_images"]))
                elif type(report.get("image_equal")) is bool:
                    checks[filename] = dict(image_equal=report["image_equal"])
                else:
                    checks[filename] = "other format"
            except ToolError:
                checks[filename] = "unreadable"
        result["archived_checks"] = checks
        result["handoff"] = self._anchors()
        return result

    def _anchors(self):
        lines = self.ws.read("source/AI_CONTEXT.md").splitlines()
        anchors = {}
        for i, text in enumerate(lines, 1):
            for key, marker in (("progress", "## Latest verified progress"), ("resume", "## Resume here"),
                                ("investigate", "**Next native investigation")):
                if text.startswith(marker):
                    anchors.setdefault(key, i)
        return [f"source/AI_CONTEXT.md:{line} ({key})" for key, line in anchors.items()]

    def diff(self, before, after):
        a, _ = self._link(before)
        b, _ = self._link(after)
        return dict(before=before, after=after, baseline=a, candidate=b,
                    delta={k: b[k]-v for k, v in a.items() if k in b})

    def drift(self, build):
        receipt = self._json(f"work/{PREFIX}{build}/link-inputs.json")
        entries = receipt.get("runtime_inputs")
        require(isinstance(entries, dict) and 0 < len(entries) <= 1024,
                "No supported software inventory in link-inputs.json.")
        # No other receipt fields are paths. Never follow a stored workspace,
        # command, environment, input, object or capture reference.
        seen = set()
        for key, expected in entries.items():
            source = key.startswith(tuple(folder + "/" for folder in CODE_DIRS if folder != "tests"))
            require(_digest(expected) and len(key) <= 240 and key.casefold() not in seen
                    and re.fullmatch(r"(?:[a-zA-Z0-9_-][a-zA-Z0-9_.-]*/)*[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", key)
                    and "fixtures" not in key.split("/")
                    and (key in ("ps2wii.py", "wii-runner/Makefile")
                         or (source and PurePosixPath(key).suffix in CODE)),
                    "Invalid or unsupported software inventory entry.")
            seen.add(key.casefold())
        changed, missing = [], []
        budget = 12 << 20
        for key, expected in sorted(entries.items()):
            name = "source/" + key
            item = self._present(name)
            self.files[name] = item
            if not item:
                missing.append(name)
                continue
            budget -= item.size
            require(budget >= 0, "Software inventory exceeded 12 MiB.")
            if hashlib.sha256(self.ws.read_bytes(name)).hexdigest() != expected:
                changed.append(name)
        probe = "source/tools/wii_probe.py"
        return dict(build=build, listed=len(entries), matched=len(entries)-len(changed)-len(missing),
                    changed=len(changed), missing=len(missing),
                    probe="changed" if probe in changed else "missing" if probe in missing else
                          "matched" if "tools/wii_probe.py" in entries else "unlisted",
                    changed_paths=changed[:12], missing_paths=missing[:12],
                    scope="Listed source only. Excludes new files, toolchain, artifacts and game inputs.")

    def hot(self, build, trial, count):
        _, link = self._link(build)
        t = self._trial(build, trial, link)
        return dict(build=build, **t.summary, top=_rank(t.costs, count))

    def pair(self, build, left, right):
        _trial(left)
        _trial(right)
        require(left != right, "Choose two different trials.")
        _, link = self._link(build)
        a, b = [self._trial(build, name, link) for name in (left, right)]
        changed = {k for k in a.manifest.keys() | b.manifest.keys() if a.manifest.get(k) != b.manifest.get(k)}
        workload = ("loads", "bytes")
        different = [n for n in a.costs.keys() | b.costs.keys()
                     if any(a.costs.get(n, {}).get(k) != b.costs.get(n, {}).get(k) for k in workload)]
        equal = {k: a.summary[k] == b.summary[k] for k in ("copy", "ticks", "pictures", "loads", "bytes")}
        comparable = not changed and not different and all(equal.values())
        output = dict(build=build, trials=[left, right], staged_changes=len(changed),
                      clock_only=changed == {"CLOCK.BIN"}, same_counts_and_range=equal,
                      different_blocks=len(different), summary_aligned=comparable,
                      scope="Counts and staged IDs only. No pixel, tick, audio or control verification.")
        if comparable:
            top_b = {r["block"] for r in _rank(b.costs)}
            output["shared_top3"] = [r["block"] for r in _rank(a.costs) if r["block"] in top_b]
            output["delta"] = {k: b.summary[k]-a.summary[k] for k in ("io_us", "prepare_us")}
            output["full_check"] = (f"python -B -m tools.compare_repeats ../work/{PREFIX}{build}/{left}/export "
                                    f"../work/{PREFIX}{build}/{right}/export")
        return output

    def _documents(self):
        for name in (*HANDOFF, "source/ps2wii.py"):
            if entry := self._present(name):
                yield entry
        for folder in CODE_DIRS:
            root = "source/" + folder
            if not self._present(root):
                continue
            scan = self.ws.scan(root)
            require(not scan.partial, "Incomplete source scan.")
            for entry in scan.entries:
                path = PurePosixPath(entry.name)
                if (not entry.directory and path.suffix.lower() in CODE
                        and "fixtures" not in path.parts and entry.size <= 1048576):
                    yield entry

    def find(self, query):
        terms = list(dict.fromkeys(term.strip() for term in query.split(",")))
        require(1 <= len(terms) <= 4, "Choose up to four comma-separated terms.")
        searches = {}
        for term in terms:
            words = re.findall(r"[a-z0-9]+", term)
            require(1 <= len(words) <= 6 and len(term) <= 80 and re.fullmatch(r"[\w .:-]+", term),
                    "Use 1 to 6 short search words.")
            literal = re.compile(r"[\W_]*".join(map(re.escape, words)), re.I)
            searches[term] = (words, literal, {"source": [], "tests": [], "handoff": []})
        budget = 12 << 20
        for entry in self._documents():
            name = entry.name
            budget -= entry.size
            require(budget >= 0, "Source search exceeded 12 MiB.")
            path = PurePosixPath(name)
            group = "handoff" if name in HANDOFF else "tests" if name.startswith("source/tests/") else "source"
            text = self.ws.read(name).lower()
            lines = None
            for words, literal, candidates in searches.values():
                stem_hit = bool(literal.search(path.stem))
                best = None
                if all(word in text for word in words):
                    if lines is None:
                        lines = text.splitlines()
                    for n, line in enumerate(lines, 1):
                        if words[0] not in line or not all(w in line for w in words):
                            continue
                        line = line[:2000]
                        score = (int(stem_hit)*8 + int(bool(literal.search(line)))*4
                                 + int(bool(DECLARATION.search(line)))*2
                                 + int(not line.lstrip().startswith(("#include", "import ", "from "))))
                        if best is None or score > best[0]:
                            best = (score, n)
                if best or stem_hit:
                    score, line = best or (8, None)
                    candidates[group].append((-score, len(name), name, line))
        answers = {}
        for term, (_, _, candidates) in searches.items():
            answers[term] = {k: [f"{name}:{line}" if line else name
                                 for _, _, name, line in sorted(v)[:5 if k == "source" else 3]]
                             for k, v in candidates.items()}
        return answers[terms[0]] if len(terms) == 1 else answers

    def run(self, args):
        self.files.clear()
        self.locks.clear()
        require(sum(map(len, args)) <= 400 and len(args) <= 32, "Shorten the report request.")
        parts = [a.lower() for a in args] or ["brief"]
        kind, rest = parts[0], parts[1:]
        if kind in ("brief", "drift") and len(rest) <= 1:
            action = self.brief if kind == "brief" else self.drift
            result = action(self._build(rest[0] if rest else "latest"))
        elif kind == "diff" and len(rest) == 2:
            result = self.diff(*map(self._build, rest))
        elif kind == "hot" and len(rest) in (2, 3):
            limit = rest[2] if len(rest) == 3 else "3"
            require(re.fullmatch(r"[1-9]|10", limit), "Use 1 to 10 results.")
            result = self.hot(self._build(rest[0]), _trial(rest[1]), int(limit))
        elif kind == "pair" and len(rest) == 3:
            result = self.pair(self._build(rest[0]), rest[1], rest[2])
        elif kind == "focus" and rest:
            result = self.brief(self._build("latest"))
            result["locations"] = self.find(" ".join(rest))
        elif kind == "find" and rest:
            result = self.find(" ".join(rest))
        else:
            raise ToolError("Unknown report or arguments. Use /recomp help.")
        for name, before in self.files.items():
            require(self._present(name) == before, "A file changed during inspection. Retry later.")
        require(not any(self._present(name) for name in self.locks), "Trial interrupted during inspection.")
        return result


def format_report(kind, data):
    title = f"{PROJECT} | {kind} | archived reports only, gameplay unverified"
    if kind == "find":
        title = f"{PROJECT} | software and handoff locations"
    lines = [title]
    def render(obj, indent=""):
        for key, value in obj.items():
            if isinstance(value, dict) and any(isinstance(v, (dict, list)) for v in value.values()):
                lines.append(f"{indent}{key}")
                render(value, indent + "  ")
                continue
            if isinstance(value, dict):
                value = ", ".join(f"{k}={v}" for k, v in value.items()) or "none"
            if isinstance(value, list):
                if key == "top":
                    for b in value:
                        lines.append(f"  Block {b['block']} | {b['loads']} loads | {b['bytes']:,} B | "
                                     f"{b['cost_us']:,} us")
                    continue
                value = ", ".join(str(v) for v in value) or "none"
            lines.append(f"{indent}{key}: {value}")
    render(data)
    return "\n".join(lines)
