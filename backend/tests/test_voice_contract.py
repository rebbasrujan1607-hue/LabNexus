"""Voice contract and safe validation diagnostics; no provider calls."""


def test_voice_status_advertises_contract(api):
    response = api("GET", "/api/voice/status")
    assert response.status_code == 200
    assert response.json()["contract_version"] == "voice-2"


def test_voice_validation_identifies_field_without_echoing_input(api):
    response = api("POST", "/api/voice/interpret", json={
        "text": "Explain cloud computing.", "context": {"previous_text": "x" * 1001}})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["location"] == ["context", "previous_text"]
    assert "context.previous_text" in error["message"]
    assert "x" * 50 not in response.text


def test_voice_validation_does_not_echo_unknown_keys_or_credentials(api):
    response = api("POST", "/api/voice/interpret", json={"text": "password=private-test-value"})
    assert response.status_code == 422
    assert "private-test-value" not in response.text
    response = api("POST", "/api/voice/interpret", json={"text": "Hello", "private-test-key": "private-test-value"})
    assert response.status_code == 422
    assert "private-test-key" not in response.text and "private-test-value" not in response.text
