"""Tenant signing keys, tenant limits and guardrails on the Management clients.

The payloads follow the Management API reference pages "Tenant Signing Keys" and
"Guardrails".
"""

from __future__ import annotations

import inspect
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx
import pytest
from pydantic import ValidationError

from foxnose_sdk.auth import SimpleKeyAuth
from foxnose_sdk.config import FoxnoseConfig, RetryConfig
from foxnose_sdk.errors import FoxnoseTransportError
from foxnose_sdk.http import HttpTransport
from foxnose_sdk.management.client import AsyncManagementClient, ManagementClient
from foxnose_sdk.management.models import (
    GuardrailsBatchResult,
    GuardrailsCatalog,
    GuardrailsPolicy,
    GuardrailsPolicyBody,
    GuardrailsReviewQueue,
    GuardrailsUsage,
    HeldRevisionDecision,
    HeldRevisionList,
    MarkReviewedResult,
    ResourceGuardrailsSummary,
    ResourceSummary,
    RevisionGuardrails,
    RevisionGuardrailsSummary,
    RevisionSummary,
    TenantLimits,
    TenantSigningKey,
    TenantSigningKeyCreated,
    TenantSigningKeyList,
    TenantTokenRevocation,
)

ENV = "7c9h4pwu"
KID = "tsk_Q7m2xPz9aLwK"
COL = "a8Lq3vNm2xKp"
RES = "refund-4821"
REV = "c47a1e"
TSK = f"/v1/{ENV}/tenant-signing-keys"
COL_ROOT = f"/v1/{ENV}/collections/{COL}"
REV_ROOT = f"{COL_ROOT}/resources/{RES}/revisions/{REV}/guardrails"
PRIVATE = "MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgSECRETSECRETSECRET"

KEY = {
    "kid": KID,
    "status": "active",
    "parent_key": "dw2qC5qRwxuZ",
    "public_key": "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE",
    "anchor_collections": [COL],
    "collections": [COL, "h2Vd9kMs5pXe"],
    "shared_read": ["r4Tn7wQe1zBc"],
    "apis": {"support": ["read"]},
    "max_ttl_seconds": 900,
    "max_anchors": 1,
    "limits": None,
    "oauth": None,
    "oauth_state": "none",
    "not_before": None,
    "revocation_generation": 0,
    "description": "Support portal",
    "created_at": "2026-11-29T10:00:00Z",
    "revoked_at": None,
    "revoked_by": None,
    "last_used_at": None,
}
PAGE = {"count": 1, "next": None, "previous": None}
REVOCATION = {
    "kind": "sub",
    "value_hash": "9f2c",
    "before": "2026-11-29T10:01:00Z",
    "created_at": "2026-11-29T10:00:00Z",
    "expires_at": "2026-11-29T10:16:00Z",
    "revocation_generation": 1,
}
LIMITS = {
    "rpm_per_subject": 300,
    "rpm_per_anchor": None,
    "uploads_per_subject_per_hour": None,
    "defaults": {
        "rpm_per_subject": 600,
        "rpm_per_anchor": 1200,
        "uploads_per_subject_per_hour": 100,
    },
    "ceilings": {
        "rpm_per_subject": 6000,
        "rpm_per_anchor": 12000,
        "uploads_per_subject_per_hour": 1000,
    },
}
POLICY = {
    "version": 3,
    "body": {
        "mode": "screened",
        "overrides": {"prompt_attack": "block"},
        "trusted_keys": ["kq3VtB8xLm2P"],
        "acknowledge_agent_trust": True,
        "link_allowlist": ["example.com"],
        "hold": True,
        "suspicious_action": "deliver",
        "screen": "untrusted",
        "max_screened_chars": 50000,
    },
    "config_hash": "ab12",
    "created_at": "2026-11-09T14:00:00Z",
    "delivered_by": [
        {"api_key": "k1", "name": "Support", "trust_delivery": "metadata"}
    ],
}
FINDING = {
    "kind": "prompt_attack",
    "sub_kind": None,
    "severity": "suspicious",
    "path": "/body",
    "detector": "screen",
    "detail": {"confidence": "high"},
    "policy_version": 3,
    "created_at": "2026-11-09T14:00:00Z",
    "title": "Prompt attack",
    "field_label": "Body",
    "summary": "Text that tries to override a model's instructions.",
}
HELD = {
    "resource_key": RES,
    "revision_key": REV,
    "number": 2,
    "state": "done",
    "review_state": "none",
    "verdict": "suspicious",
    "reasons": ["prompt_attack"],
    "reviewed_by": None,
    "reviewed_at": None,
    "review_reason": "",
    "release_policy": "policy",
    "created_at": "2026-11-09T14:00:00Z",
    "writer": {"writer_type": "mcp_agent", "surface": "mcp", "principal_key": "kq3"},
    "tainted": [
        {
            "path": "/body",
            "field_label": "Body",
            "writer_type": "mcp_agent",
            "revision_number": 2,
            "carried": False,
            "cause": "writer",
        }
    ],
    "findings": [FINDING],
    "why": [{"code": "suspicious", "text": "A finding is suspicious."}],
}
UNTRUSTED_FIELD = {
    "path": "/body",
    "field_label": "Body",
    "writer_type": "mcp_agent",
    "cause": "writer",
    "reviewed": False,
    "principal_key": None,
}
RECORD_SUMMARY = {
    "untrusted": True,
    "needs_review": True,
    "verdict": None,
    "held": False,
    "untrusted_fields": [UNTRUSTED_FIELD],
}
USAGE = {
    "backlog": {
        "candidates": 12,
        "max_candidates": 10000,
        "bytes": 48213,
        "max_bytes": 1073741824,
    },
    "screening_budget": {
        "available": True,
        "hour_ends_at": "2026-11-09T15:00:00+00:00",
        "principals": [
            {
                "principal_key": "kq3",
                "writer_type": "flux_key",
                "trusted": False,
                "used_chars": 410000,
                "limit": 2000000,
                "variants": [
                    {"writer_type": "flux_key", "trusted": False, "chars": 410000}
                ],
            }
        ],
        "principals_total": 1,
    },
}
TEAM_VIEW = {
    "review": {
        "state": "done",
        "review_state": "none",
        "verdict": "suspicious",
        "reviewed_by": None,
        "reviewed_at": None,
        "reason": "",
        "release_policy": "policy",
    },
    "provenance": {
        "writers": [],
        "writers_truncated": 0,
        "declared_fields": [],
        "origins": {},
        "tainted_paths": ["/body"],
    },
    "findings": [FINDING],
    "why": HELD["why"],
    "untrusted_fields": [UNTRUSTED_FIELD],
    "needs_review": True,
}

