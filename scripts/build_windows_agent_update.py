"""Build a code-only update archive. Never include enrollment or configuration files."""

import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "agent.py", "advanced.py", "windows_activity.py", "application_icons.py", "client.py",
    "checks.py", "config.py", "requirements.txt", "windows/Find-LabNexusProcess.ps1",
    "windows/Start-LabNexus.ps1", "windows/Stop-LabNexus.ps1", "windows/Status-LabNexus.ps1",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New ZIP path; existing files are never overwritten")
    output = parser.parse_args().output
    entries = []
    root = (ROOT / "lab-agent").resolve()
    for name in FILES:
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"Invalid update file: {name}")
        entries.append(("lab-agent/" + name, path.read_bytes()))
    manifest = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name, data in entries)
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", compression=ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
        archive.writestr("SHA256SUMS.txt", manifest)
    print(f"Created {output} ({len(entries)} code files; no credentials or configuration).")


if __name__ == "__main__":
    main()
