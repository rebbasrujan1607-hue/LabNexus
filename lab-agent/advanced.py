"""Opt-in, read-only inventory and activity metadata. Never reads window titles or argv."""

import ctypes
import ctypes.util
from datetime import datetime, timedelta, timezone
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil

_INVENTORY_CACHE = None
_INVENTORY_AT = 0
_CLOUD_INVENTORY_INTERVAL = 60
_SAFE_NAME = re.compile(r"^[\w .+()#&,'®™\-]{1,80}$", re.UNICODE)
_VERSION = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+){1,4})(?![\d.])")
# Executable availability is distinct from an installed desktop application.
_TOOLS = (
    ("Python", "runtimes", "python", "--version"), ("Java", "runtimes", "java", "-version"),
    ("Node.js", "runtimes", "node", "--version"), ("Git", "tools", "git", "--version"),
    ("VS Code", "tools", "code", "--version"), ("GCC", "tools", "gcc", "--version"),
    ("C++ compiler", "tools", "g++", "--version"), ("JDK compiler", "tools", "javac", "-version"),
    ("MySQL", "databases", "mysql", "--version"), ("PostgreSQL", "databases", "psql", "--version"),
    ("MongoDB", "databases", "mongod", "--version"), ("SQLite", "databases", "sqlite3", "--version"),
)


def _name(value):
    value = str(value or "").strip()
    return value if _SAFE_NAME.fullmatch(value) else None


def _key(value):
    return re.sub(r"\.exe$", "", str(value or "").strip().casefold())


def _desktop_apps(system):
    """Read installed application metadata only; never read launch commands."""
    entries = []
    try:
        if system == "Windows":
            from windows_activity import installed_apps
            return installed_apps()
        if system == "Darwin":
            for folder in (Path("/Applications"), Path("/System/Applications"),
                           Path("/System/Applications/Utilities"), Path.home() / "Applications"):
                if not folder.is_dir():
                    continue
                for app in sorted(folder.glob("*.app"))[:500]:
                    try:
                        with (app / "Contents/Info.plist").open("rb") as stream:
                            info = plistlib.load(stream)
                            entry = (info.get("CFBundleDisplayName") or info.get("CFBundleName") or app.stem,
                                     info.get("CFBundleShortVersionString"), info.get("CFBundleExecutable"))
                            identity = info.get("CFBundleIdentifier")
                            if isinstance(identity, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}", identity):
                                entry += (identity,)
                            entries.append(entry)
                    except (OSError, ValueError, plistlib.InvalidFileException):
                        continue
            return entries, "available" if entries else "unavailable"
        if system == "Linux":
            # Desktop entries are launchers, not proof of package installation.
            for folder in (Path("/usr/share/applications"), Path("/usr/local/share/applications"),
                           Path.home() / ".local/share/applications"):
                if not folder.is_dir():
                    continue
                for file in sorted(folder.glob("*.desktop"))[:500]:
                    try:
                        from configparser import ConfigParser, Error
                        parser = ConfigParser(interpolation=None, strict=False)
                        parser.read(file, encoding="utf-8")
                        entries.append((parser.get("Desktop Entry", "Name", fallback=None), None, None))
                    except (OSError, ValueError, UnicodeError, Error):
                        # Malformed desktop entries are not inventory evidence.
                        continue
            return entries, "available" if entries else "unavailable"
    except (OSError, ImportError):
        return entries, "unavailable"
    return entries, "unsupported"


def _packages(executable):
    # Isolated interpreter, fixed code; no package imports, shell, paths or arguments are reported.
    code = ("import importlib.metadata as m,json,itertools; "
            "print(json.dumps([(d.metadata.get('Name'),d.version) for d in itertools.islice(m.distributions(),201)]))")
    try:
        result = subprocess.run([executable, "-I", "-c", code], capture_output=True, text=True,
                                timeout=8, check=False, shell=False)
        if result.returncode != 0 or len(result.stdout) > 80000:
            return [], "unavailable"
        values = json.loads(result.stdout)
        return values, "available"
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return [], "unavailable"


