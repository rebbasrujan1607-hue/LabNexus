"""Shared API schema conventions."""

from typing import Generic, TypeVar
import re

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")
INLINE_CREDENTIAL_PATTERN = re.compile(r"\b(password|passwd|pwd|token|secret|api[_ -]?key)\s*[:=]\s*\S+", re.IGNORECASE)


def reject_inline_credentials(value: str | None) -> str | None:
    """Reject obvious credential assignments before they can be persisted."""
    if value is not None and INLINE_CREDENTIAL_PATTERN.search(value):
        raise ValueError("Remove passwords, tokens, and credentials before submitting this field.")
    return value


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class PageResponse(APIModel, Generic[T]):
    items: list[T]
    total: int
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