Handler = Callable[[httpx.Request], httpx.Response]


def management_client(handler: Handler, *, is_async: bool, attempts: int = 2):
    client_cls = AsyncManagementClient if is_async else ManagementClient
    client = client_cls(
        base_url="https://api.example.com",
        environment_key=ENV,
        auth=SimpleKeyAuth("pub", "secret"),
    )
    http_client = (httpx.AsyncClient if is_async else httpx.Client)(
        base_url="https://api.example.com", transport=httpx.MockTransport(handler)
    )
    client._transport = HttpTransport(
        config=FoxnoseConfig(base_url="https://api.example.com"),
        auth=SimpleKeyAuth("pub", "secret"),
        retry_config=RetryConfig(attempts=attempts, backoff_factor=0),
        **{"async_client" if is_async else "sync_client": http_client},
    )
    return client


async def run(call: Callable[[Any], Any], client: Any) -> Any:
    result = call(client)
    return await result if inspect.isawaitable(result) else result


both = pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])

CALLS = [
    pytest.param(
        lambda c: c.list_tenant_signing_keys(
            parent_key="dw2qC5qRwxuZ", params={"limit": 5}
        ),
        "GET",
        f"{TSK}/",
        {"parent_key": "dw2qC5qRwxuZ", "limit": "5"},
        None,
        200,
        {**PAGE, "results": [KEY]},
        TenantSigningKeyList,
        id="list-keys",
    ),
    pytest.param(
        lambda c: c.create_tenant_signing_key(
            parent_key="dw2qC5qRwxuZ",
            anchor_collections=[COL],
            apis={"support": ["read"]},
            generate=True,
            shared_read=["r4Tn7wQe1zBc"],
            max_ttl_seconds=900,
            description="Support portal",
        ),
        "POST",
        f"{TSK}/",
        {},
        {
            "parent_key": "dw2qC5qRwxuZ",
            "anchor_collections": [COL],
            "apis": {"support": ["read"]},
            "generate": True,
            "shared_read": ["r4Tn7wQe1zBc"],
            "max_ttl_seconds": 900,
            "description": "Support portal",
        },
        201,
        {**KEY, "private_key": PRIVATE},
        TenantSigningKeyCreated,
        id="create-key-generate",
    ),
    pytest.param(
        lambda c: c.create_tenant_signing_key(
            parent_key="dw2qC5qRwxuZ",
            anchor_collections=[COL],
            apis={"support": ["read"]},
            public_key="MFkw",
            collections=[COL],
            max_anchors=2,
            limits={"rpm_per_subject": 100},
        ),
        "POST",
        f"{TSK}/",
        {},
        {
            "parent_key": "dw2qC5qRwxuZ",
            "anchor_collections": [COL],
            "apis": {"support": ["read"]},
            "public_key": "MFkw",
            "collections": [COL],
            "max_anchors": 2,
            "limits": {"rpm_per_subject": 100},
        },
        201,
        KEY,
        TenantSigningKeyCreated,
        id="create-key-public",
    ),
    pytest.param(
        lambda c: c.get_tenant_signing_key(KID),
        "GET",
        f"{TSK}/{KID}/",
        {},
        None,
        200,
        KEY,
        TenantSigningKey,
        id="get-key",
    ),
    pytest.param(
        lambda c: c.update_tenant_signing_key(KID, not_before="now"),
        "PATCH",
        f"{TSK}/{KID}/",
        {},
        {"not_before": "now"},
        200,
        KEY,
        TenantSigningKey,
        id="patch-now",
    ),
    pytest.param(
        lambda c: c.update_tenant_signing_key(KID, limits=None, description="x"),
        "PATCH",
        f"{TSK}/{KID}/",
        {},
        {"limits": None, "description": "x"},
        200,
        KEY,
        TenantSigningKey,
        id="patch-clear-limits",
    ),
    pytest.param(
        lambda c: c.update_tenant_signing_key(
            KID, not_before=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        ),
        "PATCH",
        f"{TSK}/{KID}/",
        {},
        {"not_before": "2026-12-01T10:00:00+00:00"},
        200,
        KEY,
        TenantSigningKey,
        id="patch-datetime",
    ),
    pytest.param(
        lambda c: c.add_tenant_token_revocation(KID, sub="user-4821"),
        "POST",
        f"{TSK}/{KID}/revocations/",
        {},
        {"sub": "user-4821"},
        201,
        REVOCATION,
        TenantTokenRevocation,
        id="revoke-sub",
    ),
    pytest.param(
        lambda c: c.add_tenant_token_revocation(
            KID, sub="u", before="2026-12-01T10:00:00Z"
        ),
        "POST",
        f"{TSK}/{KID}/revocations/",
        {},
        {"sub": "u", "before": "2026-12-01T10:00:00Z"},
        201,
        REVOCATION,
        TenantTokenRevocation,
        id="revoke-sub-before",
    ),
    pytest.param(
        lambda c: c.add_tenant_token_revocation(KID, jti="jti_0123456789abcdef"),
        "POST",
        f"{TSK}/{KID}/revocations/",
        {},
        {"jti": "jti_0123456789abcdef"},
        200,
        {**REVOCATION, "kind": "jti"},
        TenantTokenRevocation,
        id="revoke-jti",
    ),
    pytest.param(
        lambda c: c.get_tenant_limits(),
        "GET",
        f"/v1/{ENV}/tenant-limits/",
        {},
        None,
        200,
        LIMITS,
        TenantLimits,
        id="get-limits",
    ),
    pytest.param(
        lambda c: c.update_tenant_limits(rpm_per_subject=300),
        "PUT",
        f"/v1/{ENV}/tenant-limits/",
        {},
        {
            "rpm_per_subject": 300,
            "rpm_per_anchor": None,
            "uploads_per_subject_per_hour": None,
        },
        200,
        LIMITS,
        TenantLimits,
        id="put-limits",
    ),
    pytest.param(
        lambda c: c.get_guardrails_policy(COL),
        "GET",
        f"{COL_ROOT}/guardrails-policy/",
        {},
        None,
        200,
        POLICY,
        GuardrailsPolicy,
        id="get-policy",
    ),
    pytest.param(
        lambda c: c.update_guardrails_policy(
            COL, GuardrailsPolicyBody(mode="provenance")
        ),
        "PUT",
        f"{COL_ROOT}/guardrails-policy/",
        {},
        {"mode": "provenance"},
        200,
        POLICY,
        GuardrailsPolicy,
        id="put-policy-model",
    ),
    pytest.param(
        lambda c: c.update_guardrails_policy(
            COL, {"trusted_keys": ["k"], "acknowledge_agent_trust": True}
        ),
        "PUT",
        f"{COL_ROOT}/guardrails-policy/",
        {},
        {"trusted_keys": ["k"], "acknowledge_agent_trust": True},
        200,
        POLICY,
        GuardrailsPolicy,
        id="put-policy-mapping",
    ),
    pytest.param(
        lambda c: c.list_held_revisions(
            COL, status="needs_review", params={"limit": 10}
        ),
        "GET",
        f"{COL_ROOT}/guardrails/held/",
        {"status": "needs_review", "limit": "10"},
        None,
        200,
        {**PAGE, "results": [HELD]},
        HeldRevisionList,
        id="list-held",
    ),
    pytest.param(
        lambda c: c.release_held_revision(COL, RES, REV),
        "POST",
        f"{REV_ROOT}/release/",
        {},
        None,
        200,
        {
            "revision_key": REV,
            "published": True,
            "review_state": "none",
            "verdict": "clean",
            "reasons": [],
            "screened": True,
        },
        HeldRevisionDecision,
        id="release",
    ),
    pytest.param(
        lambda c: c.reject_held_revision(COL, RES, REV, reason="Prompt text"),
        "POST",
        f"{REV_ROOT}/reject/",
        {},
        {"reason": "Prompt text"},
        200,
        {"revision_key": REV, "published": False, "review_state": "rejected"},
        HeldRevisionDecision,
        id="reject",
    ),
    pytest.param(
        lambda c: c.reject_held_revisions(
            COL, [(RES, REV), {"resource_key": RES, "revision_key": "x1"}], reason="r"
        ),
        "POST",
        f"{COL_ROOT}/guardrails/held/reject/",
        {},
        {
            "items": [
                {"resource_key": RES, "revision_key": REV},
                {"resource_key": RES, "revision_key": "x1"},
            ],
            "reason": "r",
        },
        200,
        {
            "results": [
                {"resource_key": RES, "revision_key": REV, "outcome": "rejected"},
                {
                    "resource_key": RES,
                    "revision_key": "x1",
                    "outcome": "error",
                    "code": "revision_not_found",
                },
            ]
        },
        GuardrailsBatchResult,
        id="batch-reject",
    ),
    pytest.param(
        lambda c: c.rescreen_held_revisions(COL, [(RES, REV)]),
        "POST",
        f"{COL_ROOT}/guardrails/held/rescreen/",
        {},
        {"items": [{"resource_key": RES, "revision_key": REV}]},
        200,
        {"results": [{"resource_key": RES, "revision_key": REV, "outcome": "queued"}]},
        GuardrailsBatchResult,
        id="rescreen",
    ),
    pytest.param(
        lambda c: c.get_guardrails_usage(COL),
        "GET",
        f"{COL_ROOT}/guardrails/usage/",
        {},
        None,
        200,
        USAGE,
        GuardrailsUsage,
        id="usage",
    ),
    pytest.param(
        lambda c: c.list_guardrails_review_queue(
            kind="held", collection=COL, status="blocked"
        ),
        "GET",
        f"/v1/{ENV}/guardrails/review/",
        {"kind": "held", "collection": COL, "status": "blocked"},
        None,
        200,
        {
            **PAGE,
            "results": [
                {
                    **HELD,
                    "collection": COL,
                    "collection_name": "Tickets",
                    "name": "Refund",
                }
            ],
        },
        GuardrailsReviewQueue,
        id="review-held",
    ),
    pytest.param(
        lambda c: c.list_guardrails_review_queue(kind="needs_review"),
        "GET",
        f"/v1/{ENV}/guardrails/review/",
        {"kind": "needs_review"},
        None,
        200,
        {
            **PAGE,
            "results": [
                {
                    "collection": COL,
                    "collection_name": "Tickets",
                    "resource_key": RES,
                    "name": "Refund",
                    "guardrails": RECORD_SUMMARY,
                    "current_revision": REV,
                    "current_revision_published_at": "2026-11-09T14:00:00Z",
                    "created_at": "2026-11-09T14:00:00Z",
                }
            ],
        },
        GuardrailsReviewQueue,
        id="review-needs-review",
    ),
    pytest.param(
        lambda c: c.get_revision_guardrails(COL, RES, REV),
        "GET",
        f"{REV_ROOT}/",
        {},
        None,
        200,
        TEAM_VIEW,
        RevisionGuardrails,
        id="team-view",
    ),
    pytest.param(
        lambda c: c.mark_resource_reviewed(COL, RES),
        "POST",
        f"{COL_ROOT}/resources/{RES}/guardrails/mark-reviewed/",
        {},
        None,
        201,
        {"revision_key": "n3", "number": 3, "tainted_paths": []},
        MarkReviewedResult,
        id="mark-reviewed",
    ),
    pytest.param(
        lambda c: c.get_guardrails_catalog(),
        "GET",
        f"/v1/{ENV}/guardrails/catalog/",
        {},
        None,
        200,
        {
            "kinds": {"prompt_attack": {"title": "Prompt attack", "description": "…"}},
            "held": "Held",
            "default_cause": "Screening could not finish.",
        },
        GuardrailsCatalog,
        id="catalog",
    ),
]


