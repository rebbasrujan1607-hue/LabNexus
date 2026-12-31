"""Opt-in native artwork discovery. Paths stay on the device and are never reported."""

import base64
from configparser import ConfigParser, Error as ConfigError
import ctypes
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import subprocess
import time

from PIL import Image

SIZE = 64
MAX_SOURCE_BYTES = 8 * 1024 * 1024
REFRESH_SECONDS = 900
_sources = {}
_ambiguous_names = set()
_source_time = 0
_cache = {}


@dataclass(frozen=True)
class Source:
    name: str
    process: str | None
    path: str
    index: int = 0
    identity: str | None = None


def _key(value):
    return re.sub(r"\.exe$", "", str(value or "").strip().casefold())


def _png(image):
    """Preserve aspect ratio and alpha; emit a metadata-free, bounded PNG."""
    image = image.convert("RGBA")
    image.thumbnail((SIZE, SIZE), Image.Resampling.LANCZOS)
    if max(image.size) < SIZE:
        scale = SIZE / max(image.size)
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (SIZE, SIZE))
    canvas.alpha_composite(image, ((SIZE - image.width) // 2, (SIZE - image.height) // 2))
    output = BytesIO()
    canvas.save(output, format="PNG")
    return output.getvalue()


def _mac_sources():
    roots = (Path("/Applications"), Path("/System/Applications"), Path("/System/Applications/Utilities"),
             Path("/System/Library/CoreServices"), Path.home() / "Applications")
    for root in roots:
        for bundle in sorted(root.glob("*.app"))[:500]:
            try:
                with (bundle / "Contents/Info.plist").open("rb") as f:
                    info = plistlib.load(f)
                yield Source(info.get("CFBundleDisplayName") or info.get("CFBundleName") or bundle.stem,
                             info.get("CFBundleExecutable"), str(bundle), identity=info.get("CFBundleIdentifier"))
            except (OSError, ValueError, plistlib.InvalidFileException):
                continue


def _windows_sources():
    import winreg
    location = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, location, 0, winreg.KEY_READ | view) as root:
                    for i in range(min(winreg.QueryInfoKey(root)[0], 1000)):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, i)) as item:
                                name = winreg.QueryValueEx(item, "DisplayName")[0]
                                icon = os.path.expandvars(winreg.QueryValueEx(item, "DisplayIcon")[0]).strip()
                            match = re.fullmatch(r'(?:"([^"]+)"|([^",]+?))(?:,\s*(-?\d+))?', icon)
                            if not match:
                                continue
                            path = Path((match[1] or match[2]).strip())
                            # Never access UNC paths, relative paths, or network drives.
                            if not _fixed_windows_path(path):
                                continue
                            if path.suffix.lower() not in {".exe", ".ico", ".dll"} or not path.is_file():
                                continue
                            if re.search(r"unins|uninstall|setup", path.stem, re.I):
                                continue
                            yield Source(name, path.name if path.suffix.lower() == ".exe" else None,
                                         str(path), int(match[3] or 0), str(hive) + ":" + str(view) + ":" + str(i))
                        except (OSError, ValueError, TypeError):
                            continue
            except OSError:
                continue


def _fixed_windows_path(path):
    if not re.fullmatch(r"[A-Za-z]:", path.drive) or not path.is_absolute():
        return False
    get_type = ctypes.windll.kernel32.GetDriveTypeW
    get_type.argtypes, get_type.restype = [ctypes.c_wchar_p], ctypes.c_uint
    if get_type(str(path.anchor)) != 3 or ":" in str(path)[2:] or ".." in path.parts:
        return False
    # A junction on a fixed drive can redirect a subsequent file read to a share.
    import stat
    for entry in [*reversed(path.parents), path]:
        if entry.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
    return True


