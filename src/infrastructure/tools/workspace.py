"""Scoped project access. Never follow a link or run project code."""
import ctypes
import os
import re
import stat
import tempfile
from itertools import islice
from pathlib import Path, PureWindowsPath

from src.domain.project import MAX_BYTES, Entry, Scan, ToolError

DEFAULT_ROOT = Path(__file__).resolve().parents[3]
MAX_ENTRIES = 5000
MAX_DEPTH = 16
SKIP = {"__pycache__", "node_modules", "venv", "build", "dist", "target",
        "logs", "agent_memory", "memory", "models", "executions", "data"}
PRIVATE = re.compile(
    r"(^|[._-])(secrets?|credentials?|passwords?|tokens?|private|id_rsa|id_ed25519|"
    r"id_ecdsa|id_dsa|config\.local|api[_-]?keys?|auth|env|cookies?)([._-]|$)", re.I)
PRIVATE_EXT = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".jks", ".log",
               ".sqlite", ".sqlite3", ".db", ".env", ".gguf", ".pyc"}
# Windows hidden, system, reparse, offline, recall-on-open and recall-on-data-access.
UNSAFE_ATTRIBUTES = 0x2 | 0x4 | 0x400 | 0x1000 | 0x40000 | 0x400000


def validate_name(name):
    if (not name or name.startswith(".") or name.endswith((" ", "."))
            or any(ord(ch) < 32 or ch in '<>:"|?*' for ch in name)
            or PureWindowsPath(name).is_reserved() or re.search(r"~\d", name)
            or name.casefold() in SKIP or PRIVATE.search(name)
            or Path(name).suffix.casefold() in PRIVATE_EXT):
        raise ToolError("Path is excluded by the local workspace policy.")


