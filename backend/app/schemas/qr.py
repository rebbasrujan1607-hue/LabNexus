from typing import Literal

from pydantic import AnyHttpUrl, Field

from app.schemas.common import APIModel


class ComputerQrCode(APIModel):
    computer_id: int
    pc_code: str
    laboratory: str
    destination_url: AnyHttpUrl
    qr_code_data_url: str = Field(max_length=300_000, pattern=r"^data:image/png;base64,")
    is_demo: Literal[True]
