from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class GenerateIn(BaseModel):
    handle: str = Field(min_length=1, max_length=300)


class ImportIn(BaseModel):
    cid: str = Field(min_length=5, max_length=50)
    handle: str | None = Field(default=None, max_length=120)
    metrics: dict[str, int] = Field(default_factory=dict)
    consent: bool = False


class EventIn(BaseModel):
    cid: str | None = Field(default=None, max_length=50)
    handle: str | None = Field(default=None, max_length=120)
    success: bool = True
    metrics: list[str] = Field(default_factory=list, max_length=20)
    missing: list[str] = Field(default_factory=list, max_length=20)
    error_code: str | None = Field(default=None, max_length=60)


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=300)


class SettingsIn(BaseModel):
    values: dict[str, Any]


class RecapsQuery(BaseModel):
    q: str = ""
    status: str = ""
    csv: str = ""
    visibility: str = ""
    date_from: str = ""
    date_to: str = ""
    sort: str = "created_at"
    order: str = "desc"
    page: int = 1
    per_page: int = 25


class DeleteRecapsIn(BaseModel):
    cids: list[str] = Field(default_factory=list, max_length=100)
    confirm: bool = False