@both
@pytest.mark.parametrize(
    "call, method, path, query, body, status, payload, model", CALLS
)
async def test_call(is_async, call, method, path, query, body, status, payload, model):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        seen["body"] = json.loads(request.content) if request.content else None
        return httpx.Response(status, json=payload)

    result = await run(call, management_client(handler, is_async=is_async))

    assert seen == {"method": method, "path": path, "query": query, "body": body}
    assert isinstance(result, model)
    assert set(payload) <= set(result.model_dump())


@both
async def test_delete_signing_key(is_async):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(204)

    client = management_client(handler, is_async=is_async)
    assert await run(lambda c: c.delete_tenant_signing_key(KID), client) is None
    assert seen == [("DELETE", f"{TSK}/{KID}/")]


@both
async def test_kid_is_quoted_in_the_path(is_async):
    seen = []

    def handler(request):
        seen.append(request.url.raw_path.decode())
        return httpx.Response(200, json=KEY)

    await run(
        lambda c: c.get_tenant_signing_key("tsk_a/../b"),
        management_client(handler, is_async=is_async),
    )
    assert seen == [f"{TSK}/tsk_a%2F..%2Fb/"]


@both
@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.create_tenant_signing_key(
            parent_key="p",
            anchor_collections=[COL],
            apis={"a": ["read"]},
            generate=True,
        ),
        lambda c: c.add_tenant_token_revocation(KID, sub="u"),
        lambda c: c.release_held_revision(COL, RES, REV),
        lambda c: c.reject_held_revision(COL, RES, REV),
        lambda c: c.reject_held_revisions(COL, [(RES, REV)]),
        lambda c: c.rescreen_held_revisions(COL, [(RES, REV)]),
        lambda c: c.mark_resource_reviewed(COL, RES),
    ],
    ids=[
        "create-key",
        "revocation",
        "release",
        "reject",
        "batch-reject",
        "rescreen",
        "mark-reviewed",
    ],
)
async def test_writes_are_not_retried(is_async, call):
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ConnectError("lost", request=request)

    with pytest.raises(FoxnoseTransportError):
        await run(call, management_client(handler, is_async=is_async, attempts=3))
    assert len(calls) == 1


