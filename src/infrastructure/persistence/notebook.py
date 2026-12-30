"""SQLite notebooks. No model, network, project writes or open handles between calls."""
import ctypes
import hashlib
import os
import sqlite3
import stat
import threading
import uuid
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from weakref import WeakValueDictionary

from src.domain.memory import Fragment, Match
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import DEFAULT_ROOT, inspect

DIRECTORY = DEFAULT_ROOT / ".local" / "memory"
_writers = WeakValueDictionary()
_registry_lock = threading.Lock()


def _owner():
    # Local Windows login, independent of the online account or model.
    if os.name != "nt":
        return f"{os.uname().nodename}/{os.getuid()}"
    username = ctypes.create_unicode_buffer(257)
    length = ctypes.c_ulong(len(username))
    if not ctypes.windll.advapi32.GetUserNameW(username, ctypes.byref(length)):
        raise ToolError("Cannot identify the Windows login for offline memory.")
    return "/".join([os.getenv("COMPUTERNAME", ""), os.getenv("USERDOMAIN", ""),
                     username.value]).casefold()


def _check(path, directory=False):
    try:
        info = inspect(path)
    except FileNotFoundError:
        return False
    if directory != stat.S_ISDIR(info.st_mode):
        raise ToolError("Unexpected memory storage path type.")
    return True


