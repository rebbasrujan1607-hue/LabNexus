"""Local-only Windows application identity matching. Never launch shortcut targets."""

import ctypes
import json
import ntpath
import os
import re
import subprocess

import psutil


def path_key(value):
    if not isinstance(value, str) or not ntpath.isabs(value) or value.startswith(("\\\\", "//")):
        return None
    drive, _ = ntpath.splitdrive(value)
    if len(drive) != 2 or drive[1] != ":" or not value.lower().endswith(".exe"):
        return None
    return ntpath.normcase(ntpath.normpath(value))


def _local_executable(value):
    key = path_key(value)
    if not key or os.name != "nt":
        return None
    drive = ntpath.splitdrive(key)[0] + "\\"
    if ctypes.windll.kernel32.GetDriveTypeW(drive) != 3 or not os.path.isfile(key):
        return None
    if ntpath.basename(key) in {"cmd.exe", "powershell.exe", "pwsh.exe", "msiexec.exe", "rundll32.exe", "explorer.exe"}:
        return None
    return key


def _label(value):
    return " ".join(str(value or "").casefold().split())


def _product_label(value):
    return re.sub(r"\s*\((?:user|system|x64|x86|64-bit|32-bit)\)$", "", _label(value))


def _icon_executable(value):
    # DisplayIcon may include an icon index. It is only corroborating evidence.
    match = re.fullmatch(r'\s*(?:"([^"]+)"|([^",]+?))(?:\s*,\s*-?\d+)?\s*', str(value or ""))
    return path_key((match[1] or match[2]).strip()) if match else None


def _within_install(executable, location):
    if not executable or not isinstance(location, str) or location.startswith(("\\\\", "//")):
        return False
    location = ntpath.normcase(ntpath.normpath(location.strip().strip('"')))
    drive, tail = ntpath.splitdrive(location)
    if len(drive) != 2 or not tail.startswith("\\") or tail == "\\":
        return False
    try:
        return ntpath.commonpath((executable, location)) == location
    except ValueError:
        return False


_SHORTCUTS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$shell = New-Object -ComObject WScript.Shell
$roots = @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('CommonPrograms'))
$links = foreach ($root in $roots) {
  if ($root -and (Test-Path -LiteralPath $root)) {
    Get-ChildItem -LiteralPath $root -Filter '*.lnk' -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 600 | ForEach-Object {
      try {
        $link = $shell.CreateShortcut($_.FullName)
        [PSCustomObject]@{ name = $_.BaseName; target = $link.TargetPath }
      } catch {}
    }
  }
}
ConvertTo-Json -InputObject @($links) -Compress
"""


def shortcut_targets():
    """Read shell shortcut targets only. Never read arguments or execute a shortcut."""
    if os.name != "nt":
        return {}, False
    powershell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", _SHORTCUTS],
                                capture_output=True, text=True, encoding="utf-8", timeout=12, check=False, shell=False)
        if result.returncode or len(result.stdout) > 1000000:
            return {}, False
        links = json.loads(result.stdout.lstrip("\ufeff"))
        targets = {}
        for link in links:
            target = _local_executable(link.get("target"))
            if target:
                targets.setdefault(_product_label(link.get("name")), set()).add(target)
        return targets, True
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return {}, False


def installed_apps():
    import winreg
    shortcuts, shortcuts_ok = shortcut_targets()
    all_targets = set().union(*shortcuts.values()) if shortcuts else set()
    entries = []
    partial = not shortcuts_ok
    location = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, location, 0, winreg.KEY_READ | view) as root:
                    count = winreg.QueryInfoKey(root)[0]
                    partial |= count > 1000
                    for index in range(min(count, 1000)):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, index)) as item:
                                def read(field):
                                    try:
                                        return winreg.QueryValueEx(item, field)[0]
                                    except OSError:
                                        return None
                                name, version = read("DisplayName"), read("DisplayVersion")
                                if not isinstance(name, str) or read("SystemComponent"):
                                    continue
                                targets = shortcuts.get(_product_label(name), set())
                                icon_target = _icon_executable(read("DisplayIcon"))
                                if icon_target in all_targets:
                                    targets = {icon_target}
                                else:
                                    install_location = read("InstallLocation")
                                    targets = {target for target in targets if _within_install(target, install_location)}
                                # A shortcut is stronger evidence than a DisplayIcon resource,
                                # which may point to an uninstaller or a shared DLL.
                                target = next(iter(targets)) if len(targets) == 1 else None
                                entries.append((name, version, target))
                        except OSError:
                            partial = True
            except FileNotFoundError:
                continue
            except OSError:
                partial = True
    return entries, "partial" if partial else "available" if entries else "unavailable"


def process_snapshot():
    """Toolhelp lists executable names even for many processes whose paths are protected."""
    if os.name != "nt":
        return None
    from ctypes import wintypes as w

    class ProcessEntry(ctypes.Structure):
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", w.DWORD),
                    ("cntThreads", w.DWORD), ("th32ParentProcessID", w.DWORD),
                    ("pcPriClassBase", w.LONG), ("dwFlags", w.DWORD), ("szExeFile", w.WCHAR * 260)]

    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
        kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
        for function in (kernel.Process32FirstW, kernel.Process32NextW):
            function.argtypes = [w.HANDLE, ctypes.POINTER(ProcessEntry)]
            function.restype = w.BOOL
        kernel.CloseHandle.argtypes = [w.HANDLE]
        handle = kernel.CreateToolhelp32Snapshot(0x00000002, 0)
        if handle == ctypes.c_void_p(-1).value or not handle:
            return None
        try:
            entry = ProcessEntry()
            entry.dwSize = ctypes.sizeof(entry)
            if not kernel.Process32FirstW(handle, ctypes.byref(entry)):
                return None
            result = []
            while True:
                result.append((entry.th32ProcessID, entry.szExeFile))
                if len(result) >= 100000:
                    return None
                if not kernel.Process32NextW(handle, ctypes.byref(entry)):
                    return result if ctypes.get_last_error() == 18 else None
        finally:
            kernel.CloseHandle(handle)
    except (OSError, AttributeError):
        return None


def classify_processes(software, processes, enumeration_complete):
    """Compare exact executable paths locally. Inaccessible matching paths stay unknown."""
    by_name = {}
    for name, executable in processes:
        if not name:
            enumeration_complete = False
            continue
        by_name.setdefault(_label(name), []).append(path_key(executable))
    for item in software:
        target = item.get("_windows_executable")
        if item.get("source") != "installed" or not target or not item.get("process_key"):
            continue
        candidates = by_name.get(_label(ntpath.basename(target)), [])
        item["running_state"] = ("running" if target in candidates else
                                 "unknown" if not enumeration_complete or None in candidates else "not_running")
