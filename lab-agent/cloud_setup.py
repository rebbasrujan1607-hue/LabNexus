"""Per-user Cloud Mode setup and foreground lifecycle. No background service."""

import argparse
import ctypes
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import venv

HERE = Path(__file__).resolve().parent
FILES = (
    "agent.py",
    "advanced.py",
    "application_icons.py",
    "windows_activity.py",
    "checks.py",
    "config.py",
    "client.py",
    "credential_store.py",
    "requirements.txt",
)
ID = r"cloud-[0-9a-f]{12}-[1-9][0-9]*"


def require(ok):
    if not ok:
        raise ValueError("Invalid identity, package or permissions")


def powershell(root, script):
    exe = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    return (
        subprocess.run(
            [
                str(exe),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference='Stop'\n" + script,
            ],
            check=True,
            timeout=30,
            env={**os.environ, "LABNEXUS_INSTALL_ROOT": str(root)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        .stdout.decode("ascii")
        .strip()
    )


def create_windows(root):
    sid = powershell(
        root, "[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value"
    )
    # Create with one inheritable access rule. No SACL, ownership change or privilege adjustment.
    require(re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+", sid))

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("nLength", wt.DWORD),
            ("lpSecurityDescriptor", wt.LPVOID),
            ("bInheritHandle", wt.BOOL),
        ]

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    convert = adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [
        wt.LPCWSTR,
        wt.DWORD,
        ctypes.POINTER(wt.LPVOID),
        ctypes.POINTER(wt.DWORD),
    ]
    convert.restype = wt.BOOL
    make = kernel.CreateDirectoryW
    make.argtypes = [wt.LPCWSTR, ctypes.POINTER(SecurityAttributes)]
    make.restype = wt.BOOL
    free = kernel.LocalFree
    free.argtypes = [wt.LPVOID]
    free.restype = wt.LPVOID
    descriptor = wt.LPVOID()
    if not convert("D:P(A;OICI;FA;;;" + sid + ")", 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        if not make(str(root), ctypes.byref(attrs)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        free(descriptor)


def verify_windows(root):
    result = powershell(
        root,
        r"""
$Sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User
$Sections=[System.Security.AccessControl.AccessControlSections]::Owner -bor [System.Security.AccessControl.AccessControlSections]::Access
$Acl=[System.IO.Directory]::GetAccessControl($env:LABNEXUS_INSTALL_ROOT,$Sections)
if (-not $Acl.AreAccessRulesProtected -or $Acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value -ne $Sid.Value) { exit 2 }
$Rules=$Acl.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])
if ($Rules.Count -ne 1) { exit 3 }
$Rule=$Rules[0]
if ($Rule.IsInherited -or $Rule.IdentityReference.Value -ne $Sid.Value -or $Rule.AccessControlType -ne 'Allow') { exit 4 }
if ($Rule.FileSystemRights -ne [System.Security.AccessControl.FileSystemRights]::FullControl) { exit 5 }
if ([int]$Rule.InheritanceFlags -ne 3 -or [int]$Rule.PropagationFlags -ne 0) { exit 6 }
'PRIVATE'
""",
    )
    require(result == "PRIVATE")


def location(identity):
    require(re.fullmatch(ID, identity))
    if os.name == "nt":
        base = Path(os.environ["LOCALAPPDATA"])
        require(re.fullmatch("[A-Za-z]:", base.drive))
    else:
        base = Path.home()
    require(base.is_absolute())
    return base / ("LabNexus-" + identity)


def verify_directory(root):
    info = root.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and not getattr(info, "st_file_attributes", 0)
        & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    if os.name == "nt":
        verify_windows(root)
    else:
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)


def settings():
    raw = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    fields = (
        "runtime_mode",
        "expected_computer_id",
        "server_url",
        "installation_id",
        "computer_code",
        "check_interval_seconds",
        "enrollment_token",
        "display_name",
    )
    values = {key: raw[key] for key in fields}
    require(
        values["runtime_mode"] == "cloud"
        and raw.get("cloud_isolated_test", False) is False
    )
    origin = values["server_url"]
    code = values["computer_code"]
    require(re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", origin))
    require(re.fullmatch(r"[A-Za-z0-9._-]{1,32}", code))
    device = values["expected_computer_id"]
    require(
        values["installation_id"]
        == f"cloud-{hashlib.sha256(origin.encode()).hexdigest()[:12]}-{device}"
    )
    require(re.fullmatch("[A-Za-z0-9_-]{43}", values["enrollment_token"]))
    print(f"Device {code} at {origin}. Verify both with your operator.")
    print(
        "Reports OS, CPU, memory, disk, connectivity and software checks. No remote commands."
    )
    if (
        input("I am authorized to configure monitoring. Continue? [y/N] ")
        .strip()
        .lower()
        != "y"
    ):
        raise SystemExit("Cancelled")
    extended = (
        input(
            "Share battery, app and Python inventory, process names and activity? [y/N] "
        )
        .strip()
        .lower()
        == "y"
    )
    icons = (
        extended
        and input("Separately allow application artwork? [y/N] ").strip().lower() == "y"
    )
    return dict(
        values,
        extended_monitoring_enabled=extended,
        application_icons_enabled=icons,
        report_hostname=False,
    )


def acquire(root, name=".control"):
    # Serialize start, update and removal. The child also takes the agent's native lock.
    handle = (root / name).open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0, 2)
            if not handle.tell():
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise
    return handle


def interpreter(release):
    return release / ("env/Scripts/python.exe" if os.name == "nt" else "env/bin/python")


def prepare(root, identity):
    # Never move a venv or overwrite the working release. Switch only after validation.
    release = root / ("release-" + secrets.token_hex(8))
    if os.name == "nt":
        create_windows(release)
    else:
        release.mkdir(mode=0o700)
    verify_directory(release)
    for name in FILES:
        shutil.copyfile(HERE / name, release / name)
    venv.EnvBuilder(with_pip=True).create(release / "env")
    py = interpreter(release)
    pip = [py, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    subprocess.run(
        [*pip, "install", "--only-binary=:all:", "-r", release / "requirements.txt"],
        check=True,
    )
    subprocess.run([*pip, "check"], check=True)
    subprocess.run(
        [
            py,
            "-I",
            "-c",
            """import sys
sys.path.insert(0,sys.argv[1])
import agent,application_icons,windows_activity,config
c=config.load_config(sys.argv[2])
if c.runtime_mode!='cloud' or c.installation_id!=sys.argv[3]: raise ValueError
agent.LabNexusClient(c)
""",
            release,
            root / "config.json",
            identity,
        ],
        check=True,
    )
    for name in ("cloud_setup.py", "current"):
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
            tmp.write(
                Path(__file__).read_bytes()
                if name.endswith(".py")
                else release.name.encode()
            )
        os.replace(tmp.name, root / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        nargs="?",
        default="install",
        choices=["install", "update", "start", "status", "uninstall"],
    )
    parser.add_argument("identity", nargs="?")
    args = parser.parse_args()
    os.umask(0o077)
    require(sys.version_info >= (3, 10))
    values = settings() if args.action == "install" else None
    identity = (
        values["installation_id"]
        if values
        else args.identity or HERE.name.removeprefix("LabNexus-")
    )
    root = location(identity)
    if values:
        if os.name == "nt":
            create_windows(root)
        else:
            root.mkdir(mode=0o700)
    verify_directory(root)
    try:
        handle = acquire(root)
    except (PermissionError, BlockingIOError):
        print(
            "Agent or maintenance active, or lock unavailable. Use Ctrl+C in its terminal."
        )
        return 1
    with handle:
        # Also detect a child that outlived its controller, or a manually launched agent.
        try:
            with acquire(root, ".labnexus-agent.lock"):
                pass
        except OSError:
            print("Device lock unavailable. Stop this installation before maintenance.")
            return 1
        dest = root / "config.json"
        if values:
            with dest.open("x", encoding="utf-8") as out:
                json.dump(values, out)
        require(dest.is_file() and not dest.is_symlink())
        if os.name != "nt":
            require(
                dest.stat().st_uid == os.getuid() and not dest.stat().st_mode & 0o077
            )
        if args.action == "status":
            print("No foreground controller running.")
            return 0
        if args.action == "uninstall":
            if (
                input(
                    "Revoke in the dashboard first. Type REMOVE to erase this device credential: "
                )
                == "REMOVE"
            ):
                dest.unlink()
                print("Credential removed. Remove this installation directory:", root)
            return 0
        if args.action in ("install", "update"):
            prepare(root, identity)
            print("Installed:", root)
            if args.action == "update":
                return 0
            # Never remove a manually supplied source directory or unrelated files.
            (HERE / "config.json").unlink()
            print(
                "Delete the downloaded ZIP and extracted package. Ctrl+C stops reporting."
            )
        name = (root / "current").read_text()
        require(re.fullmatch("release-[a-z0-9_]+", name))
        release = root / name
        verify_directory(release)
        current = json.loads(dest.read_text(encoding="utf-8"))
        require(
            current.get("runtime_mode") == "cloud"
            and current.get("installation_id") == identity
        )
        origin_id = hashlib.sha256(current["server_url"].encode()).hexdigest()[:12]
        require(identity == f"cloud-{origin_id}-{current['expected_computer_id']}")
        require(not current.get("cloud_isolated_test"))
        command = [
            interpreter(release),
            "-I",
            "-c",
            "import sys; sys.path.insert(0,sys.argv.pop(1)); import agent; agent.main()",
            release,
            "--config",
            dest,
        ]
        return subprocess.call(command)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Stopped.")
    except FileExistsError:
        sys.exit(
            "Installation exists. Stop it before updating. Revoke before replacing a credential."
        )
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(
            "Setup stopped. Check the package, owner permissions and dependencies. "
            + type(exc).__name__
        )
