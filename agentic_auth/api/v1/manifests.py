"""``/v1/manifests`` — submit a new version, immutable version-pinned reads."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse

from agentic_auth.api.deps import AdminDep, SessionDep
from agentic_auth.api.responses import render_outcome
from agentic_auth.api.service_deps import ManifestServiceDep, RedisDep
from agentic_auth.api.v1.agents import ADMIN_IDENTITY
from agentic_auth.errors import NotFoundError
from agentic_auth.repositories import agents as agents_repo
from agentic_auth.repositories import manifests as manifests_repo
from agentic_auth.schemas.manifest_api import ManifestCheck, ManifestCreate, ManifestRead

router = APIRouter(prefix="/v1", tags=["manifests"], dependencies=[AdminDep])


@router.post(
    "/manifests",
    responses={
        200: {"model": ManifestCheck, "description": "Dry run: the verdict, nothing stored"},
        201: {"description": "A new manifest version was stored"},
    },
)
async def submit_manifest(
    body: ManifestCreate,
    session: SessionDep,
    service: ManifestServiceDep,
    redis: RedisDep,
    dry_run: bool = Query(
        default=False,
        description=(
            "Validate and reconcile only. Stores no version and compiles nothing, and accepts "
            "an agent name that is not registered yet. Answers 200 for every verdict."
        ),
    ),
) -> Response:
    if dry_run:
        check = await service.check_manifest(
            session, agent_name=body.agent, manifest=body.manifest, override=body.override
        )
        return JSONResponse(
            status_code=200,
            content=ManifestCheck(
                agent=check.agent_name,
                registered=check.registered,
                status=check.status,
                discovery_ok=check.discovery_ok,
                diff=check.diff,
            ).model_dump(mode="json"),
        )
    outcome = await service.submit_manifest(
        session,
        redis,
        agent_name=body.agent,
        manifest=body.manifest,
        attested_by=ADMIN_IDENTITY,
        override=body.override,
    )
    return render_outcome(
        outcome,
        created_key={
            "agent": outcome.agent_name,
            "version": outcome.version,
            "status": outcome.status,
        },
    )


@router.get("/manifests/{scope}", response_model=ManifestRead)
async def read_manifest(
    scope: str,
    session: SessionDep,
    version: int | None = Query(default=None, ge=1),
) -> ManifestRead:
    agent = await agents_repo.get_by_name(session, scope)
    if agent is None:
        raise NotFoundError(f"no manifest for scope {scope!r}")

    if version is None:
        row = await manifests_repo.get_latest(session, agent.id)
    else:
        row = await manifests_repo.get_version(session, agent.id, version)
    if row is None:
        raise NotFoundError(f"no manifest for scope {scope!r} version {version}")

    return ManifestRead(
        agent=scope,
        version=row.version,
        status=row.status,
        attested_by=row.attested_by,
        doc=row.doc,
        created_at=row.created_at,
    )