def _inventory(config):
    global _INVENTORY_CACHE, _INVENTORY_AT, _CLOUD_INVENTORY_INTERVAL
    cloud = getattr(config, "runtime_mode", "local") == "cloud"
    interval = _CLOUD_INVENTORY_INTERVAL if cloud else 900
    if _INVENTORY_CACHE is not None and time.monotonic() - _INVENTORY_AT < interval:
        return _INVENTORY_CACHE
    system = platform.system()
    desktop, desktop_state = _desktop_apps(system)
    items, seen = [], set()
    def add(name, category, version=None, source="executable", environment=None, process_key=None, application_id=None):
        name = _name(name)
        if not name or (category, name.casefold(), environment) in seen or len(items) >= 500:
            return
        seen.add((category, name.casefold(), environment))
        items.append({"name": name, "category": category, "version": _name(version),
                      "source": source, "environment": environment, "process_key": _name(process_key)})
        if application_id:
            items[-1]["_application_id"] = application_id
    if len(desktop) > 280:
        desktop_state = "partial"
    for entry in desktop[:280]:
        if system == "Windows":
            import ntpath
            name, version, target = entry
            before = len(items)
            add(name, "desktop", version, "installed", process_key=ntpath.basename(target) if target else None)
            if target and len(items) > before:
                items[-1]["_windows_executable"] = target
            continue
        name, version, executable, *identity = entry
        add(name, "desktop", version, "desktop_entry" if system == "Linux" else "installed",
            process_key=executable, application_id=identity[0] if identity else None)
    for name, category, executable, flag in _TOOLS:
        path = (config.academic_python_executable or sys.executable) if executable == "python" else shutil.which(executable)
        if not path:
            continue
        version = None
        try:
            result = subprocess.run([path, flag], capture_output=True, text=True, timeout=2, check=False, shell=False)
            match = _VERSION.search((result.stdout + result.stderr)[:1000])
            version = match.group(1) if match else None
        except (OSError, subprocess.TimeoutExpired):
            pass
        add(name, category, version, process_key=executable)
    packages, package_state = _packages(config.academic_python_executable or sys.executable)
    if len(packages) > 200:
        package_state = "partial"
    environment = "academic_python" if config.academic_python_executable else "agent_python"
    for pair in packages[:200]:
        if isinstance(pair, list) and len(pair) == 2:
            add(pair[0], "libraries", pair[1], "package_metadata", environment)
    if cloud:
        # Registry/package enumeration can change order without changing content.
        items.sort(key=lambda item: (item["category"], item["name"].casefold(),
                                     item["source"], item.get("environment") or "", item.get("process_key") or ""))
    updated = (items, desktop_state, package_state)
    if cloud:
        # Faster discovery after changes, progressively fewer scans when stable.
        # Never exceed the existing 15-minute inventory freshness bound.
        _CLOUD_INVENTORY_INTERVAL = min(900, _CLOUD_INVENTORY_INTERVAL * 2) if updated == _INVENTORY_CACHE else 60
    _INVENTORY_CACHE = updated
    _INVENTORY_AT = time.monotonic()
    return _INVENTORY_CACHE


def _windows_windows():
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    foreground = user.GetForegroundWindow()
    visible, focused = set(), set()
    @callback_type
    def visit(hwnd, _):
        if user.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                visible.add(pid.value)
                if hwnd == foreground:
                    focused.add(pid.value)
        return True
    if not user.EnumWindows(visit, 0):
        raise OSError("Window enumeration failed")
    if not visible:
        raise OSError("Interactive window metadata unavailable")
    return visible, focused


