"""Native Windows tests on a disposable, non-input desktop. No screenshots or input."""
import ctypes as c
import os
import re
import subprocess
import sys
import uuid
from contextlib import closing, contextmanager
from ctypes import wintypes as w
from unittest.mock import patch

from src.agents.orchestrator.tasks import Tasks
from src.application.tools import LocalTools
from src.application.windows import WindowsControls
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import DEFAULT_ROOT, Workspace

if os.name == "nt":
    from src.infrastructure.tools.win32 import Windows, _api, _ok, kernel, user


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def guard(event, args):
    if event.startswith("socket.") or event == "os.system":
        raise AssertionError("Unexpected network or shell operation")


@contextmanager
def desktop(name, create):
    require(re.fullmatch(r"haisom-test-[0-9a-f]{32}", name), "Invalid test desktop")
    thread = _api(kernel, "GetCurrentThreadId", w.DWORD)()
    current = _api(user, "GetThreadDesktop", w.HANDLE, w.DWORD)
    switch = _api(user, "SetThreadDesktop", w.BOOL, w.HANDLE)
    close = _api(user, "CloseDesktop", w.BOOL, w.HANDLE)
    original = _ok(current(thread))
    if create:
        new = _api(user, "CreateDesktopW", w.HANDLE, w.LPCWSTR, c.c_void_p, c.c_void_p,
                   w.DWORD, w.DWORD, c.c_void_p)
        handle = _ok(new(name, None, None, 0, 0x1ff, None))
    else:
        access = _api(user, "OpenDesktopW", w.HANDLE, w.LPCWSTR, w.DWORD, w.BOOL, w.DWORD)
        handle = _ok(access(name, 0, False, 0x1ff))
    try:
        _ok(switch(handle))
        try:
            yield
        finally:
            _ok(switch(original))
    finally:
        _ok(close(handle))


