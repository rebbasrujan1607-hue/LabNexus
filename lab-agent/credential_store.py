"""Protect cloud credentials at rest. Windows uses the current user's DPAPI."""
import base64
import os
from pathlib import Path
import stat


def require_private_cloud_config(path):
    path = Path(path).expanduser()
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError("Use an existing private cloud agent configuration.")
    if os.name != "nt":
        for item in (path, path.parent):
            info = item.stat()
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise ValueError("Cloud config and its directory must be owner-only (0600/0700).")
    else:
        # Read ACLs using a fixed local PowerShell query, no remotely provided
        # command or sensitive arguments. Fail closed on any unexpected grant.
        import subprocess
        script = r"""
$ErrorActionPreference = 'Stop'
$Sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$Path = $env:LABNEXUS_PRIVATE_CONFIG_PATH
foreach ($File in @($Path, (Split-Path -Parent $Path))) {
  $Acl = Get-Acl -LiteralPath $File
  $Owner = $Acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
  if ($Owner -ne $Sid) { exit 1 }
  foreach ($Rule in $Acl.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])) {
    if ($Rule.AccessControlType -eq 'Allow' -and $Rule.IdentityReference.Value -ne $Sid) { exit 1 }
  }
}
exit 0
"""
        try:
            checked = subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", script],
                env={**os.environ, "LABNEXUS_PRIVATE_CONFIG_PATH": str(path.resolve())},
                capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("Could not verify private Windows agent permissions.") from None
        if checked.returncode:
            raise ValueError("Cloud configuration must be accessible only to the enrolling Windows user.")


def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    source = ctypes.create_string_buffer(data)
    blob = Blob(len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    method = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    method.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    method.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not method(ctypes.byref(blob), None, None, None, None, 1, ctypes.byref(output)):
        raise ValueError("Windows could not protect or unlock the device credential.")
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel.LocalFree(ctypes.cast(output.pbData, ctypes.c_void_p))


def save_cloud_token(values, token):
    values.pop("agent_token", None)
    values.pop("agent_token_protected", None)
    if os.name == "nt":
        values["agent_token_protected"] = base64.b64encode(_dpapi(token.encode(), True)).decode("ascii")
    else:
        values["agent_token"] = token


def load_cloud_token(values):
    if os.name == "nt":
        if values.get("agent_token"):
            raise ValueError("Plaintext Windows cloud device credentials are not accepted.")
        protected = values.pop("agent_token_protected", None)
        if protected:
            values["agent_token"] = _dpapi(base64.b64decode(protected, validate=True), False).decode()
    elif "agent_token_protected" in values:
        raise ValueError("Credential is bound to its original Windows user.")