# -- client-side refusals -------------------------------------------------------------


def _never(request):  # pragma: no cover - the call must not reach the wire
    raise AssertionError("sent")


# An offset Python allows and core does not read: +00:00:30.
SECONDS_OFFSET = timezone(timedelta(seconds=30))

# Shaped like a timestamp, but no such date, time or offset (core refuses them).
IMPOSSIBLE_TIMESTAMPS = [
    "2026-13-01T10:00:00Z",
    "2026-00-01T10:00:00Z",
    "2026-02-30T10:00:00Z",
    "2025-02-29T10:00Z",
    "2026-04-31T10:00Z",
    "2026-12-01T25:00Z",
    "2026-12-01T10:60Z",
    "2026-12-01T10:00:60Z",
    "2026-12-01T24:00:01Z",
    "9999-12-31T24:00Z",
    "2026-12-01T10:00+24:00",
    "2026-12-01T10:00+05:60",
    "2026-99-99T99:99:99+99:99",
    "2026-1201T10:00Z",
    "2026-12-01T10:0000Z",
    "\u0662\u0660\u0662\u0666-12-01T10:00Z",
    "2026-12-01T10:00Z ",
]


@pytest.mark.parametrize(
    "call, match",
    [
        (
            lambda c: c.create_tenant_signing_key(
                parent_key="p", anchor_collections=[COL], apis={}
            ),
            "exactly one",
        ),
        (
            lambda c: c.create_tenant_signing_key(
                parent_key="p",
                anchor_collections=[COL],
                apis={},
                public_key="k",
                generate=True,
            ),
            "exactly one",
        ),
        (lambda c: c.update_tenant_signing_key(KID), "at least one"),
        *[
            (call, "must be an integer")
            for bad in (True, 1.5, "60", float("nan"))
            for call in (
                lambda c, b=bad: c.create_tenant_signing_key(
                    parent_key="p",
                    anchor_collections=[COL],
                    apis={},
                    generate=True,
                    max_ttl_seconds=b,
                ),
                lambda c, b=bad: c.create_tenant_signing_key(
                    parent_key="p",
                    anchor_collections=[COL],
                    apis={},
                    generate=True,
                    max_anchors=b,
                ),
                lambda c, b=bad: c.create_tenant_signing_key(
                    parent_key="p",
                    anchor_collections=[COL],
                    apis={},
                    generate=True,
                    limits={"rpm_per_subject": b},
                ),
                lambda c, b=bad: c.update_tenant_signing_key(
                    KID, limits={"uploads_per_subject_per_hour": b}
                ),
                lambda c, b=bad: c.update_tenant_limits(rpm_per_anchor=b),
            )
        ],
        (
            lambda c: c.update_tenant_signing_key(
                KID, not_before=datetime(2026, 12, 1)
            ),
            "timezone-aware",
        ),
        *[
            (
                lambda c, v=value: c.update_tenant_signing_key(KID, not_before=v),
                '"now" or an ISO 8601 timestamp with a UTC offset',
            )
            for value in [
                "",
                "tomorrow",
                "NOW",
                "2026-12-01T10:00:00",
                "2026-12-01",
                *IMPOSSIBLE_TIMESTAMPS,
            ]
        ],
        *[
            (
                lambda c, v=value: c.add_tenant_token_revocation(
                    KID, sub="u", before=v
                ),
                "an ISO 8601 timestamp with a UTC offset",
            )
            for value in [
                "",
                "yesterday",
                "2026-12-01T10:00:00",
                "2026-12-01",
                *IMPOSSIBLE_TIMESTAMPS,
            ]
        ],
        (lambda c: c.add_tenant_token_revocation(KID), "exactly one"),
        (
            lambda c: c.add_tenant_token_revocation(KID, jti="j" * 16, sub="u"),
            "exactly one",
        ),
        (
            lambda c: c.add_tenant_token_revocation(
                KID, jti="j" * 16, before="2026-12-01T10:00:00Z"
            ),
            "sub revocation",
        ),
        (
            lambda c: c.add_tenant_token_revocation(KID, sub="u", before="now"),
            "leave it out",
        ),
        (
            lambda c: c.add_tenant_token_revocation(
                KID, sub="u", before=datetime(2026, 12, 1)
            ),
            "timezone-aware",
        ),
        (
            lambda c: c.update_tenant_signing_key(
                KID, not_before=datetime(2030, 1, 1, tzinfo=SECONDS_OFFSET)
            ),
            "whole minutes",
        ),
        (
            lambda c: c.add_tenant_token_revocation(
                KID, sub="u", before=datetime(2030, 1, 1, tzinfo=SECONDS_OFFSET)
            ),
            "whole minutes",
        ),
        (lambda c: c.reject_held_revisions(COL, []), "1 to 50"),
        (
            lambda c: c.reject_held_revisions(COL, [(RES, f"r{i}") for i in range(51)]),
            "1 to 50",
        ),
        (lambda c: c.rescreen_held_revisions(COL, [(RES, REV), (RES, REV)]), "once"),
    ],
)
def test_refused_before_sending(call, match):
    client = management_client(_never, is_async=False)
    with pytest.raises(ValueError, match=match):
        call(client)


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-01T10:00:00Z",
        "2026-12-01 10:00:00+00:00",
        "2026-12-01t10:00z",
        "20261201T100000-0300",
        "2026-12-01T10+05",
        "2026-12-01T10:00:00,5+05:30",
        "2024-02-29T10:00:00.123456789Z",
        "2026-12-01T24:00:00.000Z",
    ],
)
def test_iso_8601_forms_core_reads_are_sent_as_given(value):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(201, json=REVOCATION)

    client = management_client(handler, is_async=False)
    client.add_tenant_token_revocation(KID, sub="u", before=value)
    assert seen == [{"sub": "u", "before": value}]


