"""Bounded offline REA analysis shared by chat, MCP and one-shot clients."""
import json
import os
from pathlib import Path
import re
import struct
import subprocess

from src.domain.project import ToolError
from src.infrastructure.tools.workspace import DEFAULT_ROOT

REVISION = "1c71f9a997f234b670b9695cd959e1673be22f5c"
HELP = """Offline REA for GameCube and Wii DOL files
  /rea status                       Check both REA modules on synthetic data
  /rea inspect program.dol          Summarize sections, entry point and BSS
  /rea map program.dol 0x80004000   Map a MEM1 address to a file offset
  /rea compare old.dol new.dol      Compare layout and file sizes
Use relative paths. Quote paths with spaces. Only the first 256 bytes are inspected."""


def _node():
    # Do not search the working directory or evaluate shell wrappers.
    name = "node.exe" if os.name == "nt" else "node"
    for folder in os.get_exec_path():
        base = Path(folder)
        if base.is_absolute() and base != Path.cwd() and (base / name).is_file():
            return base / name
    raise ToolError("REA requires Node.js 24 on PATH. No download attempted.")


def _parse(files, address=None):
    script = DEFAULT_ROOT / "scripts" / "rea.mjs"
    vendor = DEFAULT_ROOT / "third_party" / "rea" / "src"
    payload = {"files": [{"header": buf.hex(), "size": size} for buf, size in files],
               "address": address}
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("NODE_")}
    try:
        proc = subprocess.run(
            [str(_node()), "--no-warnings", "--experimental-vm-modules", "--permission",
             "--allow-fs-read=" + str(script), "--allow-fs-read=" + str(vendor), str(script)],
            cwd=DEFAULT_ROOT, input=json.dumps(payload), text=True, capture_output=True,
            encoding="utf-8", env=env, timeout=25, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        raise ToolError("REA unavailable. Check Node.js 24 and the bundled REA files.") from None


def _self_test():
    # One file-backed text section. Nothing executes.
    words = [0] * 64
    words[0], words[18], words[36], words[56] = 256, 0x80004000, 32, 0x80004000
    good = struct.pack(">64I", *words)
    words[56] += 1
    bad = struct.pack(">64I", *words)
    valid, invalid = _parse([(good, 288), (bad, 288)])
    if not valid["ok"] or valid["mapping"].get("offset") != 256 or invalid["ok"]:
        raise ToolError("REA parser or address mapping failed its self-test.")
    return {"ready": True, "revision": REVISION, "format": "GameCube/Wii DOL",
            "actions": ["inspect", "map", "compare"], "header_bytes": 256}


def _summary(result, length):
    header = result["value"]
    sections = header["sections"]
    return {"file_bytes": length, "entry": hex(header["entryPoint"]),
            "entry_offset": hex(result["mapping"]["offset"]),
            "sections": len(sections),
            "text_bytes": sum(s["size"] for s in sections if s["kind"] == "text"),
            "data_bytes": sum(s["size"] for s in sections if s["kind"] == "data"),
            "bss_bytes": header["bss"]["size"],
            "zero_fill_bytes": sum(g["size"] for g in header["bssGaps"])}


def analyze(workspace, action, path=None, other=None, address=None):
    """The caller supplies a fixed workspace. No arbitrary paths or REA commands."""
    if action == "status" and path is None and other is None and address is None:
        return _self_test()
    if (action not in ("inspect", "map", "compare") or not isinstance(path, str)
            or (action == "compare") != (other is not None)
            or (action == "map") != (address is not None)):
        raise ToolError("Use rea status, inspect FILE, map FILE ADDRESS or compare FILE FILE.")
    if address is not None:
        if not isinstance(address, str) or not re.fullmatch(r"(?:0[xX][0-9a-fA-F]{1,8}|[0-9]{1,10})", address):
            raise ToolError("Use a decimal or 0x-prefixed hexadecimal address.")
        address = int(address, 16 if address.lower().startswith("0x") else 10)
        if address > 0xffffffff:
            raise ToolError("Expected a 32-bit address.")
    paths = [path] if other is None else [path, other]
    if any(not isinstance(p, str) or not 1 <= len(p) <= 480 for p in paths):
        raise ToolError("Choose short relative DOL paths.")
    try:
        files = [workspace.dol_header(p) for p in paths]
    except OSError:
        raise ToolError("DOL unavailable in the selected workspace.") from None
    results = _parse(files, address)
    for i, result in enumerate(results, 1):
        if not result["ok"]:
            raise ToolError(f"REA rejected input {i}. " + str(result["error"])[:180])
    first = results[0]
    if action == "map":
        mapping = first["mapping"]
        section = next((s for s in first["value"]["sections"]
                        if s["address"] <= address < s["address"] + s["size"]), None)
        if "offset" in mapping and section:
            return dict(address=hex(address), file_offset=hex(mapping["offset"]),
                        section=section["kind"], section_offset=hex(address-section["address"]))
        bss = any(g["address"] <= address < g["address"] + g["size"]
                  for g in first["value"]["bssGaps"])
        return dict(address=hex(address), file_offset=None, reason="zero-fill BSS" if bss else mapping["reason"])
    summary = _summary(first, files[0][1])
    if action == "inspect":
        return summary
    second = _summary(results[1], files[1][1])
    return {"same_layout": first["value"] == results[1]["value"],
            "entry_changed": summary["entry"] != second["entry"],
            "delta": {k: second[k] - v for k, v in summary.items() if isinstance(v, int)},
            "scope": "Header layout only. Code, payloads and runtime behavior remain unverified."}


def command(workspace, args, *, machine=False):
    if not args or args == ["help"]:
        return json.dumps({"help": HELP}) if machine else HELP
    action = args[0].lower()
    if len(args) > 3:
        raise ToolError("Use /rea help for command syntax.")
    params = dict(zip(("path", "address" if action == "map" else "other"), args[1:]))
    data = analyze(workspace, action, **params)
    if machine:
        return json.dumps({"tool": "rea", "action": action, "data": data}, separators=(",", ":"))
    return "REA | DOL header only | " + action + "\n" + "\n".join(
        f"{key}: {value}" for key, value in data.items())


def handle(workspace, text):
    name, _, tail = text.strip().partition(" ")
    if name.casefold() != "/rea":
        return None
    import shlex
    try:
        args = [s.strip('"') for s in shlex.split(tail, posix=False)]
    except ValueError:
        raise ToolError("Close quoted paths before running REA.") from None
    result = command(workspace, args)
    print(result)
    return result