def _linux_sources():
    home = Path.home() / ".local/share"
    icon_roots = (home / "icons", Path.home() / ".icons", Path("/usr/share/icons"),
                  Path("/usr/local/share/icons"), Path("/usr/share/pixmaps"))
    # Build a theme index once per inventory refresh, including installed custom themes.
    folders = list(icon_roots)
    for base in icon_roots:
        if not base.is_dir():
            continue
        for theme in sorted(base.iterdir()):
            if not theme.is_dir():
                continue
            sizes = sorted((p for p in theme.iterdir() if p.is_dir()),
                           key=lambda p: (p.name != "64x64", p.name != "48x48", p.name != "scalable", p.name))
            folders.extend(size / "apps" for size in sizes if (size / "apps").is_dir())
    index = {}
    for folder in folders:
        for path in sorted(folder.iterdir()) if folder.is_dir() else ():
            if path.suffix.lower() in {".png", ".svg", ".xpm"} and path.is_file():
                index.setdefault(path.stem, path)
    allowed = (*icon_roots, Path("/opt"), Path("/usr/local/share"))
    for root in (home / "applications", Path("/usr/share/applications"), Path("/usr/local/share/applications")):
        for entry in sorted(root.glob("*.desktop"))[:500]:
            try:
                parser = ConfigParser(interpolation=None, strict=False)
                parser.read(entry, encoding="utf-8")
                name = parser.get("Desktop Entry", "Name")
                icon = parser.get("Desktop Entry", "Icon")
                # Exec is never run. Only a simple executable basename can identify a process.
                words = shlex.split(parser.get("Desktop Entry", "Exec", fallback=""))
                executable = Path(words[0]).name if words and re.fullmatch(r"[\w.+/-]+", words[0]) else None
                if executable in {"env", "flatpak", "snap", "sh", "bash", "zsh"}:
                    executable = None  # Launcher wrappers do not identify the application process.
                candidates = []
                if Path(icon).is_absolute():
                    candidates = [Path(icon)]
                elif re.fullmatch(r"[\w.+-]+", icon):
                    if icon in index:
                        candidates = [index[icon]]
                for path in candidates:
                    if not path.is_file():
                        continue
                    resolved = path.resolve()
                    if (resolved.suffix.lower() in {".png", ".svg", ".xpm"} and
                            any(resolved.is_relative_to(base.resolve()) for base in allowed)):
                        yield Source(name, executable, str(resolved), identity=entry.name)
                        break
            except (OSError, ValueError, UnicodeError, ConfigError):
                continue


def discover(system):
    try:
        return list({"Darwin": _mac_sources, "Windows": _windows_sources, "Linux": _linux_sources}[system]())
    except (KeyError, ImportError, OSError):
        return []


_MAC_SCRIPT = r"""
ObjC.import('AppKit');
function run(argv) {
  var result = [];
  for (var i = 0; i < argv.length; i++) {
    try {
      var image = $.NSWorkspace.sharedWorkspace.iconForFile(argv[i]);
      var bitmap = $.NSBitmapImageRep.imageRepWithData(image.TIFFRepresentation);
      var data = bitmap.representationUsingTypeProperties($.NSPNGFileType, $({}));
      result.push(ObjC.unwrap(data.base64EncodedStringWithOptions(0)));
    } catch (e) { result.push(null); }
  }
  return JSON.stringify(result);
}
"""


def _mac_bundle_icon(path):
    """Read the bundle's declared icon resource when it is an ICNS file."""
    try:
        bundle = Path(path).resolve()
        with (bundle / "Contents/Info.plist").open("rb") as f:
            info = plistlib.load(f)
        name = info.get("CFBundleIconFile") or info.get("CFBundleIconName")
        if not isinstance(name, str) or Path(name).name != name:
            return None
        if not name.lower().endswith(".icns"):
            name += ".icns"
        root = (bundle / "Contents/Resources").resolve()
        resource = (root / name).resolve()
        if not resource.is_relative_to(root) or not resource.is_file() or resource.stat().st_size > MAX_SOURCE_BYTES:
            return None
        with Image.open(resource) as image:
            if image.format != "ICNS":
                return None
            return _png(image)
    except (OSError, ValueError, plistlib.InvalidFileException, Image.DecompressionBombError):
        return None