def _mac_windows():
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ptr = ctypes.c_void_p
    cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    cg.CGWindowListCopyWindowInfo.restype = ptr
    cf.CFStringCreateWithCString.argtypes = [ptr, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFStringCreateWithCString.restype = ptr
    cf.CFArrayGetCount.argtypes = [ptr]
    cf.CFArrayGetCount.restype = ctypes.c_long
    cf.CFArrayGetValueAtIndex.argtypes = [ptr, ctypes.c_long]
    cf.CFArrayGetValueAtIndex.restype = ptr
    cf.CFDictionaryGetValue.argtypes = [ptr, ptr]
    cf.CFDictionaryGetValue.restype = ptr
    cf.CFNumberGetValue.argtypes = [ptr, ctypes.c_int, ptr]
    cf.CFNumberGetValue.restype = ctypes.c_bool
    cf.CFRelease.argtypes = [ptr]
    keys = [cf.CFStringCreateWithCString(None, key, 0x08000100) for key in (b"kCGWindowOwnerPID", b"kCGWindowLayer")]
    windows = cg.CGWindowListCopyWindowInfo(16, 0)
    visible = set()
    try:
        if not windows:
            raise OSError("Window list unavailable")
        for i in range(cf.CFArrayGetCount(windows)):
            item = cf.CFArrayGetValueAtIndex(windows, i)
            numbers = []
            for key in keys:
                value = cf.CFDictionaryGetValue(item, key)
                number = ctypes.c_int()
                if not value or not cf.CFNumberGetValue(value, 3, ctypes.byref(number)):
                    break
                numbers.append(number.value)
            if len(numbers) == 2 and numbers[0] > 0 and numbers[1] == 0:
                visible.add(numbers[0])
        if not visible:
            raise OSError("No window metadata available")
    finally:
        if windows:
            cf.CFRelease(windows)
        for key in keys:
            if key:
                cf.CFRelease(key)
    focused = set()
    try:
        # NSWorkspace provides the foreground process without reading window titles.
        ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.argtypes, objc.objc_getClass.restype = [ctypes.c_char_p], ptr
        objc.sel_registerName.argtypes, objc.sel_registerName.restype = [ctypes.c_char_p], ptr
        send = ctypes.CFUNCTYPE(ptr, ptr, ptr)(("objc_msgSend", objc))
        send_int = ctypes.CFUNCTYPE(ctypes.c_int, ptr, ptr)(("objc_msgSend", objc))
        workspace = send(objc.objc_getClass(b"NSWorkspace"), objc.sel_registerName(b"sharedWorkspace"))
        app = send(workspace, objc.sel_registerName(b"frontmostApplication")) if workspace else None
        pid = send_int(app, objc.sel_registerName(b"processIdentifier")) if app else 0
        if pid > 0:
            focused.add(pid)
    except (OSError, AttributeError, ValueError):
        pass
    return visible, focused


def _window_activity():
    # Native enumeration runs in a bounded child so a platform API failure cannot kill the agent.
    try:
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--window-pids"],
                                capture_output=True, text=True, timeout=5, check=False, shell=False)
        data = json.loads(result.stdout)
        if result.returncode or data.get("state") != "available":
            return set(), set(), data.get("state", "unavailable")
        return set(data["visible"]), set(data["focused"]), "available"
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return set(), set(), "unavailable"


