"""``POST /v1/manifests?dry_run=true``: the verdict a submission would get, with nothing stored."""

from __future__ import annotations

from copy import deepcopy

import httpx
import pytest
from sqlalchemy import func, select

from agentic_auth.models.agent import Agent
from agentic_auth.models.compiled_policy import CompiledPolicy
from agentic_auth.models.manifest import Manifest
from agentic_auth.models.reconciliation_report import ReconciliationReport
from agentic_auth.sdk import AgenticAuthClient, ControlPlaneRejected
from tests.fixtures.manifests import base_manifest, discovery_down_manifest, overbroad_manifest

DRY = "/v1/manifests?dry_run=true"


async def _counts(db) -> dict[str, int]:
    out = {}
    for name, model in (
        ("agents", Agent),
        ("manifests", Manifest),
        ("reports", ReconciliationReport),
        ("policies", CompiledPolicy),
    ):
        out[name] = (await db.execute(select(func.count()).select_from(model))).scalar_one()
    return out


async def _check(client, headers, agent, manifest, **extra):
    return await client.post(
        DRY, json={"agent": agent, "manifest": manifest, **extra}, headers=headers
    )


@pytest.fixture
async def registered(client: httpx.AsyncClient, admin_headers) -> dict:
    doc = base_manifest()
    r = await client.post(
        "/v1/agents", json={"name": "kb-search-agent", "manifest": doc}, headers=admin_headers
    )
    assert r.status_code == 201, r.text
    return doc


async def test_clean_draft_is_reconciled_and_nothing_is_stored(
    client, admin_headers, registered, db_session
) -> None:
    before = await _counts(db_session)
    draft = deepcopy(registered)
    draft["spec"]["hop_budget"] = 3
    r = await _check(client, admin_headers, "kb-search-agent", draft)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {
        "agent": "kb-search-agent",
        "registered": True,
        "version": None,
        "status": "reconciled",
        "discovery_ok": True,
        "diff": body["diff"],
        "dry_run": True,
    }
    assert await _counts(db_session) == before
    latest = (await client.get("/v1/manifests/kb-search-agent", headers=admin_headers)).json()
    assert latest["version"] == 1 and latest["doc"]["spec"]["hop_budget"] != 3


async def test_rejected_draft_answers_200_with_the_actionable_diff(
    client, admin_headers, registered, db_session
) -> None:
    before = await _counts(db_session)
    r = await _check(client, admin_headers, "kb-search-agent", overbroad_manifest())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "rejected" and body["version"] is None
    offending = [d for d in body["diff"] if d["code"] == "DECLARED_EXCEEDS_DISCOVERED"]
    assert offending and offending[0]["tool_ref"] == "mcp://accounts.internal/read_account"
    assert all(d["remedy"] for d in body["diff"])
    # A real submission of the same document records a rejected version; the check doesn't.
    assert await _counts(db_session) == before


async def test_needs_review_and_override_match_what_a_submission_would_do(
    client, admin_headers
) -> None:
    doc = discovery_down_manifest()
    r = await _check(client, admin_headers, "down-agent", doc)
    assert r.json()["status"] == "needs_review" and r.json()["discovery_ok"] is False
    r = await _check(client, admin_headers, "down-agent", doc, override={"reason": "confirmed"})
    assert r.status_code == 200 and r.json()["status"] == "reconciled"


async def test_an_unregistered_agent_can_be_checked_and_is_not_created(
    client, admin_headers, db_session
) -> None:
    r = await _check(client, admin_headers, "kb-search-agent", base_manifest())
    assert r.status_code == 200, r.text
    assert r.json()["registered"] is False and r.json()["status"] == "reconciled"
    assert (await _counts(db_session))["agents"] == 0


async def test_dry_run_verdict_equals_the_real_submission(
    client, admin_headers, registered
) -> None:
    for doc in (overbroad_manifest(), deepcopy(registered)):
        check = (await _check(client, admin_headers, "kb-search-agent", doc)).json()
        real = await client.post(
            "/v1/manifests",
            json={"agent": "kb-search-agent", "manifest": doc},
            headers=admin_headers,
        )
        real_status = real.json()["status"] if real.status_code == 201 else "rejected"
        assert check["status"] == real_status
        if real.status_code == 422:
            assert check["diff"] == real.json()["error"]["details"]["diff"]


@pytest.mark.parametrize(
    ("mutate", "loc"),
    [
        (lambda d: d["spec"].update(hop_budget=99), "hop_budget"),
        (lambda d: d["metadata"].update(version=4), "version"),
        (lambda d: d["metadata"].update(agent="someone-else"), "agent"),
    ],
    ids=["schema", "client-set version", "name mismatch"],
)
async def test_an_invalid_document_is_still_422(client, admin_headers, mutate, loc) -> None:
    doc = base_manifest()
    mutate(doc)
    r = await _check(client, admin_headers, "kb-search-agent", doc)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert any(f["loc"][-1] == loc for f in err["details"]["fields"])


async def test_dry_run_false_still_stores(client, admin_headers, registered) -> None:
    r = await client.post(
        "/v1/manifests?dry_run=false",
        json={"agent": "kb-search-agent", "manifest": registered},
        headers=admin_headers,
    )
    assert r.status_code == 201 and r.json()["version"] == 2


async def test_needs_the_admin_token(client, flags) -> None:
    r = await client.post(DRY, json={"agent": "kb-search-agent", "manifest": base_manifest()})
    assert r.status_code == 401
    flags(audit_read_token="reader-token")
    r = await client.post(
        DRY,
        json={"agent": "kb-search-agent", "manifest": base_manifest()},
        headers={"Authorization": "Bearer reader-token"},
    )
    assert r.status_code in (401, 403)


async def test_sdk_check_manifest(client, registered) -> None:
    from tests.conftest import ADMIN_TOKEN

    sdk = AgenticAuthClient(base_url="http://test", admin_token=ADMIN_TOKEN, client=client)
    ok = await sdk.admin.check_manifest("kb-search-agent", registered)
    assert ok.accepted and ok.registered and ok.status == "reconciled"
    bad = await sdk.admin.check_manifest("kb-search-agent", overbroad_manifest())
    assert not bad.accepted and bad.status == "rejected" and bad.diff
    invalid = deepcopy(registered)
    invalid["spec"]["hop_budget"] = 99
    with pytest.raises(ControlPlaneRejected):
        await sdk.admin.check_manifest("kb-search-agent", invalid)
