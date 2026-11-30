from typing import Literal

from app.schemas.common import APIModel


class UserRead(APIModel):
    id: int
    name: str
    role: Literal["admin", "faculty", "lab_assistant"]
    is_active: bool
    is_demo: bool