class SQLiteNotebook:
    def __init__(self, workspace, *, private=False):
        self.workspace = workspace
        self.private = private
        identity = workspace.root.lstat()
        components = [_owner(), os.path.normcase(str(workspace.root)),
                      str(identity.st_dev), str(identity.st_ino),
                      "private" if private else "project"]
        self.scope = hashlib.sha256("\0".join(components).encode()).hexdigest()
        self.path = DIRECTORY / (self.scope + ".sqlite3")
        # Keep notebooks after the in-place checkout rename only. Retain all
        # other scope checks, especially Windows identity and directory ID.
        if (workspace.root == DEFAULT_ROOT and workspace.root.name.casefold() == "haisom-agent"
                and not self.path.exists()):
            components[1] = os.path.normcase(str(workspace.root.with_name("HM-AI-Agent")))
            legacy = hashlib.sha256("\0".join(components).encode()).hexdigest()
            previous = DIRECTORY / (legacy + ".sqlite3")
            if previous.exists():
                self.scope, self.path = legacy, previous
        # SQLite permits one writer per database. Avoid racing other hAIsom threads
        # for the lock while a slow disk flushes commits. Idle locks expire.
        with _registry_lock:
            self._writer = _writers.setdefault(self.path, threading.Lock())

    @contextmanager
    def _open(self, *, create=False, write=False):
        with self._writer if write else nullcontext():
            with self._transaction(create, write) as db:
                yield db

    @contextmanager
    def _transaction(self, create, write):
        try:
            self.workspace.entry(".")  # Also rejects a replaced or redirected root.
            for folder in (self.path.parent.parent, self.path.parent):
                if not _check(folder, True):
                    if not create:
                        yield None
                        return
                    folder.mkdir(exist_ok=True)
                    _check(folder, True)
            exists = _check(self.path)
            if not exists and not create:
                yield None
                return
            for suffix in ("-journal", "-shm", "-wal"):
                _check(Path(str(self.path) + suffix))
            mode = "rwc" if create else "rw" if write else "ro"
            uri = self.path.as_uri() + "?mode=" + mode
            with closing(sqlite3.connect(uri, uri=True, timeout=10 if write else 3)) as db, db:
                db.execute("PRAGMA temp_store=MEMORY")
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if create and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                    self._initialize(db)
                row = db.execute("SELECT scope FROM metadata").fetchone()
                if row != (self.scope,) or db.execute("PRAGMA user_version").fetchone() != (1,):
                    raise ToolError("Memory scope or schema mismatch. Database left untouched.")
                yield db
        except (sqlite3.Error, OSError) as exc:
            raise ToolError("Local memory unavailable. Check storage, SQLite FTS5 and file "
                            "locks, or start with --no-memory.") from exc

    def _initialize(self, db):
        db.execute("CREATE TABLE metadata(scope TEXT PRIMARY KEY, revision TEXT NOT NULL)")
        db.execute("INSERT INTO metadata VALUES (?, '')", (self.scope,))
        db.execute("""CREATE TABLE notes (
                    id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, label TEXT NOT NULL,
                    kind TEXT NOT NULL, saved TEXT NOT NULL)""")
        db.execute("""CREATE VIRTUAL TABLE fragments USING fts5(
                    label, body, source UNINDEXED, note_id UNINDEXED,
                    tokenize='unicode61 remove_diacritics 2')""")
        if sqlite3.sqlite_version_info >= (3, 42, 0):
            db.execute("INSERT INTO fragments(fragments,rank) VALUES('secure-delete',1)")
        db.execute("PRAGMA user_version=1")

    def revision(self):
        with self._open() as db:
            return db.execute("SELECT revision FROM metadata").fetchone()[0] if db else ""

    @staticmethod
    def _remove(db, label):
        row = db.execute("SELECT id FROM notes WHERE key=?", (label.casefold(),)).fetchone()
        if not row:
            return False
        db.execute("DELETE FROM fragments WHERE note_id=?", row)
        db.execute("DELETE FROM notes WHERE id=?", row)
        # Other terminals can discard any old evidence on their next request.
        db.execute("UPDATE metadata SET revision=?", (uuid.uuid4().hex,))
        return True

    def save(self, label: str, kind: str, parts: list[Fragment]):
        with self._open(create=True, write=True) as db:
            replaced = self._remove(db, label)
            saved = datetime.now(timezone.utc).isoformat(timespec="seconds")
            note = db.execute("INSERT INTO notes(key,label,kind,saved) VALUES(?,?,?,?)",
                              (label.casefold(), label, kind, saved)).lastrowid
            db.executemany("INSERT INTO fragments(label,body,source,note_id) VALUES(?,?,?,?)",
                           [(label, part.body, part.source, note) for part in parts])
            return replaced

    def forget(self, label):
        with self._open(write=True) as db:
            if db is None or not self._remove(db, label):
                raise ToolError("No such memory label in this scope. Use /memory for exact labels.")

    @staticmethod
    def _inventory(db):
        if db is None:
            return 0, ""
        count = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        return count, db.execute("SELECT revision FROM metadata").fetchone()[0]

    def inventory(self):
        with self._open() as db:
            return self._inventory(db)

    def clear(self, expected):
        with self._open(write=True) as db:
            if db is None or self._inventory(db) != expected:
                raise ToolError("Memory changed during confirmation. Review the count again.")
            db.execute("DELETE FROM fragments")
            db.execute("DELETE FROM notes")
            db.execute("UPDATE metadata SET revision=?", (uuid.uuid4().hex,))

    def task_record(self, label):
        if self.private:
            return None
        with self._open() as db:
            if db is None:
                return None
            row = db.execute("""SELECT f.body FROM notes n JOIN fragments f ON n.id=f.note_id
                                WHERE n.key=? AND n.kind='checkpoint' AND f.source='task'""",
                             (label.casefold(),)).fetchone()
            return row[0] if row else None

    def list_page(self, page):
        with self._open() as db:
            if db is None:
                return []
            rows = db.execute("""SELECT label,kind,saved,'','' FROM notes
                                 ORDER BY saved DESC,id DESC LIMIT 21 OFFSET ?""", ((page-1)*20,))
            return [Match(*row) for row in rows]

    def search(self, words, limit):
        # Literal terms only. Never pass user input through as FTS operators.
        query = " OR ".join('"' + word.replace('"', '""') + '"' for word in words)
        if not query:
            return []
        with self._open() as db:
            if db is None:
                return []
            rows = db.execute("""SELECT n.label,n.kind,n.saved,f.source,f.body
                               FROM fragments f JOIN notes n ON f.note_id=n.id
                               WHERE fragments MATCH ?
                               ORDER BY bm25(fragments, 5, 1),n.saved DESC,n.id DESC,f.rowid
                               LIMIT ?""", (query, limit))
            return [Match(*row) for row in rows]
