"""Small HTTP Basic Authentication helpers for the access-protected cloud preview."""

import base64
import binascii
import hmac


def basic_credentials_match(
    authorization: str | None,
    expected_username: str,
    expected_password: str,
) -> bool:
    if not authorization:
        return False
    scheme, separator, encoded = authorization.partition(" ")
    if not separator or scheme.lower() != "basic" or not encoded:
        return False
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    username, separator, password = decoded.partition(":")
    if not separator:
        return False
    username_matches = hmac.compare_digest(username.encode("utf-8"), expected_username.encode("utf-8"))
    password_matches = hmac.compare_digest(password.encode("utf-8"), expected_password.encode("utf-8"))
    return username_matches and password_matches
