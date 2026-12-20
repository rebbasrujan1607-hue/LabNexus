"""Validate and associate optional device artwork; never read device paths."""

import base64
import binascii
from hashlib import sha256
from io import BytesIO
import struct

from fastapi import HTTPException
from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import ComputerIcon, MonitoringIcon

MAX_PNG_BYTES = 32768
MAX_DEVICE_ICONS = 600


def validate_icon(digest: str, encoded: str) -> bytes:
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > MAX_PNG_BYTES or sha256(raw).hexdigest() != digest:
            raise ValueError
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError
        # Only image data is accepted. Reject text, profiles and animation metadata.
        pos, types = 8, []
        while pos < len(raw):
            if pos + 12 > len(raw):
                raise ValueError
            size = struct.unpack_from(">I", raw, pos)[0]
            kind = raw[pos + 4:pos + 8]
            if kind not in {b"IHDR", b"IDAT", b"IEND"} or pos + 12 + size > len(raw):
                raise ValueError
            types.append(kind)
            pos += size + 12
        if not types or types[0] != b"IHDR" or types[-1] != b"IEND" or types.count(b"IHDR") != 1 or types.count(b"IEND") != 1:
            raise ValueError
        with Image.open(BytesIO(raw)) as image:
            if image.format != "PNG" or image.size != (64, 64) or image.mode not in {"RGB", "RGBA"}:
                raise ValueError
            image.verify()
        with Image.open(BytesIO(raw)) as image:
            image.load()
        return raw
    except (ValueError, OSError, SyntaxError, binascii.Error, struct.error, Image.DecompressionBombError):
        raise HTTPException(422, {"code": "invalid_icon", "message": "Icon must be a valid, metadata-free 64×64 PNG matching its hash."}) from None


def owned_hashes(db, computer_id, hashes):
    if not hashes:
        return set()
    return set(db.scalars(select(ComputerIcon.sha256).where(
        ComputerIcon.computer_id == computer_id, ComputerIcon.sha256.in_(set(hashes)))))


def save_icons(db, computer_id, icons):
    validated = [(item.sha256, validate_icon(item.sha256, item.png_base64)) for item in icons]
    existing = owned_hashes(db, computer_id, [digest for digest, _ in validated])
    count = len(set(db.scalars(select(ComputerIcon.sha256).where(ComputerIcon.computer_id == computer_id))))
    if count + len({digest for digest, _ in validated} - existing) > MAX_DEVICE_ICONS:
        raise HTTPException(409, {"code": "icon_limit", "message": "Device icon cache limit reached."})
    for digest, raw in validated:
        if db.get(MonitoringIcon, digest) is None:
            try:
                with db.begin_nested():
                    db.add(MonitoringIcon(sha256=digest, png=raw))
                    db.flush()
            except IntegrityError:
                pass  # Another device uploaded the same content.
        if digest not in existing:
            try:
                with db.begin_nested():
                    db.add(ComputerIcon(computer_id=computer_id, sha256=digest))
                    db.flush()
            except IntegrityError:
                pass
            existing.add(digest)