def inspect(path):
    info = path.lstat()
    if (getattr(info, "st_file_attributes", 0) & UNSAFE_ATTRIBUTES
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ToolError("Links, hidden, offline and special items are excluded.")
    return info


def _open_read(path):
    try:
        return path.open("rb")
    except PermissionError as exc:
        if os.name != "nt" or exc.winerror is not None:
            raise
        # The Windows C runtime maps both access denial and sharing violations
        # to EACCES. Query the same read access without following a reparse point.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.restype = ctypes.c_void_p
        # GENERIC_READ, share read/write/delete, OPEN_EXISTING, OPEN_REPARSE_POINT.
        handle = create(str(path), 0x80000000, 7, None, 3, 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            code = ctypes.get_last_error()
            if code in (32, 33):
                raise ctypes.WinError(code) from exc
        else:
            kernel.CloseHandle(ctypes.c_void_p(handle))
        raise


class Workspace:
    def __init__(self, root=None):
        if root is None:
            # The installed package directory is never the user's project.
            installed = DEFAULT_ROOT.name.casefold() in ("site-packages", "dist-packages")
            root = Path.cwd() if installed else DEFAULT_ROOT
        raw = os.fspath(root)
        win = PureWindowsPath(raw)
        if (not raw or raw.startswith(("\\", "//")) or ".." in win.parts
                or (win.drive and not win.is_absolute())):
            raise ToolError("Select a local project folder without parent or network paths.")
        path = Path(raw).absolute()
        if path == path.parent:
            raise ToolError("Choose a project folder, not a drive root.")
        if os.name == "nt":
            if (not re.fullmatch("[a-zA-Z]:", path.drive)
                    or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3):
                raise ToolError("Choose a local fixed drive.")
        parent = Path(path.anchor)
        for part in path.parts[1:]:
            validate_name(part)
            parent /= part
            if not stat.S_ISDIR(inspect(parent).st_mode):
                raise ToolError("The workspace must be a directory.")
        self.root = path
        self._identity = inspect(path)

    @property
    def name(self):
        return self.root.name

    def _item(self, target):
        if not target or target.startswith(("/", "\\")) or ":" in target:
            raise ToolError("Use a relative path inside the selected project.")
        path = self.root
        info = inspect(path)
        if not os.path.samestat(self._identity, info):
            raise ToolError("Project directory changed. Open a fresh session.")
        for part in target.replace("\\", "/").split("/"):
            if part in ("", "."):
                continue
            validate_name(part)
            path /= part
            info = inspect(path)
        return path, info

    def entry(self, target):
        path, info = self._item(target)
        return Entry(path.relative_to(self.root).as_posix(), info.st_size,
                     info.st_mtime_ns, stat.S_ISDIR(info.st_mode))

    def matching_directories(self, target, pattern):
        """List matching child directories only. Never descend into sibling trees."""
        folder, info = self._item(target)
        if not stat.S_ISDIR(info.st_mode):
            raise ToolError("Expected a directory.")
        hits = []
        with os.scandir(folder) as entries:
            for n, item in enumerate(entries):
                if n >= MAX_ENTRIES:
                    raise ToolError("Too many entries for a complete directory listing.")
                if re.fullmatch(pattern, item.name):
                    if self.entry(target + "/" + item.name).directory:
                        hits.append(item.name)
        return hits

    def scan(self, target=".", recursive=True):
        start, info = self._item(target)
        if not stat.S_ISDIR(info.st_mode):
            raise ToolError("Expected a directory.")
        result = Scan([])
        remaining = MAX_ENTRIES

        def visit(folder, depth):
            nonlocal remaining
            try:
                inspect(folder)
                with os.scandir(folder) as stream:
                    names = [item.name for item in islice(stream, remaining + 1)]
            except (ToolError, OSError):
                if folder == start:
                    raise
                result.omitted += 1
                return
            if len(names) > remaining:
                result.partial = True
                names.pop()
            remaining -= len(names)
            for name in sorted(names, key=str.casefold):
                path = folder / name
                try:
                    validate_name(name)
                    item = inspect(path)
                except (ToolError, OSError):
                    result.omitted += 1
                    continue
                directory = stat.S_ISDIR(item.st_mode)
                result.entries.append(Entry(path.relative_to(self.root).as_posix(),
                                            item.st_size, item.st_mtime_ns, directory))
                if directory and recursive:
                    if depth >= MAX_DEPTH or not remaining:
                        result.partial = True
                    else:
                        visit(path, depth + 1)

        visit(start, 1)
        return result

    def read_bytes(self, target):
        path, info = self._item(target)
        if not stat.S_ISREG(info.st_mode):
            raise ToolError("Expected a regular file.")
        if info.st_size > MAX_BYTES:
            raise ToolError("File exceeds the 1 MiB text limit.")
        with _open_read(path) as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(info, opened) or opened.st_nlink != 1:
                raise ToolError("File changed during inspection. Retry the request.")
            raw = stream.read(MAX_BYTES + 1)
            end = os.fstat(stream.fileno())
        if len(raw) != info.st_size or end.st_mtime_ns != info.st_mtime_ns:
            raise ToolError("File changed during inspection. Retry the request.")
        return raw

    def dol_header(self, target):
        """Expose only the DOL header and file size to the offline REA bridge."""
        if not isinstance(target, str) or not target.lower().endswith(".dol"):
            raise ToolError("Select a relative .dol file inside the workspace.")
        path, info = self._item(target)
        if not stat.S_ISREG(info.st_mode) or info.st_size < 256:
            raise ToolError("Expected a DOL file with a complete header.")
        with _open_read(path) as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(info, opened) or opened.st_nlink != 1:
                raise ToolError("DOL changed before inspection.")
            buf = stream.read(256)
            after = os.fstat(stream.fileno())
        if len(buf) != 256 or info.st_size != after.st_size or info.st_mtime_ns != after.st_mtime_ns:
            raise ToolError("DOL changed during inspection.")
        return buf, info.st_size

    def replace_checked(self, target, expected, replacement):
        """Stage next to the original. Refuse stale previews and changed paths."""
        path, info = self._item(target)
        if not stat.S_ISREG(info.st_mode) or self.read_bytes(target) != expected:
            raise ToolError("File changed. Review a new patch before applying.")
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".haisom-edit-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(replacement)
                stream.flush()
                os.fsync(stream.fileno())
            if (self.read_bytes(target) != expected
                    or not os.path.samestat(self._item(target)[1], info)):
                raise ToolError("File changed during staging. Review a new patch.")
            if os.name == "nt":
                # ReplaceFileW preserves the original Windows file's access controls.
                if not ctypes.windll.kernel32.ReplaceFileW(str(path), temporary, None, 0, None, None):
                    raise ctypes.WinError()
            else:
                os.chmod(temporary, stat.S_IMODE(info.st_mode))
                os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def read(self, target):
        raw = self.read_bytes(target)
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        try:
            text = raw.decode(encoding)
        except UnicodeError:
            raise ToolError("Expected UTF-8 or UTF-16 text with a BOM for UTF-16.") from None
        if "\x00" in text:
            raise ToolError("Binary files cannot be read as text.")
        return text

    def branch(self):
        # Read this one fixed metadata file only. No Git process, hooks or remotes.
        self._item(".")
        folder = self.root / ".git"
        try:
            if not stat.S_ISDIR(inspect(folder).st_mode):
                return None
            head = folder / "HEAD"
            if not stat.S_ISREG(inspect(head).st_mode):
                return None
            with head.open("rb") as stream:
                value = stream.read(512).decode("utf-8").strip()
        except (OSError, ToolError, UnicodeError):
            return None
        if re.fullmatch(r"ref: refs/heads/[^\s]+", value):
            return value.removeprefix("ref: refs/heads/")
        if re.fullmatch("[a-f0-9]{40,64}", value):
            return "detached " + value[:12]
        return None
