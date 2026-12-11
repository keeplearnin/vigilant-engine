"""Files the implementer proposes. The scope gate decides which paths may exist."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceFile(_Strict):
    path: str
    content: str


class ImplementationDraft(_Strict):
    summary: str
    files: list[SourceFile]
