"""Request/response models for the ``/v1/manifests`` endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from agentic_auth.schemas.agent import ManifestStatus, OverrideDecl
from agentic_auth.schemas.manifest import AgentManifest
from agentic_auth.schemas.reconciliation import DiffEntry


class ManifestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: str
    manifest: AgentManifest
    override: OverrideDecl | None = None


class ManifestSubmitted(BaseModel):
    agent: str
    version: int
    status: ManifestStatus


class ManifestCheck(BaseModel):
    """``POST /v1/manifests?dry_run=true``: what a submission would decide. Nothing stored.

    Every verdict answers 200, a ``rejected`` one included: the check ran and this is its
    result. ``version`` is always null because no version was created.
    """

    agent: str
    registered: bool
    version: None = None
    status: ManifestStatus
    discovery_ok: bool
    diff: list[DiffEntry]
    dry_run: Literal[True] = True


class ManifestRead(BaseModel):
    agent: str
    version: int
    status: ManifestStatus
    attested_by: str
    doc: dict
    created_at: datetime


class ManifestListItem(BaseModel):
    version: int
    status: ManifestStatus
    created_at: datetime
