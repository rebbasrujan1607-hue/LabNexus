from base64 import b64decode
from io import BytesIO

import pytest
from PIL import Image

from app.config import Settings
from app.models import Diagnostic, Laboratory
from app.models.base import utc_now


def test_readiness_assessment_uses_required_diagnostics_and_counts(api):
    profiles = api("GET", "/api/exam-profiles?active_only=true&limit=100").json()["items"]
    labs = api("GET", "/api/labs?limit=100").json()["items"]
    profile = next(item for item in profiles if item["subject"] == "DBMS")
    lab = next(item for item in labs if item["name"] == "DBMS Laboratory")
    response = api("POST", "/api/exam-readiness/check", json={"profile_id": profile["id"], "lab_id": lab["id"]})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["summary"]["total_computers"] == 20
    assert sum(result["summary"][key] for key in ("ready_computers", "not_ready_computers", "attention_computers", "offline_computers", "unchecked_computers")) == 20
    assert result["data_scope"] == "demo_sample"
    assert result["summary"]["readiness_percentage"] == round(result["summary"]["ready_computers"] * 100 / 20, 1)
    assert all(computer["is_demo"] for computer in result["computers"])


def test_readiness_distinguishes_check_states_and_is_read_only(api, db_session):
    profiles = api("GET", "/api/exam-profiles?active_only=true&limit=100").json()["items"]
    labs = api("GET", "/api/labs?limit=100").json()["items"]
    profile = next(item for item in profiles if item["subject"] == "DBMS")
    lab = next(item for item in labs if item["name"] == "DBMS Laboratory")
    computer = api("GET", f"/api/computers?lab_id={lab['id']}&limit=1").json()["items"][0]
    timestamp = utc_now()
    for check_name, result in (("mysql_service_running", "unknown"), ("mysql_connection", "unsupported")):
        db_session.add(Diagnostic(computer_id=computer["id"], check_name=check_name, check_category="database", result=result, details="Temporary test evidence only.", data_source="sample", is_demo=True, checked_at=timestamp, received_at=timestamp))
    db_session.commit()
    before = api("GET", "/api/diagnostics?lab_id=1&limit=100").json()["total"]
    response = api("POST", "/api/exam-readiness/check", json={"profile_id": profile["id"], "lab_id": lab["id"]})
    body = response.json()
    states = {check["state"] for computer in body["computers"] for check in computer["checks"]}
    assert {"passed", "failed", "warning", "unknown", "unsupported", "stale"} <= states
    assert api("GET", "/api/diagnostics?lab_id=1&limit=100").json()["total"] == before


def test_empty_demo_laboratory_readiness_is_zero_percent(api, db_session):
    lab = Laboratory(lab_code="TEST-EMPTY-LAB", name="Empty Test Laboratory", location="Temporary", is_demo=True)
    db_session.add(lab)
    db_session.commit()
    profile = api("GET", "/api/exam-profiles?active_only=true&limit=100").json()["items"][0]
    response = api("POST", "/api/exam-readiness/check", json={"profile_id": profile["id"], "lab_id": lab.id})
    assert response.status_code == 200
    assert response.json()["summary"]["total_computers"] == 0
    assert response.json()["summary"]["readiness_percentage"] == 0
    assert response.json()["computers"] == []


def test_public_base_url_is_validated_and_normalized():
    assert Settings(_env_file=None, app_public_base_url="https://lab.example.edu/").app_public_base_url == "https://lab.example.edu"
    with pytest.raises(ValueError):
        Settings(_env_file=None, app_public_base_url="javascript:alert(1)")


def test_readiness_exposes_unknown_diagnostic_as_unchecked_not_passed(api):
    profiles = api("GET", "/api/exam-profiles?active_only=true&limit=100").json()["items"]
    labs = api("GET", "/api/labs?limit=100").json()["items"]
    profile = next(item for item in profiles if item["subject"] == "DBMS")
    lab = next(item for item in labs if item["name"] == "Programming Laboratory")
    computers = api("GET", f"/api/computers?lab_id={lab['id']}&search=PC-23&limit=100").json()["items"]
    assert len(computers) == 1
    response = api("POST", "/api/exam-readiness/check", json={"profile_id": profile["id"], "lab_id": lab["id"], "computer_ids": [computers[0]["id"]]})
    assert response.status_code == 200, response.text
    computer = response.json()["computers"][0]
    mysql_service = next(item for item in computer["checks"] if item["check_name"] == "mysql_service_running")
    assert mysql_service["state"] == "unknown"
    assert computer["readiness_status"] == "unchecked"


def test_readiness_rejects_computer_from_another_lab(api):
    profiles = api("GET", "/api/exam-profiles?active_only=true&limit=100").json()["items"]
    labs = api("GET", "/api/labs?limit=100").json()["items"]
    profile = profiles[0]
    first, second = labs[:2]
    computer = api("GET", f"/api/computers?lab_id={second['id']}&limit=1").json()["items"][0]
    response = api("POST", "/api/exam-readiness/check", json={"profile_id": profile["id"], "lab_id": first["id"], "computer_ids": [computer["id"]]})
    assert response.status_code == 404


def test_analytics_aggregates_persisted_demo_records(api):
    response = api("GET", "/api/analytics?period=all")
    assert response.status_code == 200, response.text
    report = response.json()
    faults = api("GET", "/api/faults?limit=100").json()
    assert report["is_demo"] is True
    assert report["data_scope"] == "demo"
    assert report["faults"]["total_reported_in_period"] == faults["total"]
    assert report["repairs"]["attempts_created_in_period"] == sum(report["repairs"]["status_distribution"].values())
    assert report["repairs"]["verification_rate_denominator"].startswith("repair attempts created")


def test_analytics_supports_lab_and_period_filters(api):
    labs = api("GET", "/api/labs?limit=100").json()["items"]
    response = api("GET", f"/api/analytics?period=30d&lab_id={labs[0]['id']}")
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["date_range"]["start_date"] and report["date_range"]["end_date"]
    assert len(report["faults"]["laboratories"]) <= 1


def test_analytics_rejects_invalid_date_range(api):
    response = api("GET", "/api/analytics?start_date=2026-11-20&end_date=2026-11-01")
    assert response.status_code == 422


def test_qr_endpoint_generates_real_image_with_expected_destination(api, monkeypatch):
    computers = api("GET", "/api/computers?limit=1").json()["items"]
    try:
        import qrcode
    except ImportError:
        qrcode = None
    payloads = []
    if qrcode:
        original_add_data = qrcode.QRCode.add_data

        def capture_payload(instance, value, *args, **kwargs):
            payloads.append(value)
            return original_add_data(instance, value, *args, **kwargs)

        monkeypatch.setattr(qrcode.QRCode, "add_data", capture_payload)
    response = api("GET", f"/api/computers/{computers[0]['id']}/qr-code")
    if response.status_code == 503:
        assert response.json()["error"]["code"] == "qr_dependency_unavailable"
    else:
        assert response.status_code == 200
        body = response.json()
        expected_url = f"http://localhost:5173/computers/{computers[0]['id']}"
        assert body["destination_url"] == expected_url
        assert body["is_demo"] is True
        png = b64decode(body["qr_code_data_url"].removeprefix("data:image/png;base64,"))
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        image = Image.open(BytesIO(png))
        image.verify()
        assert image.width >= 100 and image.height >= 100
        if qrcode:
            assert payloads == [expected_url]