def _x11_windows():
    """Read EWMH window IDs and PIDs only. Wayland has no portable window enumeration API."""
    if os.getenv("WAYLAND_DISPLAY") or not os.getenv("DISPLAY"):
        raise NotImplementedError
    library = ctypes.util.find_library("X11")
    if not library:
        raise NotImplementedError
    x = ctypes.CDLL(library)
    ptr, ulong = ctypes.c_void_p, ctypes.c_ulong
    x.XOpenDisplay.argtypes, x.XOpenDisplay.restype = [ctypes.c_char_p], ptr
    x.XDefaultRootWindow.argtypes, x.XDefaultRootWindow.restype = [ptr], ulong
    x.XInternAtom.argtypes, x.XInternAtom.restype = [ptr, ctypes.c_char_p, ctypes.c_int], ulong
    x.XGetWindowProperty.argtypes = [ptr, ulong, ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
                                    ulong, ctypes.POINTER(ulong), ctypes.POINTER(ctypes.c_int),
                                    ctypes.POINTER(ulong), ctypes.POINTER(ulong), ctypes.POINTER(ptr)]
    x.XFree.argtypes = [ptr]
    x.XCloseDisplay.argtypes = [ptr]
    display = x.XOpenDisplay(None)
    if not display:
        raise OSError("X11 display unavailable")
    def values(window, property_name):
        atom = x.XInternAtom(display, property_name, 1)
        if not atom:
            raise OSError("Window property unavailable")
        actual, fmt, count, remaining, data = ulong(), ctypes.c_int(), ulong(), ulong(), ptr()
        status = x.XGetWindowProperty(display, window, atom, 0, 512, 0, 0, ctypes.byref(actual),
                                      ctypes.byref(fmt), ctypes.byref(count), ctypes.byref(remaining), ctypes.byref(data))
        try:
            if status != 0 or fmt.value != 32 or not data or remaining.value:
                raise OSError("Window property unavailable")
            return list(ctypes.cast(data, ctypes.POINTER(ulong))[:count.value])
        finally:
            if data:
                x.XFree(data)
    try:
        root = x.XDefaultRootWindow(display)
        windows = values(root, b"_NET_CLIENT_LIST")
        active = values(root, b"_NET_ACTIVE_WINDOW")
        visible, focused = set(), set()
        for window in windows:
            try:
                pids = values(window, b"_NET_WM_PID")
            except OSError:
                continue
            if pids and pids[0]:
                visible.add(pids[0])
                if active and window == active[0]:
                    focused.add(pids[0])
        if windows and not visible:
            raise OSError("Window process metadata unavailable")
        return visible, focused
    finally:
        x.XCloseDisplay(display)


def _activity(software=None, issues=None):
    visible, focused, state = _window_activity()
    groups = {}
    incomplete = False
    windows = platform.system() == "Windows"
    targets = {_key(item.get("process_key")) for item in software or [] if item.get("_windows_executable")}
    processes = []
    try:
        native = None
        if windows:
            from windows_activity import process_snapshot
            native = process_snapshot()
        entries = native if native is not None else (
            (process.info["pid"], process.info.get("name")) for process in psutil.process_iter(["pid", "name"]))
        for pid, raw_name in entries:
            name = _name(raw_name)
            if not name:
                incomplete = True
                continue
            if windows:
                executable = None
                if _key(name) in targets:
                    try:
                        executable = psutil.Process(pid).exe()
                    except (psutil.Error, OSError):
                        pass
                processes.append((name, executable))
            kind = "window" if pid in visible else "background" if state == "available" else "unknown"
            key = _key(name)
            group = groups.setdefault(key, {"name": name, "state": kind, "count": 0, "focused": False})
            group["count"] += 1
            if kind == "window":
                group["state"] = "window"
            group["focused"] |= pid in focused
    except (psutil.Error, OSError):
        state = "unavailable"
        incomplete = True
    # Compare against the complete process map before limiting the displayed list.
    if windows:
        from windows_activity import classify_processes
        classify_processes(software or [], processes, not incomplete)
    for item in software or []:
        if not windows and item["source"] == "installed" and item.get("process_key"):
            key = _key(item["process_key"])
            item["running_state"] = ("running" if key in groups else
                                     "not_running" if state == "available" and not incomplete else "unknown")
    if issues is not None:
        if len(groups) > 300:
            issues.append("activity_limit")
        if incomplete:
            issues.append("process_enumeration_incomplete")
        if state != "available":
            issues.append("window_metadata_unavailable")
        if windows and any(item.get("source") == "installed" and
                           (not item.get("_windows_executable") or item.get("running_state") == "unknown")
                           for item in software or []):
            issues.append("process_identity_unavailable")
    if len(groups) > 300 or (incomplete and state == "available"):
        state = "partial"
    return sorted(groups.values(), key=lambda x: (not x["focused"], x["state"] != "window", x["name"].casefold()))[:300], state