def fixture(name):
    make = _api(user, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
    destroy = _api(user, "DestroyWindow", w.BOOL, w.HWND)
    get = _api(user, "GetMessageW", c.c_int, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
    dispatch = _api(user, "DispatchMessageW", w.LPARAM, c.POINTER(w.MSG))
    with desktop(name, False):
        handles = []
        try:
            for x in (80, 590):
                hwnd = _ok(make(0, "STATIC", "Synthetic private title", 0x10cf0000,
                                x, 130, 435, 285, None, None, None, None))
                handles.append(hwnd)
                _ok(make(0, "BUTTON", "Synthetic private text", 0x50000000,
                         12, 18, 140, 24, hwnd, None, None, None))
            print(*handles, flush=True)
            msg = w.MSG()
            while get(c.byref(msg), None, 0, 0) > 0:
                dispatch(c.byref(msg))
        finally:
            for hwnd in handles:
                destroy(hwnd)


def check_launch(tasks, approve, name, desktop_name):
    """Only close a freshly created test process bound to the temporary desktop."""
    from src.infrastructure.tools import win32
    from src.domain.windows import APPS
    create = win32._create
    created = []

    def observe(*args):
        startup = c.cast(args[-2], c.POINTER(win32.Startup)).contents
        require(startup.desktop == desktop_name, "Unexpected launch desktop")
        require(args[0] == str(win32.system_directory() / APPS[name]) and args[1] is None,
                "Unexpected executable or parameters")
        result = create(*args)
        if result:
            process = c.cast(args[-1], c.POINTER(win32.Process)).contents
            created.append((process.pid, _ok(win32._open(0x100001, False, process.pid))))
        return result

    try:
        with patch.object(win32, "_create", observe):
            tasks.command("/win open " + name)
            require(not created, "Utility started without approval")
            approve()
            require(len(created) == 1, "Unexpected number of launches")
            matches = [win for win in tasks.windows.os.windows() if win.pid == created[0][0]]
            require(matches, "New utility was missing from the eligible windows")
            tasks.command(f"/win inspect {matches[0].hwnd}")
            if name == "charmap":
                tasks.command(f"/win minimize {matches[0].hwnd}")
                approve()
                tasks.command("/win undo")
                approve()
                require(tasks.windows.os.window(matches[0].hwnd) == matches[0],
                        "Character Map did not return to its original state")
                print("PASS real Character Map minimize and undo")
    finally:
        for pid, handle in created:
            try:
                for hwnd in win32._utility_windows(pid):
                    _api(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)(
                        hwnd, 0x10, 0, 0)
                if win32._wait(handle, 2500) == 258:
                    _ok(_api(kernel, "TerminateProcess", w.BOOL, w.HANDLE, w.UINT)(handle, 0))
                require(win32._wait(handle, 3000) == 0, "Utility cleanup failed")
            finally:
                win32._close(handle)
    print("PASS launch, identity, inspection and cleanup", name, flush=True)


def exercise(ids, pid, desktop_name, apps):
    api = Windows()
    original = [api.window(h) for h in ids]
    require(len(ids) == 2 and all(item.pid == pid for item in original), "Not fixture windows")
    require({i.hwnd for i in api.windows()} == set(ids), "Desktop was not isolated")
    initial_plan = api.scheme()
    out = []
    with closing(WindowsControls(api, interactive=True)) as controls:
        tasks = Tasks(LocalTools(Workspace()), windows=controls, emit=out.append)

        def approve():
            require(controls.pending is not None, "Expected a Windows approval")
            tasks.command("/win approve " + controls.pending.token)
            require(tasks.state == "applied", "Unexpected outcome")

        first, second = ids
        tasks.command("/task windows status then list windows then win power")
        tasks.command(f"/win inspect {first}")
        require("Button" in "\n".join(out) and "Synthetic private" not in "\n".join(out),
                "Control discovery or redaction failed")
        print("PASS native window and control discovery, title redaction and system status", flush=True)
        for action in (f"minimize {first}", f"maximize {first}", f"center {first}",
                       f"left {first}", f"right {first}", f"priority {first} idle",
                       f"split {first} {second}", f"priority {first} below-normal"):
            tasks.command("/win " + action)
            require(original == [api.window(h) for h in ids], "Preview caused a change")
            approve()
            require(original != [api.window(h) for h in ids], "No native change")
            tasks.command("/win undo")
            approve()
            require(original == [api.window(h) for h in ids], "Undo failed")
            print("PASS", action.split()[0], "read-back and undo", flush=True)
        for action in ("maximize", "minimize", "restore"):
            tasks.command(f"/win {action} {first}")
            approve()
        require(original == [api.window(h) for h in ids], "Restore from minimized failed")
        print("PASS maximize, minimize and restore sequence", flush=True)
        tasks.command("/win awake 1 display")
        approve()
        require(controls._request is not None, "Missing Windows power request")
        tasks.command("/win awake off")
        approve()
        require(controls._request is None, "Power request still open")
        print("PASS temporary system and display requests released", flush=True)
        # Exercise both denial branches without requesting elevation or changing the active plan.
        from src.domain.windows import SCHEMES
        choice = next((k for k, v in SCHEMES.items() if v != initial_plan and v in api.schemes()), None)
        if choice:
            from src.infrastructure.tools import win32
            with patch.object(win32, "_activate", return_value=5), \
                    patch.object(win32, "_execute", return_value=False) as elevate:
                for cancel in (True, False):
                    tasks.command("/win plan " + choice)
                    tasks.command("/win approve " + controls.pending.token)
                    require(controls.pending.elevated, "No separate elevation preview")
                    if cancel:
                        tasks.command("/win cancel")
                        elevate.assert_not_called()
                    else:
                        c.set_last_error(1223)
                        try:
                            tasks.command("/win approve " + controls.pending.token)
                        except ToolError as exc:
                            require("cancelled" in str(exc), str(exc))
                        else:
                            raise RuntimeError("Accepted cancelled elevation")
                        elevate.assert_called_once()
                    require(api.scheme() == initial_plan, "Power plan changed")
            print("PASS injected access denial and UAC cancellation, actual plan unchanged")
        if apps:
            for app in ("charmap", "mixer"):
                check_launch(tasks, approve, app, desktop_name)
        require(original == [api.window(h) for h in ids], "Unexpected desktop changes")


def verify(apps=False):
    name = "haisom-test-" + uuid.uuid4().hex
    with desktop(name, True):
        with subprocess.Popen([sys.executable, "-B", "-S", "-m", "scripts.check_windows", "--fixture", name],
                              cwd=DEFAULT_ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              text=True, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            ids = []
            try:
                ids = list(map(int, child.stdout.readline().split()))
                exercise(ids, child.pid, name, apps)
            finally:
                if ids and child.poll() is None:
                    tid = _api(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.c_void_p)(ids[0], None)
                    _api(user, "PostThreadMessageW", w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)(tid, 18, 0, 0)
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            require(child.returncode == 0, "Test window cleanup failed")
    print("PASS temporary desktop and child closed")


if __name__ == "__main__":
    sys.addaudithook(guard)
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        fixture(sys.argv[2])
    else:
        verify(sys.argv[1:] == ["--apps"])