def test_an_unknown_policy_field_is_refused_for_models_and_mappings():
    client = management_client(_never, is_async=False)
    with pytest.raises(ValidationError):
        GuardrailsPolicyBody(mode="off", modes="x")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        client.update_guardrails_policy(COL, {"mode": "off", "trusted_key": ["x"]})


def test_policy_body_sends_only_what_was_set():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=POLICY)

    client = management_client(handler, is_async=False)
    client.update_guardrails_policy(
        COL, GuardrailsPolicyBody(overrides={"hidden_markup": "block"}, hold=None)
    )
    assert seen == [{"overrides": {"hidden_markup": "block"}, "hold": None}]


def test_a_future_cutoff_datetime_keeps_its_offset():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(201, json=REVOCATION)

    when = datetime(2026, 12, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    management_client(handler, is_async=False).add_tenant_token_revocation(
        KID, sub="u", before=when
    )
    assert seen == [{"sub": "u", "before": "2026-12-01T12:00:00+02:00"}]


# -- secrets ------------------------------------------------------------------------


def test_private_key_is_hidden_from_repr_and_parse_errors():
    created = TenantSigningKeyCreated.model_validate({**KEY, "private_key": PRIVATE})
    assert created.private_key == PRIVATE
    assert PRIVATE not in repr(created)

    def rendered(error: ValidationError) -> str:
        return str(error) + repr(error) + repr(error.errors()) + error.json()

    for bad in (
        {**KEY, "private_key": PRIVATE, "max_ttl_seconds": "x"},
        {"private_key": PRIVATE},
    ):
        with pytest.raises(ValidationError) as caught:
            TenantSigningKeyCreated.model_validate(bad)
        assert PRIVATE not in rendered(caught.value)
        with pytest.raises(ValidationError) as caught:
            TenantSigningKeyCreated.model_validate_json(json.dumps(bad))
        assert PRIVATE not in rendered(caught.value)
    with pytest.raises(ValidationError) as caught:
        TenantSigningKeyCreated.model_validate({**KEY, "private_key": {"k": PRIVATE}})
    assert PRIVATE not in rendered(caught.value)
    assert caught.value.errors()[0]["loc"] == ("private_key",)


@both
async def test_a_failed_create_response_does_not_carry_the_private_key(is_async):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json={"kid": KID, "private_key": PRIVATE})

    client = management_client(handler, is_async=is_async)
    with pytest.raises(ValidationError) as caught:
        await run(
            lambda c: c.create_tenant_signing_key(
                parent_key="p", anchor_collections=[COL], apis={}, generate=True
            ),
            client,
        )
    _assert_no_private_key(caught.value)


