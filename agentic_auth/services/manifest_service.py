"""Orchestrates validate → reconcile → persist → compile in one transaction."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from agentic_auth.errors import ManifestValidationError, NotFoundError
from agentic_auth.repositories import agents as agents_repo
from agentic_auth.repositories import compiled_policies as policies_repo
from agentic_auth.repositories import manifests as manifests_repo
from agentic_auth.repositories import reconciliation_reports as reports_repo
from agentic_auth.schemas.agent import OverrideDecl
from agentic_auth.schemas.manifest import AgentManifest
from agentic_auth.services import catalog_service
from agentic_auth.services.dag_compiler import DagCompiler
from agentic_auth.services.discovery import DiscoveryClient
from agentic_auth.services.reconciler import ReconcileOutcome, ReconcilerService


@dataclass
class ProcessOutcome:
    agent_id: uuid.UUID
    agent_name: str
    # Phase 5: None when an agent was registered with no manifest — a first-time agent
    # awaiting a sandbox run. It has no version, so nothing compiles for it.
    version: int | None
    status: str | None  # reconciled | needs_review | rejected | None
    discovery_ok: bool
    diff: list[dict]
    http_status: int  # 201 | 409 | 422


@dataclass
class CheckOutcome:
    """A manifest checked as if it were submitted, with nothing stored (``dry_run``)."""

    agent_name: str
    registered: bool  # whether an agent with this name exists yet
    status: str  # reconciled | needs_review | rejected: what a submission would record
    discovery_ok: bool
    diff: list[dict]


class ManifestService:
    def __init__(
        self,
        *,
        discovery: DiscoveryClient,
        reconciler: ReconcilerService | None = None,
        compiler: DagCompiler | None = None,
    ) -> None:
        self._discovery = discovery
        self._reconciler = reconciler or ReconcilerService()
        self._compiler = compiler or DagCompiler()

    async def register_agent(
        self,
        session: AsyncSession,
        redis: Redis,
        *,
        name: str,
        manifest: AgentManifest | None,
        attested_by: str,
        override: OverrideDecl | None,
    ) -> ProcessOutcome:
        if manifest is None:
            # Phase 5 cold start: an agent that exists and declares nothing. It has no
            # manifest version, so nothing compiles for it, so no session can pin it and
            # it can authorize nothing — it is a name to hang an observation run on
            # until a human ratifies a proposal (FR-5, FR-036).
            agent = await agents_repo.create(session, name)
            return ProcessOutcome(
                agent_id=agent.id,
                agent_name=name,
                version=None,
                status=None,
                discovery_ok=True,
                diff=[],
                http_status=201,
            )
        if manifest.metadata.agent != name:
            raise ManifestValidationError(
                "metadata.agent must match the registered agent name",
                {"fields": [{"loc": ["manifest", "metadata", "agent"], "msg": "name mismatch"}]},
            )
        agent = await agents_repo.create(session, name)
        return await self._process(session, redis, agent.id, name, manifest, attested_by, override)

    async def submit_manifest(
        self,
        session: AsyncSession,
        redis: Redis,
        *,
        agent_name: str,
        manifest: AgentManifest,
        attested_by: str,
        override: OverrideDecl | None,
    ) -> ProcessOutcome:
        agent = await agents_repo.get_by_name(session, agent_name)
        if agent is None:
            raise NotFoundError(f"agent {agent_name!r} is not registered")
        if manifest.metadata.agent != agent_name:
            raise ManifestValidationError(
                "manifest.metadata.agent must match the target agent",
                {"fields": [{"loc": ["manifest", "metadata", "agent"], "msg": "name mismatch"}]},
            )
        return await self._process(
            session, redis, agent.id, agent_name, manifest, attested_by, override
        )

    async def check_manifest(
        self,
        session: AsyncSession,
        *,
        agent_name: str,
        manifest: AgentManifest,
        override: OverrideDecl | None,
    ) -> CheckOutcome:
        """What ``submit_manifest`` would decide, without storing or compiling anything.

        Runs the same validation and the same discovery and reconciliation. The name need
        not be registered yet, so a first manifest can be checked before its agent exists.
        """
        if manifest.metadata.agent != agent_name:
            raise ManifestValidationError(
                "manifest.metadata.agent must match the target agent",
                {"fields": [{"loc": ["manifest", "metadata", "agent"], "msg": "name mismatch"}]},
            )
        _ensure_create_form(manifest)
        outcome, status, _ = await self._verdict(manifest, override)
        agent = await agents_repo.get_by_name(session, agent_name)
        return CheckOutcome(
            agent_name=agent_name,
            registered=agent is not None,
            status=status,
            discovery_ok=outcome.discovery_ok,
            diff=[d.model_dump(mode="json") for d in outcome.diff],
        )

    async def _verdict(
        self, manifest: AgentManifest, override: OverrideDecl | None
    ) -> tuple[ReconcileOutcome, str, str | None]:
        """Discover, reconcile, and apply an override: ``(outcome, status, override_reason)``."""
        discovered = await self._discovery.discover(self._reconciler.authorities(manifest))
        outcome = self._reconciler.reconcile(manifest, discovered)
        if outcome.status == "needs_review" and override is not None:
            return outcome, "reconciled", override.validated_reason()
        return outcome, outcome.status, None

    async def _process(
        self,
        session: AsyncSession,
        redis: Redis,
        agent_id: uuid.UUID,
        agent_name: str,
        manifest: AgentManifest,
        attested_by: str,
        override: OverrideDecl | None,
    ) -> ProcessOutcome:
        _ensure_create_form(manifest)
        outcome, status, override_reason = await self._verdict(manifest, override)
        http_status = {"rejected": 422, "needs_review": 409}.get(status, 201)

        manifest_row = await manifests_repo.append_version(
            session,
            agent_id=agent_id,
            doc=manifest.canonical_doc(),
            status=status,
            attested_by=attested_by,
            override_reason=override_reason,
        )
        await reports_repo.create(
            session,
            manifest_id=manifest_row.id,
            diff=[d.model_dump(mode="json") for d in outcome.diff],
            discovery_ok=outcome.discovery_ok,
        )

        if status == "reconciled":
            await self._recompile(session, redis, agent_name)

        return ProcessOutcome(
            agent_id=agent_id,
            agent_name=agent_name,
            version=manifest_row.version,
            status=status,
            discovery_ok=outcome.discovery_ok,
            diff=[d.model_dump(mode="json") for d in outcome.diff],
            http_status=http_status,
        )

    async def _recompile(self, session: AsyncSession, redis: Redis, changed_agent: str) -> None:
        reconciled = await manifests_repo.all_reconciled(session)
        manifests = {
            m.doc["metadata"]["agent"]: AgentManifest.model_validate(m.doc) for m in reconciled
        }
        manifest_id_by_agent = {m.doc["metadata"]["agent"]: m.id for m in reconciled}
        compiled = self._compiler.compile(manifests)  # raises DagCycleError -> route rollback

        for scope, cs in compiled.items():
            if changed_agent not in cs.source_agents:
                continue
            source_ids = [
                manifest_id_by_agent[a] for a in cs.source_agents if a in manifest_id_by_agent
            ]
            row = await policies_repo.append_version(
                session, scope=scope, dag=cs.to_dag(), source_manifest_ids=source_ids
            )
            await catalog_service.warm(redis, scope, row.version, row.dag)


def _ensure_create_form(manifest: AgentManifest) -> None:
    try:
        manifest.ensure_create_form()
    except ValueError as exc:
        raise ManifestValidationError(
            str(exc),
            {"fields": [{"loc": ["manifest", "metadata", "version"], "msg": str(exc)}]},
        ) from exc