def _mac_extract(paths):
    output = {}
    remaining = []
    for path in paths:
        icon = _mac_bundle_icon(path)
        if icon:
            output[path] = icon
        else:
            remaining.append(path)
    # Workspace rendering can be expensive. Defer the rest to the next cycle.
    attempted = remaining[:8]
    rendered = _mac_workspace_extract(attempted) if attempted else {}
    output.update({path: rendered.get(path) for path in attempted})
    return output


def _mac_workspace_extract(paths):
    try:
        import json
        result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _MAC_SCRIPT, "--", *paths],
                                capture_output=True, text=True, timeout=25, check=False)
        if result.returncode or len(result.stdout) > len(paths) * MAX_SOURCE_BYTES * 2 + 100:
            return {}
        values = json.loads(result.stdout)
        output = {}
        for path, value in zip(paths, values):
            if value:
                raw = base64.b64decode(value, validate=True)
                with Image.open(BytesIO(raw)) as image:
                    # Headless sessions can return an almost transparent placeholder.
                    rgba = image.convert("RGBA")
                    if rgba.getchannel("A").getextrema()[1] >= 128:
                        output[path] = _png(rgba)
        return output
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def _windows_extract(source):
    """Extract a resource without starting the executable."""
    if Path(source.path).suffix.casefold() == ".ico":
        if Path(source.path).stat().st_size > MAX_SOURCE_BYTES:
            return None
        with Image.open(source.path, formats=["ICO"]) as image:
            return _png(image)
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32", use_last_error=True)
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    ptr = ctypes.c_void_p
    shell.ExtractIconExW.argtypes = [w.LPCWSTR, ctypes.c_int, ctypes.POINTER(ptr), ctypes.POINTER(ptr), w.UINT]
    shell.ExtractIconExW.restype = w.UINT
    icon = ptr()
    if not shell.ExtractIconExW(source.path, source.index, ctypes.byref(icon), None, 1) or not icon:
        return None
    user.DestroyIcon.argtypes = [ptr]
    user.DrawIconEx.argtypes = [ptr, ctypes.c_int, ctypes.c_int, ptr, ctypes.c_int, ctypes.c_int, w.UINT, ptr, w.UINT]
    gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = [ptr], ptr
    gdi.CreateDIBSection.argtypes, gdi.CreateDIBSection.restype = [ptr, ptr, w.UINT, ctypes.POINTER(ptr), ptr, w.DWORD], ptr
    gdi.SelectObject.argtypes, gdi.SelectObject.restype = [ptr, ptr], ptr
    gdi.GdiFlush.argtypes, gdi.GdiFlush.restype = [], w.BOOL
    gdi.DeleteObject.argtypes = [ptr]
    gdi.DeleteDC.argtypes = [ptr]
    # BITMAPINFOHEADER, top-down 32-bit BGRA.
    class Header(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("width", w.LONG), ("height", w.LONG), ("planes", w.WORD),
                    ("bits", w.WORD), ("compression", w.DWORD), ("image_size", w.DWORD),
                    ("x", w.LONG), ("y", w.LONG), ("used", w.DWORD), ("important", w.DWORD)]
    dc = bitmap = previous = None
    try:
        dc = gdi.CreateCompatibleDC(None)
        header = Header(ctypes.sizeof(Header), SIZE, -SIZE, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ptr()
        bitmap = gdi.CreateDIBSection(dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        if not dc or not bitmap or not bits:
            return None
        previous = gdi.SelectObject(dc, bitmap)
        backgrounds = []
        for color in (0, 255):
            ctypes.memset(bits, color, SIZE * SIZE * 4)
            if not user.DrawIconEx(dc, 0, 0, icon, SIZE, SIZE, 0, None, 3):
                return None
            if not gdi.GdiFlush():
                return None
            backgrounds.append(ctypes.string_at(bits, SIZE * SIZE * 4))
        black, white = backgrounds
        pixels = bytearray()
        for i in range(0, len(black), 4):
            alpha = max(0, min(255, 255 - max(white[i + j] - black[i + j] for j in range(3))))
            rgb = [min(255, round(black[i + j] * 255 / alpha)) if alpha else 0 for j in (2, 1, 0)]
            pixels.extend((*rgb, alpha))
        image = Image.frombytes("RGBA", (SIZE, SIZE), bytes(pixels))
        if image.getchannel("A").getextrema()[1] == 0:
            return None
        return _png(image)
    finally:
        if previous:
            gdi.SelectObject(dc, previous)
        if bitmap:
            gdi.DeleteObject(bitmap)
        if dc:
            gdi.DeleteDC(dc)
        user.DestroyIcon(icon)


def _linux_extract(source):
    path = Path(source.path)
    if path.stat().st_size > MAX_SOURCE_BYTES:
        return None
    if path.suffix.lower() == ".svg":
        # SVG is active XML: accept only local, self-contained artwork.
        data = path.read_bytes()
        if len(data) > 512 * 1024 or re.search(br"<!DOCTYPE|<!ENTITY|@import|javascript:|\\", data, re.I):
            return None
        import xml.etree.ElementTree as ET
        try:
            root = ET.fromstring(data)
            for node in root.iter():
                if node.tag.rsplit("}", 1)[-1].lower() in {"script", "foreignobject"}:
                    return None
                for key, value in [*node.attrib.items(), ("text", node.text or "")]:
                    key = key.rsplit("}", 1)[-1].lower()
                    if key.startswith("on") or key == "base" or (key == "href" and not value.strip().startswith("#")):
                        return None
                    if re.search(r"url\s*\(", value, re.I) and re.search(
                            r"""url\s*\(\s*["']?(?!#)""", value, re.I):
                        return None
        except ET.ParseError:
            return None
    else:
        data = path.read_bytes()
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 16_000_000:
                return None
            return _png(image)
    except (OSError, ValueError):
        # SVG needs the system's optional GdkPixbuf loader; no external converter is installed.
        if path.suffix.lower() != ".svg":
            return None
        import ctypes.util
        lib = ctypes.util.find_library("gdk_pixbuf-2.0")
        obj = ctypes.util.find_library("gobject-2.0")
        if not lib or not obj:
            return None
        pix, gobj = ctypes.CDLL(lib), ctypes.CDLL(obj)
        ptr = ctypes.c_void_p
        pix.gdk_pixbuf_new_from_file_at_scale.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ptr]
        pix.gdk_pixbuf_new_from_file_at_scale.restype = ptr
        for name in ("get_width", "get_height", "get_rowstride", "get_n_channels"):
            getattr(pix, "gdk_pixbuf_" + name).argtypes = [ptr]
            getattr(pix, "gdk_pixbuf_" + name).restype = ctypes.c_int
        pix.gdk_pixbuf_get_pixels.argtypes, pix.gdk_pixbuf_get_pixels.restype = [ptr], ptr
        gobj.g_object_unref.argtypes = [ptr]
        image = pix.gdk_pixbuf_new_from_file_at_scale(os.fsencode(path), SIZE, SIZE, 1, None)
        if not image:
            return None
        try:
            w, h = pix.gdk_pixbuf_get_width(image), pix.gdk_pixbuf_get_height(image)
            stride, channels = pix.gdk_pixbuf_get_rowstride(image), pix.gdk_pixbuf_get_n_channels(image)
            if not 0 < w <= SIZE or not 0 < h <= SIZE or channels not in (3, 4):
                return None
            pixels = ctypes.string_at(pix.gdk_pixbuf_get_pixels(image), stride * (h - 1) + w * channels)
            mode = "RGBA" if channels == 4 else "RGB"
            return _png(Image.frombytes(mode, (w, h), pixels, "raw", mode, stride))
        finally:
            gobj.g_object_unref(image)


def _fingerprint(source):
    try:
        path = Path(source.path)
        stat = path.stat()
        extra = ()
        if path.suffix.lower() == ".app":
            with (path / "Contents/Info.plist").open("rb") as f:
                info = plistlib.load(f)
            name = info.get("CFBundleIconFile") or info.get("CFBundleIconName")
            if isinstance(name, str) and Path(name).name == name:
                resource = path / "Contents/Resources" / (name if name.endswith(".icns") else name + ".icns")
                if resource.is_file():
                    s = resource.stat()
                    extra = (s.st_mtime_ns, s.st_size)
        return stat.st_mtime_ns, stat.st_size, extra
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


def _associated_processes():
    """Paths are used only for local matching and never included in telemetry."""
    import psutil
    matches = {}
    for process in psutil.process_iter(["name", "exe"]):
        try:
            name, exe = process.info.get("name"), process.info.get("exe")
            if name and exe:
                matches.setdefault(_key(name), set()).add(str(Path(exe).resolve()))
        except (OSError, psutil.Error):
            continue
    return matches


def _matches_process(source, paths, system):
    try:
        path = Path(source.path)
        if system == "Darwin":
            expected = path / "Contents/MacOS" / (source.process or "")
        elif system == "Windows":
            expected = path
        else:
            executable = shutil.which(source.process or "")
            if not executable:
                return False
            expected = Path(executable)
        return paths == {str(expected.resolve())}
    except (OSError, ValueError):
        return False


def _running_mac_bundle(key, paths):
    """Resolve a running application outside standard installation folders."""
    if len(paths) != 1:
        return None
    executable = Path(next(iter(paths)))
    for parent in executable.parents:
        if parent.suffix.lower() != ".app":
            continue
        try:
            with (parent / "Contents/Info.plist").open("rb") as f:
                info = plistlib.load(f)
            process = info.get("CFBundleExecutable")
            if not process or _key(process) != key:
                return None
            source = Source(info.get("CFBundleDisplayName") or info.get("CFBundleName") or parent.stem,
                            process, str(parent), identity=info.get("CFBundleIdentifier"))
            return source if _matches_process(source, paths, "Darwin") else None
        except (OSError, ValueError, plistlib.InvalidFileException):
            return None
    return None


def _running_windows_executable(name, paths):
    if len(paths) != 1:
        return None
    path = Path(next(iter(paths)))
    try:
        if path.suffix.lower() == ".exe" and _fixed_windows_path(path) and path.is_file():
            return Source(name, path.name, str(path), identity=str(path))
    except (OSError, AttributeError):
        pass
    return None


def _installed_windows_executable(item):
    """Use the locally corroborated executable, never a display-name guess."""
    target = item.get("_windows_executable")
    if not target:
        return None
    try:
        path = Path(target)
        if path.suffix.lower() == ".exe" and _fixed_windows_path(path) and path.is_file():
            return Source(item["name"], path.name, str(path), identity=str(path))
    except (OSError, AttributeError, TypeError):
        pass
    return None


def attach_icons(software, activity, system, limit=None, stats=None):
    """Attach only unambiguous native matches; return hash -> PNG for separate upload."""
    global _sources, _source_time, _cache, _ambiguous_names
    now = time.monotonic()
    if not _source_time or now - _source_time >= REFRESH_SECONDS:
        sources = discover(system)
        by_name, by_process, by_identity = {}, {}, {}
        for source in sources:
            resource = (source.path, source.index)
            by_name.setdefault(_key(source.name), {})[resource] = source
            if source.process:
                by_process.setdefault(_key(source.process), {})[resource] = source
            if source.identity:
                by_identity.setdefault(source.identity, {})[resource] = source
        _ambiguous_names = {name for name, values in by_name.items() if len(values) > 1}
        _sources = {name: next(iter(values.values())) for name, values in by_name.items() if len(values) == 1}
        _sources.update({"\0" + name: next(iter(values.values())) for name, values in by_process.items() if len(values) == 1})
        _sources.update({"\1" + identity: next(iter(values.values())) for identity, values in by_identity.items() if len(values) == 1})
        _source_time = now
        # Keep unchanged successful extractions across inventory refreshes, so
        # large inventories finish even when extraction is spread across cycles.
        live = set(_sources.values())
        _cache = {source: entry for source, entry in _cache.items()
                  if source in live and entry[1] and entry[0] == _fingerprint(source)}
    matched = []
    if activity:
        processes = _associated_processes()
        for item in sorted(activity, key=lambda item: (not item.get("focused"), item.get("state") != "window")):
            key = _key(item["name"])
            source = _sources.get("\0" + key)
            if system == "Darwin" and item.get("state") == "window" and not source:
                source = _running_mac_bundle(key, processes.get(key, set()))
            if system == "Windows" and item.get("state") == "window" and (
                    not source or not _matches_process(source, processes.get(key, set()), system)):
                source = _running_windows_executable(item["name"], processes.get(key, set()))
            if source and _matches_process(source, processes.get(key, set()), system):
                matched.append((item, source))
    fallbacks = {}
    unresolved = ambiguous = conflicts = unsupported = 0
    for item in software:
        identity = item.get("_application_id")
        has_windows_target = system == "Windows" and bool(item.get("_windows_executable"))
        source = _installed_windows_executable(item) if has_windows_target else None
        if system == "Windows" and item.get("source") == "installed":
            # A product can point to artwork in a separate DLL/ICO or a nonzero
            # resource index. A unique registry display name is required.
            declared = _sources.get(_key(item["name"]))
            if declared and has_windows_target and declared.process:
                import ntpath
                if ntpath.normcase(declared.path) != ntpath.normcase(item["_windows_executable"]):
                    conflicts += 1
                    declared = None
            if declared and source and (declared.path, declared.index) != (source.path, source.index):
                fallbacks[id(item)] = source
            source = declared or source
            if not source:
                if _key(item["name"]) in _ambiguous_names:
                    ambiguous += 1
                else:
                    unresolved += 1
        elif system == "Windows" and item.get("category") == "desktop" and item.get("source") != "executable":
            unsupported += 1
            continue
        elif not has_windows_target:
            source = _sources.get("\1" + identity) if identity else _sources.get(_key(item["name"]))
        if source and (item.get("source") in {"installed", "desktop_entry"} or
                       (item.get("source") == "executable" and source.process and
                        _key(item.get("process_key")) == _key(source.process))):
            matched.append((item, source))
    if system == "Windows":
        software_ids = {id(item) for item in software}
        matched.sort(key=lambda pair: id(pair[0]) not in software_ids)
    # Declared ICNS resources can be read in one bounded inventory pass. Only
    # workspace rendering is limited to eight per pass in _mac_extract.
    budget = limit if limit is not None else (600 if system == "Darwin" else 160 if system == "Windows" else 32)
    pending = list(dict.fromkeys(source for _, source in matched if source not in _cache))[:budget]
    if system == "Darwin" and pending:
        images = _mac_extract([source.path for source in pending])
        for source in pending:
            if source.path in images:
                _cache[source] = (_fingerprint(source), images[source.path])
    else:
        for source in pending:
            try:
                raw = _windows_extract(source) if system == "Windows" else _linux_extract(source)
                _cache[source] = (_fingerprint(source), raw)
            except (OSError, ValueError, AttributeError, TypeError):
                _cache[source] = (None, None)
    blobs = {}
    failures = 0
    remaining = max(0, budget - len(pending))
    for item, source in matched:
        if system == "Windows" and source in _cache and not _cache[source][1]:
            fallback = fallbacks.get(id(item))
            if fallback and fallback not in _cache and remaining:
                remaining -= 1
                try:
                    _cache[fallback] = (_fingerprint(fallback), _windows_extract(fallback))
                except (OSError, ValueError, AttributeError, TypeError):
                    _cache[fallback] = (None, None)
            source = fallback or source
            if not _cache.get(source, (None, None))[1]:
                failures += 1
        raw = _cache.get(source, (None, None))[1]
        if raw:
            digest = sha256(raw).hexdigest()
            item["icon_sha256"] = digest
            blobs[digest] = raw
    if stats is not None:
        if system == "Windows":
            stats.update(unresolved=unresolved, extraction_failures=failures, ambiguous=ambiguous,
                         conflicts=conflicts, unsupported=unsupported)
        stats.update(matched=len(matched), extracted=len(blobs))
    return blobs