def _assert_no_private_key(error: BaseException) -> None:
    assert isinstance(error, ValidationError)
    assert PRIVATE not in str(error) + repr(error.errors()) + error.json()
    assert error.__context__ is None and error.__cause__ is None


# A body that is not JSON, or JSON that is not an object, reaches the model as raw text
# or as a list: it may hold the key and is never quoted.
UNREADABLE_BODIES = [
    f'{{"kid": "{KID}", "private_key": "{PRIVATE}", '.encode(),
    f'"{PRIVATE}"'.encode(),
    f'["{PRIVATE}"]'.encode(),
    f'{{"kid": "{KID}", "private_key": "{PRIVATE}'.encode() + b'\xff"}',
]


@both
@pytest.mark.parametrize(
    "body", UNREADABLE_BODIES, ids=["truncated", "string", "list", "invalid-utf8"]
)
async def test_an_unreadable_create_response_does_not_carry_the_private_key(
    is_async, body
):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            201, content=body, headers={"Content-Type": "application/json"}
        )

    client = management_client(handler, is_async=is_async)
    with pytest.raises(ValidationError) as caught:
        await run(
            lambda c: c.create_tenant_signing_key(
                parent_key="p", anchor_collections=[COL], apis={}, generate=True
            ),
            client,
        )
    _assert_no_private_key(caught.value)