def collect_advanced(config):
    if not config.extended_monitoring_enabled:
        return None
    cached_items, desktop_state, package_state = _inventory(config)
    items = [dict(item) for item in cached_items]
    activity_issues = []
    activity, activity_state = _activity(items, activity_issues)
    try:
        battery = psutil.sensors_battery()
        battery_data = {"state": "available", "percent": battery.percent, "plugged": battery.power_plugged,
                        "charging": _charging()} if battery else {"state": "not_applicable"}
    except (AttributeError, NotImplementedError):
        battery_data = {"state": "unsupported"}
    except (OSError, psutil.Error):
        battery_data = {"state": "unavailable"}
    cpu_model = platform.processor()
    system = platform.system()
    if system == "Windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                cpu_model = winreg.QueryValueEx(key, "ProcessorNameString")[0]
        except (OSError, ImportError):
            pass
    elif system == "Linux":
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as info:
                cpu_model = next((line.split(":", 1)[1].strip() for line in info if line.startswith("model name") and ":" in line), cpu_model)
        except OSError:
            pass
    elif system == "Darwin":
        try:
            result = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                    text=True, timeout=2, check=False)
            cpu_model = result.stdout.strip() or cpu_model
        except (OSError, subprocess.TimeoutExpired):
            pass
    os_version = platform.release()
    if system == "Darwin":
        os_version = platform.mac_ver()[0] or os_version
    elif system == "Windows":
        os_version = platform.win32_ver()[1] or os_version
    elif system == "Linux":
        try:
            os_version = platform.freedesktop_os_release().get("VERSION_ID") or os_version
        except OSError:
            pass
    inventory_at = datetime.now(timezone.utc) - timedelta(seconds=max(0, time.monotonic() - _INVENTORY_AT))
    cpu_model = str(cpu_model or "").strip()
    cpu_model = cpu_model if re.fullmatch(r"[\w .+()#&,'®™@\-]{1,80}", cpu_model) else None
    result = {"software": items, "desktop_state": desktop_state, "package_state": package_state,
            "inventory_checked_at": inventory_at.isoformat(),
            "activity": activity, "activity_state": activity_state,
            "focus_supported": any(item["focused"] for item in activity),
            "cpu_model": cpu_model, "os_version": _name(os_version), "physical_cores": psutil.cpu_count(logical=False),
            "logical_cores": psutil.cpu_count(logical=True), "uptime_seconds": max(0, int(time.time() - psutil.boot_time())),
            "battery": battery_data}
    if system == "Windows":
        result["activity_issues"] = activity_issues
    return result


def _charging():
    """Power connected is not proof of charging; report only an explicit OS state."""
    system = platform.system()
    try:
        if system == "Windows":
            class PowerStatus(ctypes.Structure):
                _fields_ = [("ac", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                            ("reserved", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
            status = PowerStatus()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)) and status.flags != 255:
                return bool(status.flags & 8)
        elif system == "Darwin":
            result = subprocess.run(["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=2, check=False)
            if "discharging" in result.stdout or "charged" in result.stdout or "not charging" in result.stdout:
                return False
            if re.search(r"\bcharging\b", result.stdout):
                return True
        elif system == "Linux":
            states = []
            for battery in Path("/sys/class/power_supply").glob("BAT*/status"):
                states.append(battery.read_text(encoding="ascii").strip())
            if states and all(state in {"Charging", "Discharging", "Full", "Not charging"} for state in states):
                return "Charging" in states
    except (OSError, AttributeError, subprocess.TimeoutExpired, UnicodeError):
        pass
    return None


def _window_failure_state():
    # Preflight only; never request screen recording permission automatically.
    if platform.system() == "Darwin":
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
            if not cg.CGPreflightScreenCaptureAccess():
                return "permission_unavailable"
        except (OSError, AttributeError):
            pass
    return "unavailable"


if __name__ == "__main__" and sys.argv[1:] == ["--window-pids"]:
    try:
        system = platform.system()
        if system == "Windows":
            visible, focused = _windows_windows()
        elif system == "Darwin":
            visible, focused = _mac_windows()
        elif system == "Linux":
            visible, focused = _x11_windows()
        else:
            print(json.dumps({"state": "unsupported"}))
            sys.exit(0)
        print(json.dumps({"state": "available", "visible": list(visible), "focused": list(focused)}))
    except NotImplementedError:
        print(json.dumps({"state": "unsupported"}))
    except (OSError, AttributeError, ValueError):
        print(json.dumps({"state": _window_failure_state()}))
