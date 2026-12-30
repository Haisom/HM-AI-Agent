"""Local Windows desktop adapter. Load lazily on Windows only."""
import ctypes as c
import os
import sys
import time
import uuid
from contextlib import contextmanager
from ctypes import wintypes as w
from pathlib import Path

from src.domain.project import ToolError
from src.domain.windows import APPS, PRIORITIES, ElevationRequired, Placement, Rect, Window

P = c.POINTER
D = w.DWORD
H = w.HANDLE
B = w.BOOL
V = c.c_void_p
Q = c.c_ulonglong
GUID = c.c_ubyte * 16
kernel = c.WinDLL("kernel32", use_last_error=True)
user = c.WinDLL("user32", use_last_error=True)
security = c.WinDLL("advapi32", use_last_error=True)
power = c.WinDLL("powrprof", use_last_error=True, winmode=0x800)
shell = c.WinDLL("shell32", use_last_error=True, winmode=0x800)
dwm = c.WinDLL("dwmapi", use_last_error=True, winmode=0x800)
ENUM = c.WINFUNCTYPE(B, H, w.LPARAM)


class Position(c.Structure):
    _fields_ = [("length", D), ("flags", D), ("show", D), ("min", w.POINT),
                ("max", w.POINT), ("normal", w.RECT)]


class Monitor(c.Structure):
    _fields_ = [("size", D), ("bounds", w.RECT), ("work", w.RECT), ("flags", D)]


class Memory(c.Structure):
    _fields_ = [("length", D), ("load", D), ("total", Q), ("available", Q),
                ("other", Q * 5)]


class Battery(c.Structure):
    _fields_ = [("ac", c.c_ubyte), ("status", c.c_ubyte), ("percent", c.c_ubyte),
                ("saver", c.c_ubyte), ("remaining", D), ("full", D)]


class Reason(c.Structure):
    # REASON_CONTEXT with the simple-string variant of its union.
    _fields_ = [("version", D), ("flags", D), ("reason", w.LPWSTR), ("unused", Q * 2)]


class Execute(c.Structure):
    _fields_ = [("size", D), ("mask", D), ("window", H), ("verb", w.LPCWSTR),
                ("file", w.LPCWSTR), ("parameters", w.LPCWSTR), ("directory", w.LPCWSTR),
                ("show", c.c_int), ("instance", H), ("idlist", V), ("className", w.LPCWSTR),
                ("key", H), ("hotkey", D), ("icon", H), ("process", H)]


class Startup(c.Structure):
    _fields_ = [("size", D), ("reserved", V), ("desktop", w.LPWSTR), ("title", V),
                ("dimensions", D * 7), ("flags", D), ("show", w.WORD), ("count", w.WORD),
                ("extra", V), ("stdin", H), ("stdout", H), ("stderr", H)]


class Process(c.Structure):
    _fields_ = [("process", H), ("thread", H), ("pid", D), ("tid", D)]


