from io import BytesIO
import json
import subprocess
from zipfile import ZipFile

import pytest

from app.services.agent_setup import build_agent_setup_package


@pytest.mark.parametrize(
    "system,entry",
    [
        ("Windows", "Install-LabNexus.ps1"),
        ("macOS", "install-macos.command"),
        ("Linux", "install-linux.sh"),
    ],
)
def test_owner_package_only_includes_selected_cloud_launcher(system, entry):
    data = build_agent_setup_package(
        pc_code="TEST-10",
        display_name="Test",
        operating_system=system,
        enrollment_token="t" * 43,
        server_url="https://pilot.example.org",
        ca_certificate_path=None,
        check_interval_seconds=60,
        cloud=True,
        computer_id=19,
    )
    with ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        assert [n for n in z.namelist() if n.endswith((".ps1", ".command", ".sh"))] == [
            entry
        ]
        assert b"cloud_setup.py" in z.read(entry)
        assert b"Set-Acl" not in z.read("cloud_setup.py")
        assert b"CreateDirectoryW" in z.read("cloud_setup.py")
        assert b"CommandLine" not in z.read("cloud_setup.py")
        if system != "Windows":
            subprocess.run(["sh", "-n"], input=z.read(entry), check=True)
        config = json.loads(z.read("config.json"))
        assert (
            not config["extended_monitoring_enabled"]
            and not config["application_icons_enabled"]
        )
        assert config["installation_id"].endswith("-19")
        assert b"15 minutes" in z.read("README-INSTALL.txt")