@pytest.mark.parametrize(
    "body", [*UNREADABLE_BODIES, b"\xff" + PRIVATE.encode()], ids=str
)
def test_model_validate_json_does_not_quote_an_unreadable_document(body):
    with pytest.raises(ValidationError) as caught:
        TenantSigningKeyCreated.model_validate_json(body)
    _assert_no_private_key(caught.value)


def test_model_validate_json_reads_a_create_response():
    created = TenantSigningKeyCreated.model_validate_json(
        json.dumps({**KEY, "private_key": PRIVATE})
    )
    assert created.private_key == PRIVATE
    assert created.kid == KEY["kid"]


def test_a_public_key_create_has_no_private_key():
    assert TenantSigningKeyCreated.model_validate(KEY).private_key is None


# -- trust summaries on records and revisions -----------------------------------------

RESOURCE = {
    "key": RES,
    "folder": COL,
    "content_type": "document",
    "created_at": "2026-11-09T14:00:00Z",
    "vectors_size": 0,
}


def test_resource_guardrails_stays_a_dict_with_a_typed_reader():
    resource = ResourceSummary.model_validate(
        {**RESOURCE, "guardrails": RECORD_SUMMARY}
    )
    assert resource.guardrails == RECORD_SUMMARY
    assert resource.guardrails["untrusted"] is True
    summary = resource.guardrails_summary
    assert summary.untrusted and summary.needs_review
    assert summary.untrusted_fields[0].path == "/body"
    assert ResourceSummary.model_validate(RESOURCE).guardrails_summary is None


def test_revision_guardrails_typed_reader():
    revision = RevisionSummary.model_validate(
        {
            "key": REV,
            "resource": RES,
            "schema_version": "sv",
            "number": 2,
            "size": 10,
            "created_at": "2026-11-09T14:00:00Z",
            "status": "published",
            "is_valid": True,
            "published_at": None,
            "unpublished_at": None,
            "guardrails": {
                "untrusted": True,
                "needs_review": False,
                "tainted_paths": ["/body"],
                "state": "done",
                "review_state": "none",
                "verdict": "clean",
                "reason": "",
                "reasons": [],
                "held": False,
                "untrusted_fields": [UNTRUSTED_FIELD],
            },
        }
    )
    assert revision.guardrails_summary.tainted_paths == ["/body"]
    assert revision.guardrails_summary.verdict == "clean"