def _api(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn


def _ok(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


_close = _api(kernel, "CloseHandle", B, H)
_pid = _api(kernel, "ProcessIdToSessionId", B, D, P(D))
_open = _api(kernel, "OpenProcess", H, D, B, D)
_times = _api(kernel, "GetProcessTimes", B, H, P(Q), P(Q), P(Q), P(Q))
_query = _api(kernel, "QueryFullProcessImageNameW", B, H, D, w.LPWSTR, P(D))
_priority = _api(kernel, "GetPriorityClass", D, H)
_set_priority = _api(kernel, "SetPriorityClass", B, H, D)
_token = _api(security, "OpenProcessToken", B, H, D, P(H))
_token_info = _api(security, "GetTokenInformation", B, H, D, V, D, P(D))
_equal = _api(security, "EqualSid", B, V, V)
_wpid = _api(user, "GetWindowThreadProcessId", D, H, P(D))
_ancestor = _api(user, "GetAncestor", H, H, D)
_owned = _api(user, "GetWindow", H, H, D)
_style = _api(user, "GetWindowLongW", w.LONG, H, c.c_int)
_class = _api(user, "GetClassNameW", c.c_int, H, w.LPWSTR, c.c_int)
_visible = _api(user, "IsWindowVisible", B, H)
_enabled = _api(user, "IsWindowEnabled", B, H)
_iconic = _api(user, "IsIconic", B, H)
_zoomed = _api(user, "IsZoomed", B, H)
_placement = _api(user, "GetWindowPlacement", B, H, P(Position))
_place = _api(user, "SetWindowPlacement", B, H, P(Position))
_monitor = _api(user, "MonitorFromWindow", H, H, D)
_info = _api(user, "GetMonitorInfoW", B, H, P(Monitor))
_cloak = _api(dwm, "DwmGetWindowAttribute", c.c_long, H, D, V, D)
_enum = _api(user, "EnumDesktopWindows", B, H, ENUM, w.LPARAM)
_children = _api(user, "EnumChildWindows", B, H, ENUM, w.LPARAM)
_foreground = _api(user, "GetForegroundWindow", H)
_shell_window = _api(user, "GetShellWindow", H)
_directory = _api(kernel, "GetSystemDirectoryW", D, w.LPWSTR, D)
_active = _api(power, "PowerGetActiveScheme", D, H, P(P(GUID)))
_activate = _api(power, "PowerSetActiveScheme", D, H, P(GUID))
_enumerate = _api(power, "PowerEnumerate", D, H, V, V, D, D, V, P(D))
_free = _api(kernel, "LocalFree", H, V)
_request = _api(kernel, "PowerCreateRequest", H, P(Reason))
_hold = _api(kernel, "PowerSetRequest", B, H, D)
_release = _api(kernel, "PowerClearRequest", B, H, D)
_execute = _api(shell, "ShellExecuteExW", B, P(Execute))
_wait = _api(kernel, "WaitForSingleObject", D, H, D)
_exit = _api(kernel, "GetExitCodeProcess", B, H, P(D))
_thread = _api(kernel, "GetCurrentThreadId", D)
_desktop = _api(user, "GetThreadDesktop", H, D)
_object_info = _api(user, "GetUserObjectInformationW", B, H, c.c_int, V, D, P(D))
_create = _api(kernel, "CreateProcessW", B, w.LPCWSTR, w.LPWSTR, V, V, B, D, V, w.LPCWSTR,
               P(Startup), P(Process))


def _desktop_name(thread):
    name = c.create_unicode_buffer(256)
    _ok(_object_info(_ok(_desktop(thread)), 2, name, c.sizeof(name), c.byref(D())))
    return name.value


def _local_windows():
    # Query the caller's own desktop. GetThreadDesktop may be denied for
    # another application's thread even when it is on this desktop.
    handles = []

    @ENUM
    def collect(hwnd, _):
        handles.append(hwnd)
        return True

    _ok(_enum(_ok(_desktop(_thread())), collect, 0))
    return handles


def _utility_windows(pid):
    # A known new PID and a visible top-level window prove launch. Permission
    # to change a window is checked independently by _process and _window.
    found = []

    for hwnd in _local_windows():
        owner = D()
        if (_wpid(hwnd, c.byref(owner)) and owner.value == pid and _visible(hwnd)
                and not _owned(hwnd, 4) and not _style(hwnd, -20) & 0x80
                and _style(hwnd, -16) & 0xc00000 == 0xc00000):
            found.append(hwnd)
    return found


def _wait_for_window(process, pid):
    # A cold Character Map launch can spend several seconds loading
    # fonts before showing its main window. Keep the original PID.
    deadline = time.monotonic() + 30
    while _wait(process, 0) == 258:
        if _utility_windows(pid):
            return _wait(process, 0) == 258
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(.1, remaining))
    return False


def _identity(process):
    token = H()
    _ok(_token(process, 8, c.byref(token)))  # TOKEN_QUERY
    try:
        size, elevated = D(), D()
        _ok(_token_info(token, 20, c.byref(elevated), 4, c.byref(size)))
        if elevated.value:
            raise ToolError("Elevated processes cannot participate. Run hAIsom as a normal user.")
        # TOKEN_USER begins with a SID pointer into this buffer. Keep it alive.
        data = c.create_string_buffer(256)
        _ok(_token_info(token, 1, data, c.sizeof(data), c.byref(size)))
        return data
    finally:
        _close(token)


def require_standard_user():
    _identity(H(-1))  # current process pseudo-handle


def _session(pid):
    session = D()
    _ok(_pid(pid, c.byref(session)))
    return session.value


def system_directory():
    buf = c.create_unicode_buffer(32768)
    if not 0 < _directory(buf, len(buf)) < len(buf):
        raise ToolError("Cannot identify the Windows system directory.")
    return Path(buf.value)


@contextmanager
def _process(pid, write_priority=False):
    if pid in (0, 4, os.getpid()) or _session(pid) != _session(os.getpid()):
        raise ToolError("This process is outside your interactive session.")
    # PROCESS_QUERY_LIMITED_INFORMATION and, only when requested, SET_INFORMATION.
    handle = _ok(_open(0x1000 | (0x200 if write_priority else 0), False, pid))
    try:
        owner, target = _identity(H(-1)), _identity(handle)
        if not _equal(V.from_buffer(owner), V.from_buffer(target)):
            raise ToolError("The target belongs to another Windows account.")
        yield handle
    finally:
        _close(handle)


def _name(hwnd):
    buf = c.create_unicode_buffer(256)
    _ok(_class(hwnd, buf, len(buf)))
    return buf.value


def _coordinates(hwnd):
    pos = Position(length=c.sizeof(Position))
    _ok(_placement(hwnd, c.byref(pos)))
    mode = "minimized" if _iconic(hwnd) else "maximized" if _zoomed(hwnd) else "normal"
    r = pos.normal
    placement = Placement(mode, Rect(r.left, r.top, r.right, r.bottom),
                          mode == "minimized" and bool(pos.flags & 2))
    mon = Monitor(size=c.sizeof(Monitor))
    _ok(_info(_monitor(hwnd, 2), c.byref(mon)))
    # WINDOWPLACEMENT uses workspace coordinates for non-tool windows.
    x, y = mon.bounds.left, mon.bounds.top
    area = Rect(x, y, x + mon.work.right - mon.work.left, y + mon.work.bottom - mon.work.top)
    return placement, area


def _window(hwnd, handle, pid, tid, desktop=None):
    started = Q()
    _ok(_times(handle, c.byref(started), c.byref(Q()), c.byref(Q()), c.byref(Q())))
    buf, count = c.create_unicode_buffer(32768), D(32768)
    _ok(_query(handle, 0, buf, c.byref(count)))
    image = Path(buf.value).name
    kind = _name(hwnd)
    cloaked = D()
    if (_ancestor(hwnd, 2) != hwnd or _owned(hwnd, 4) or hwnd == _shell_window()
            or hwnd not in (_local_windows() if desktop is None else desktop)
            or not _visible(hwnd) or not _enabled(hwnd) or _style(hwnd, -20) & 0x80
            or _cloak(hwnd, 14, c.byref(cloaked), 4) != 0 or cloaked.value
            or kind in {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW"}
            or (kind == "#32770" and image.casefold() not in ("charmap.exe", "sndvol.exe"))
            or image.casefold() in {"consent.exe", "credentialuibroker.exe", "logonui.exe",
                                    "lockapp.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe"}):
        raise ToolError("Select a visible, enabled main application window.")
    placement, area = _coordinates(hwnd)
    return Window(hwnd, pid, started.value, tid, image, kind, placement, area, _ok(_priority(handle)))


class Windows:
    def __init__(self):
        require_standard_user()

    def window(self, hwnd):
        return self._inspect(hwnd, None)

    def _inspect(self, hwnd, desktop):
        pid = D()
        tid = _ok(_wpid(hwnd, c.byref(pid)))
        with _process(pid.value) as handle:
            return _window(hwnd, handle, pid.value, tid, desktop)

    def foreground(self):
        return self.window(_ok(_foreground()))

    def windows(self):
        results = []
        desktop = dict.fromkeys(_local_windows())
        for hwnd in desktop:
            if _visible(hwnd):
                try:
                    results.append(self._inspect(hwnd, desktop))
                except (ToolError, OSError):
                    continue
        return results

    def controls(self, hwnd):
        # Count native controls by class only. Never request their text or values.
        self.window(hwnd)
        counts = {}

        @ENUM
        def collect(child, _):
            try:
                name = _name(child)
                counts[name] = counts.get(name, 0) + 1
            except OSError:
                pass
            return sum(counts.values()) < 128

        _children(hwnd, collect, 0)
        return counts

    def mutate(self, change):
        target = change.target
        hwnd, pid = target.hwnd, D()
        tid = _ok(_wpid(hwnd, c.byref(pid)))
        priority = change.operation == "priority"
        with _process(pid.value, priority) as handle:
            now = _window(hwnd, handle, pid.value, tid)
            if (now.identity() != target.identity() or now.area != target.area
                    or getattr(now, change.operation) != change.before):
                raise ToolError("Application changed since preview. Choose a fresh target.")
            if priority:
                if change.after not in PRIORITIES.values():
                    raise ToolError("Unsupported priority.")
                _ok(_set_priority(handle, change.after))
            elif change.operation == "placement":
                goal = change.after
                pos = Position(length=c.sizeof(Position))
                _ok(_placement(hwnd, c.byref(pos)))
                pos.show = {"normal": 4, "minimized": 7, "maximized": 3}[goal.state]
                pos.flags = 4 | (2 if goal.restore_max else 0)  # async, restore-to-maximized
                pos.normal = w.RECT(*goal.rect)
                _ok(_place(hwnd, c.byref(pos)))
            else:
                raise ToolError("Unsupported desktop operation.")

    def system(self):
        mem = Memory(length=c.sizeof(Memory))
        _ok(_api(kernel, "GlobalMemoryStatusEx", B, P(Memory))(c.byref(mem)))
        root = system_directory().anchor
        free, total = Q(), Q()
        disk = _api(kernel, "GetDiskFreeSpaceExW", B, w.LPCWSTR, P(Q), P(Q), P(Q))
        _ok(disk(root, c.byref(free), c.byref(total), None))
        uptime = _api(kernel, "GetTickCount64", Q)() // 60000
        version = sys.getwindowsversion()
        return (f"Windows build {version.build} | {os.cpu_count()} logical CPUs | uptime {uptime} min\n"
                f"RAM {mem.available / 2**30:.2f} GiB available of {mem.total / 2**30:.2f} GiB\n"
                f"System drive {root} {free.value / 2**30:.1f} GiB free of {total.value / 2**30:.1f} GiB")

    def battery(self):
        state = Battery()
        _ok(_api(kernel, "GetSystemPowerStatus", B, P(Battery))(c.byref(state)))
        source = {0: "battery", 1: "AC"}.get(state.ac, "unknown source")
        percent = f"{state.percent}%" if state.percent <= 100 else "unavailable"
        return f"Power {source} | battery {percent} | energy saver {'on' if state.saver else 'off'}"

    def scheme(self):
        ptr = P(GUID)()
        code = _active(None, c.byref(ptr))
        if code:
            raise c.WinError(code)
        try:
            return str(uuid.UUID(bytes_le=bytes(ptr.contents)))
        finally:
            _free(ptr)

    def schemes(self):
        ids = []
        for index in range(128):
            buf, size = GUID(), D(16)
            code = _enumerate(None, None, None, 16, index, buf, c.byref(size))
            if code == 259:  # ERROR_NO_MORE_ITEMS
                return ids
            if code or size.value != 16:
                raise ToolError("Cannot enumerate installed power plans.")
            ids.append(str(uuid.UUID(bytes_le=bytes(buf))))
        raise ToolError("Too many power plans. No change made.")

    def activate(self, old, new, elevated=False):
        if new not in self.schemes() or old == new or self.scheme() != old:
            raise ToolError("Power plan changed or unavailable. Preview again.")
        if elevated:
            _power_helper(new)
            return
        buf = GUID.from_buffer_copy(uuid.UUID(new).bytes_le)
        code = _activate(None, c.byref(buf))
        if code == 5:
            raise ElevationRequired("Windows requires administrator approval for this power plan.")
        if code:
            raise c.WinError(code)

    def launch(self, name):
        root = system_directory()
        startup = Startup(size=c.sizeof(Startup), desktop=_desktop_name(_thread()), flags=1, show=4)
        proc = Process()
        _ok(_create(str(root / APPS[name]), None, None, None, False, 0, None, str(root),
                    c.byref(startup), c.byref(proc)))
        _close(proc.thread)
        try:
            path, size = c.create_unicode_buffer(32768), D(32768)
            _ok(_query(proc.process, 0, path, c.byref(size)))
            if Path(path.value) != root / APPS[name]:
                raise ToolError("Unexpected utility image. No further actions taken.")
            if _wait_for_window(proc.process, proc.pid):
                return proc.pid
        finally:
            _close(proc.process)
        raise ToolError("Could not verify the new app window. Check the desktop before retrying.")

    def hold(self, display=False):
        reason = Reason(0, 1, "hAIsom timed local work")
        handle = _request(c.byref(reason))
        if not handle or handle == V(-1).value:
            raise c.WinError(c.get_last_error())
        try:
            _ok(_hold(handle, 1))  # PowerRequestSystemRequired
            if display:
                _ok(_hold(handle, 0))  # PowerRequestDisplayRequired
            return handle, display
        except BaseException:
            _close(handle)
            raise

    def release(self, request):
        handle, display = request
        try:
            if display:
                _ok(_release(handle, 0))
            _ok(_release(handle, 1))
        finally:
            _ok(_close(handle))


def _power_helper(scheme):
    """Only the Windows system copy of powercfg receives a UAC request."""
    root = system_directory()
    request = Execute(size=c.sizeof(Execute), mask=0x40 | 0x100,
                      verb="runas", file=str(root / "powercfg.exe"),
                      parameters="/setactive " + str(uuid.UUID(scheme)), directory=str(root), show=0)
    if not _execute(c.byref(request)):
        code = c.get_last_error()
        if code == 1223:
            raise ToolError("Windows elevation was cancelled. No retry.")
        raise c.WinError(code)
    if not request.process:
        raise ToolError("Cannot verify the power helper. Inspect /win power.")
    try:
        if _wait(request.process, 30000) != 0:
            raise ToolError("Power helper has not confirmed completion. Inspect /win power.")
        status = D()
        _ok(_exit(request.process, c.byref(status)))
        if status.value:
            raise ToolError(f"Windows power helper exited with code {status.value}.")
    finally:
        _close(request.process)