REVISION_SUMMARY = {
    "untrusted": True,
    "needs_review": False,
    "tainted_paths": ["/body"],
    "state": "done",
    "review_state": "none",
    "verdict": "clean",
    "reason": "",
    "reasons": [],
    "held": False,
    "untrusted_fields": [UNTRUSTED_FIELD],
}


@pytest.mark.parametrize(
    "model, summary, key",
    [
        *[
            (ResourceGuardrailsSummary, RECORD_SUMMARY, key)
            for key in ("untrusted", "needs_review", "held", "untrusted_fields")
        ],
        *[
            (RevisionGuardrailsSummary, REVISION_SUMMARY, key)
            for key in (
                "untrusted",
                "needs_review",
                "held",
                "tainted_paths",
                "reasons",
                "untrusted_fields",
            )
        ],
    ],
)
def test_a_summary_without_a_security_field_does_not_validate(model, summary, key):
    # missing or null must not read as "trusted" / "nothing tainted"
    with pytest.raises(ValidationError):
        model.model_validate({k: v for k, v in summary.items() if k != key})
    with pytest.raises(ValidationError):
        model.model_validate({**summary, key: None})
    if key in ("untrusted", "needs_review", "held"):
        for wrong in ("false", 0, 1):
            with pytest.raises(ValidationError):
                model.model_validate({**summary, key: wrong})
    # the nullable strings may be absent
    model.model_validate({k: v for k, v in summary.items() if k != "verdict"})


@pytest.mark.parametrize("key", ["needs_review", "untrusted_fields"])
def test_a_revision_view_without_a_security_field_does_not_validate(key):
    # a truncated view must not read as "no review needed"
    with pytest.raises(ValidationError):
        RevisionGuardrails.model_validate(
            {k: v for k, v in TEAM_VIEW.items() if k != key}
        )
    with pytest.raises(ValidationError):
        RevisionGuardrails.model_validate({**TEAM_VIEW, key: None})
    if key == "needs_review":
        for wrong in ("false", 0, 1):
            with pytest.raises(ValidationError):
                RevisionGuardrails.model_validate({**TEAM_VIEW, key: wrong})


def test_sync_and_async_clients_have_the_same_new_methods():
    names = [
        "list_tenant_signing_keys",
        "create_tenant_signing_key",
        "get_tenant_signing_key",
        "update_tenant_signing_key",
        "delete_tenant_signing_key",
        "add_tenant_token_revocation",
        "get_tenant_limits",
        "update_tenant_limits",
        "get_guardrails_policy",
        "update_guardrails_policy",
        "list_held_revisions",
        "release_held_revision",
        "reject_held_revision",
        "reject_held_revisions",
        "rescreen_held_revisions",
        "get_guardrails_usage",
        "list_guardrails_review_queue",
        "get_revision_guardrails",
        "mark_resource_reviewed",
        "get_guardrails_catalog",
    ]
    for name in names:
        sync_sig = inspect.signature(getattr(ManagementClient, name))
        async_sig = inspect.signature(getattr(AsyncManagementClient, name))
        assert sync_sig == async_sig, name
        assert inspect.iscoroutinefunction(getattr(AsyncManagementClient, name)), name


def test_parsed_values_are_read_from_the_payload():
    created = TenantSigningKeyCreated.model_validate({**KEY, "private_key": PRIVATE})
    assert created.kid == KID and created.apis == {"support": ["read"]}
    policy = GuardrailsPolicy.model_validate(POLICY)
    assert policy.body.mode == "screened" and policy.delivered_by[0].api_key == "k1"
    held = HeldRevisionList.model_validate({**PAGE, "results": [HELD]}).results[0]
    assert held.findings[0].kind == "prompt_attack" and held.why[0].code == "suspicious"
    assert held.writer.writer_type == "mcp_agent" and held.tainted[0].cause == "writer"
    queue = GuardrailsReviewQueue.model_validate(
        {
            **PAGE,
            "results": [
                {"collection": COL, "resource_key": RES, "guardrails": RECORD_SUMMARY}
            ],
        }
    )
    assert queue.results[0].guardrails_summary.untrusted_fields[0].path == "/body"
    usage = GuardrailsUsage.model_validate(USAGE)
    assert usage.screening_budget.principals[0].used_chars == 410000
    view = RevisionGuardrails.model_validate(TEAM_VIEW)
    assert view.review.verdict == "suspicious" and view.needs_review is True
    limits = TenantLimits.model_validate(LIMITS)
    assert limits.rpm_per_subject == 300 and limits.ceilings.rpm_per_anchor == 12000
