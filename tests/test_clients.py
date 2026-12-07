from __future__ import annotations

import json
from typing import Any, Callable

import httpx

import pytest

from foxnose_sdk.auth import SimpleKeyAuth
from foxnose_sdk.config import FoxnoseConfig
from foxnose_sdk.flux.client import FluxClient
from foxnose_sdk.flux.models import (
    HybridConfig,
    SearchMode,
    SearchRequest,
    VectorBoostConfig,
    VectorFieldSearch,
    VectorSearch,
)
from foxnose_sdk.http import HttpTransport
from foxnose_sdk.management.client import (
    ManagementClient,
    _coerce_list_payload,
    _coerce_permission_object_payload,
    _resolve_key,
)
from foxnose_sdk.errors import (
    ExternalIdConflict,
    FoxnoseAPIError,
    FoxnoseTransportError,
    UpstreamError,
)
from foxnose_sdk.management.models import (
    APIFolderSummary,
    BatchItemError,
    BatchUpsertItem,
    BatchUpsertResult,
    FolderSummary,
    ResourceSummary,
    RevisionSummary,
    RolePermission,
)

ORG_KEY = "org-1"
PROJECT_KEY = "project-1"
ENV_KEY = "env-1"

FOLDER_JSON = {
    "key": "folder-1",
    "name": "Folder",
    "alias": "folder",
    "folder_type": "collection",
    "content_type": "document",
    "strict_reference": False,
    "created_at": "2024-01-10T00:00:00Z",
    "parent": None,
}

PROJECT_JSON = {
    "key": PROJECT_KEY,
    "name": "Main Project",
    "organization": ORG_KEY,
    "region": "us",
    "environments": [
        {
            "key": ENV_KEY,
            "name": "Prod",
            "project": PROJECT_KEY,
            "host": "prod.fxns.io",
            "is_enabled": True,
            "created_at": "2024-01-10T00:00:00Z",
        }
    ],
    "gdpr": False,
    "created_at": "2024-01-10T00:00:00Z",
}

ENVIRONMENT_JSON = {
    "key": ENV_KEY,
    "name": "Prod",
    "project": PROJECT_KEY,
    "host": "prod.fxns.io",
    "is_enabled": True,
    "created_at": "2024-01-10T00:00:00Z",
}

USER_JSON = {
    "key": "user-1",
    "email": "owner@example.com",
    "first_name": "Jane",
    "last_name": "Doe",
    "full_name": "Jane Doe",
}

RESOURCE_JSON = {
    "key": "resource-1",
    "folder": "folder-1",
    "content_type": "document",
    "created_at": "2024-01-10T00:00:00Z",
    "vectors_size": 0,
    "name": None,
    "resource_owner": None,
    "current_revision": "rev-1",
    "external_id": None,
}

COMPONENT_JSON = {
    "key": "component-1",
    "name": "Profile",
    "description": "User profile component",
    "environment": "env123",
    "content_type": "document",
    "created_at": "2024-01-10T00:00:00Z",
    "current_version": "ver-1",
}

VERSION_JSON = {
    "key": "ver-1",
    "name": "Draft",
    "description": "Draft schema",
    "version_number": 1,
    "created_at": "2024-01-10T00:00:00Z",
    "published_at": None,
    "archived_at": None,
    "json_schema": {"type": "object"},
}

FIELD_JSON = {
    "key": "title",
    "name": "Title",
    "description": "Field",
    "path": "title",
    "parent": None,
    "type": "string",
    "meta": {"max_length": 50},
    "json_schema": {"type": "string"},
    "required": True,
    "nullable": False,
    "multiple": False,
    "localizable": False,
    "searchable": False,
    "private": False,
    "vectorizable": False,
}

REVISION_JSON = {
    "key": "rev-1",
    "resource": "resource-1",
    "schema_version": "schema-1",
    "number": 1,
    "size": 10,
    "created_at": "2024-01-10T00:00:00Z",
    "status": "draft",
    "is_valid": None,
    "published_at": None,
    "unpublished_at": None,
}

ORGANIZATION_JSON = {
    "key": ORG_KEY,
    "name": "Test Org",
    "owner": {
        "key": "owner-1",
        "email": "owner@example.com",
        "first_name": "Jane",
        "last_name": "Doe",
        "full_name": "Jane Doe",
    },
    "tax_num": "123456",
    "city": "Berlin",
    "province": "BE",
    "address": "Street 1",
    "country_iso": "DE",
    "zip_code": "10115",
    "legal_name": "Test Org GmbH",
    "created_at": "2024-01-10T00:00:00Z",
    "block_dt": None,
    "block_reason": None,
    "is_blocked": False,
}

REGION_JSON = {
    "location": "eu",
    "name": "Frankfurt",
    "code": "eu-central-1",
}

PLAN_STATUS_JSON = {
    "active_plan": {
        "code": "standard",
        "name": "Standard",
        "price": 100.0,
        "from": "2024-01-01T00:00:00Z",
        "to": "2024-02-01T00:00:00Z",
        "transferred": "2024-01-01T00:00:00Z",
        "file_units_enabled": True,
        "file_units_allowance": 5000,
        "limits": {
            "units_included": "1000",
            "projects": 10,
            "environments": 20,
            "folders": 100,
            "resources": 1000,
            "users": 5,
            "components": 50,
            "allow_negative": False,
            "negative_limit": 0,
            "unit_cost": 0.05,
            "api_keys_max_count": 3,
            "roles_max_count": 5,
            "locales_max_count": 5,
            "schemas_max_count": 10,
            "schemas_fields_max_count": 100,
            "flux_api_max_count": 2,
            "max_component_inheritance_depth": 3,
        },
    },
    "next_plan": {
        "code": "pro",
        "name": "Pro",
        "price": 200.0,
        "limits": {
            "units_included": "2000",
            "projects": 20,
            "environments": 30,
            "folders": 200,
            "resources": 2000,
            "users": 10,
            "components": 75,
            "allow_negative": True,
            "negative_limit": 500,
            "unit_cost": 0.04,
            "api_keys_max_count": 5,
            "roles_max_count": 8,
            "locales_max_count": 10,
            "schemas_max_count": 15,
            "schemas_fields_max_count": 200,
            "flux_api_max_count": 4,
            "max_component_inheritance_depth": 5,
        },
    },
}

USAGE_JSON = {
    "units": {
        "remained": "100",
        "unit_cost": 0.05,
        "allow_negative": False,
        "negative_limit": "0",
    },
    "storage": {"data_storage": 123.4, "vector_storage": 56.7},
    "usage": {
        "projects": {"max": 10, "current": 2},
        "resources": {"max": 100, "current": 15},
        "users": {"max": 10, "current": 4},
        # Extra server-side field: must be ignored by the model, never raise.
        "environments": {"max": 10, "current": 3},
    },
    "current_usage": {
        "api_requests": 12345,
        "embedding_tokens": {"total": 1000, "month": 500},
    },
}

MANAGEMENT_API_KEY_JSON = {
    "key": "api-key-1",
    "description": "Ops key",
    "public_key": "manage_pub_abc",
    "secret_key": "manage_sec_xyz",
    "role": "role-admin",
    "environment": ENV_KEY,
    "created_at": "2024-01-10T00:00:00Z",
}

FLUX_API_KEY_JSON = {
    "key": "flux-key-1",
    "description": "Flux key",
    "public_key": "flux_pub_abc",
    "secret_key": "flux_sec_xyz",
    "role": "flux-role",
    "environment": ENV_KEY,
    "created_at": "2024-01-10T00:00:00Z",
}

MANAGEMENT_ROLE_JSON = {
    "key": "role-1",
    "name": "Editors",
    "description": "Edit content",
    "full_access": False,
    "environment": ENV_KEY,
    "created_at": "2024-01-10T00:00:00Z",
}

ROLE_PERMISSION_JSON = {
    "content_type": "collection-items",
    "actions": ["read"],
    "all_objects": True,
}

PERMISSION_OBJECT_JSON = {
    "content_type": "collection-items",
    "object_key": "folder-1",
}

FLUX_ROLE_JSON = {
    "key": "flux-role-1",
    "name": "Flux Readers",
    "description": "Read blog APIs",
    "environment": ENV_KEY,
    "created_at": "2024-01-10T00:00:00Z",
}

FLUX_ROLE_PERMISSION_JSON = {
    "content_type": "flux-apis",
    "actions": ["read"],
    "all_objects": False,
}

FLUX_PERMISSION_OBJECT_JSON = {
    "content_type": "flux-apis",
    "object_key": "api-1",
}

API_FOLDER_JSON = {
    "folder": "folder-1",
    "api": "api-1",
    "allowed_methods": ["get_many", "get_one"],
    "description_get_one": "Get one article",
    "description_get_many": "List articles",
    "description_search": "Search articles",
    "description_schema": "Read schema",
    "created_at": "2024-01-10T00:00:00Z",
}

LOCALE_JSON = {
    "name": "Français",
    "code": "fr",
    "environment": ENV_KEY,
    "created_at": "2024-01-10T00:00:00Z",
    "is_default": False,
}

PROTECTED_ENVIRONMENT_JSON = ENVIRONMENT_JSON | {
    "protection_level": "org_owner",
    "protection_level_display": "Organization Owner Protected",
    "protected_by_user": USER_JSON,
    "protected_at": "2024-03-01T10:00:00Z",
    "protection_reason": "Maintenance",
}


def build_management_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> ManagementClient:
    client = ManagementClient(
        base_url="https://api.example.com",
        environment_key="env123",
        auth=SimpleKeyAuth("pub", "secret"),
    )
    client._transport = HttpTransport(  # type: ignore[attr-defined]
        config=FoxnoseConfig(base_url="https://api.example.com"),
        auth=SimpleKeyAuth("pub", "secret"),
        sync_client=httpx.Client(
            base_url="https://api.example.com", transport=httpx.MockTransport(handler)
        ),
    )
    return client


def test_list_folders_returns_model():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        payload = {"count": 1, "next": None, "previous": None, "results": [FOLDER_JSON]}
        return httpx.Response(200, json=payload)

    client = build_management_client(handler)
    folders = client.list_folders()
    assert folders.count == 1
    assert folders.results[0].alias == "folder"
    assert captured["path"] == "/v1/env123/folders/tree/"


def test_get_folder_by_path_adds_query_param():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json=FOLDER_JSON)

    client = build_management_client(handler)
    folder = client.get_folder_by_path("/nested/path")
    assert folder.key == "folder-1"
    assert "path=%2Fnested%2Fpath" in captured["url"]


def test_list_folder_tree_children_mode():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        payload = {"count": 1, "next": None, "previous": None, "results": [FOLDER_JSON]}
        return httpx.Response(200, json=payload)

    client = build_management_client(handler)
    folders = client.list_folder_tree(key="folder-1", mode="children")
    assert folders.results[0].key == "folder-1"
    assert "key=folder-1" in captured["url"]
    assert "mode=children" in captured["url"]


def test_create_folder_posts_payload():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(201, json=FOLDER_JSON)

    client = build_management_client(handler)
    folder = client.create_folder({"name": "Folder", "alias": "folder"})
    assert folder.key == "folder-1"
    assert captured["body"]["alias"] == "folder"


def test_list_projects_and_update():
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        if request.method == "GET" and request.url.path.endswith("/projects/"):
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "next": None,
                    "previous": None,
                    "results": [PROJECT_JSON],
                },
            )
        return httpx.Response(200, json=PROJECT_JSON | {"name": "Updated"})

    client = build_management_client(handler)
    projects = client.list_projects(ORG_KEY)
    assert projects.results[0].key == PROJECT_KEY
    updated = client.update_project(ORG_KEY, PROJECT_KEY, {"name": "Updated"})
    assert updated.name == "Updated"
    assert captured[0].endswith(f"/organizations/{ORG_KEY}/projects/")
    assert captured[1].endswith(f"/organizations/{ORG_KEY}/projects/{PROJECT_KEY}/")


def test_create_environment_and_toggle():
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, str(request.url)))
        if request.method == "POST" and request.url.path.endswith("/environments/"):
            return httpx.Response(201, json=ENVIRONMENT_JSON)
        return httpx.Response(200, json=ENVIRONMENT_JSON | {"name": "Updated Env"})

    client = build_management_client(handler)
    env = client.create_environment(ORG_KEY, PROJECT_KEY, {"name": "Prod"})
    assert env.key == ENV_KEY
    client.toggle_environment(ORG_KEY, PROJECT_KEY, ENV_KEY, is_enabled=False)
    assert captured[0][0] == "POST"
    assert captured[0][1].endswith(
        f"/organizations/{ORG_KEY}/projects/{PROJECT_KEY}/environments/"
    )
    assert captured[1][1].endswith(
        f"/organizations/{ORG_KEY}/projects/{PROJECT_KEY}/environments/{ENV_KEY}/toggle/"
    )


def test_update_environment_protection_and_clear():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        if request.method == "PATCH":
            captured["body"] = json.loads(request.content.decode())
            return httpx.Response(
                200, json=PROTECTED_ENVIRONMENT_JSON | captured["body"]
            )
        return httpx.Response(
            200, json=PROTECTED_ENVIRONMENT_JSON | {"protection_level": "none"}
        )

    client = build_management_client(handler)
    env = client.update_environment_protection(
        ORG_KEY,
        PROJECT_KEY,
        ENV_KEY,
        protection_level="org_owner",
        protection_reason="Maintenance",
    )
    assert env.protection_level == "org_owner"
    assert captured["body"]["protection_reason"] == "Maintenance"
    assert captured["path"].endswith(
        f"/organizations/{ORG_KEY}/projects/{PROJECT_KEY}/environments/{ENV_KEY}/protection/"
    )

    cleared = client.clear_environment_protection(ORG_KEY, PROJECT_KEY, ENV_KEY)
    assert cleared.protection_level == "none"


def test_list_organizations_and_update():
    captured: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        if request.method == "GET":
            return httpx.Response(200, json=[ORGANIZATION_JSON])
        body = json.loads(request.content.decode())
        return httpx.Response(200, json=ORGANIZATION_JSON | body)

    client = build_management_client(handler)
    orgs = client.list_organizations()
    assert orgs[0].owner.email == "owner@example.com"

    updated = client.update_organization(ORG_KEY, {"name": "Updated"})
    assert updated.name == "Updated"
    assert captured[0].endswith("/organizations/")
    assert captured[1].endswith(f"/organizations/{ORG_KEY}/")


def test_list_regions_returns_models():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        return httpx.Response(200, json=[REGION_JSON])

    client = build_management_client(handler)
    regions = client.list_regions()
    assert regions[0].code == "eu-central-1"
    assert captured["path"] == "/regions/"


def test_organization_plan_operations():
    captured: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, str(request.url)))
        return httpx.Response(200, json=PLAN_STATUS_JSON)

    client = build_management_client(handler)
    plan = client.get_organization_plan(ORG_KEY)
    assert plan.active_plan.code == "standard"
    assert plan.active_plan.limits.projects == 10
    assert plan.active_plan.file_units_enabled is True
    assert plan.active_plan.file_units_allowance == 5000
    # the next plan carries no period terms
    assert plan.next_plan.file_units_enabled is None
    assert plan.next_plan.file_units_allowance is None

    updated = client.set_organization_plan(ORG_KEY, "integration_tests")
    assert updated.next_plan.code == "pro"

    catalog = client.get_available_plans()
    assert catalog.active_plan.limits.roles_max_count == 5

    assert captured[0][1].endswith(f"/organizations/{ORG_KEY}/plan/")
    assert captured[1][1].endswith(f"/organizations/{ORG_KEY}/plan/integration_tests/")
    assert captured[2][1].endswith("/plans/")


def test_get_organization_usage_returns_model():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        return httpx.Response(200, json=USAGE_JSON)

    client = build_management_client(handler)
    usage = client.get_organization_usage(ORG_KEY)
    assert usage.storage.data_storage == 123.4
    assert usage.usage.projects.current == 2
    assert usage.usage.resources.current == 15
    assert usage.usage.users.current == 4
    # Entities that moved to per-project / per-environment scope are not part of
    # the org-wide usage breakdown; an extra server field is ignored, not mapped.
    assert not hasattr(usage.usage, "environments")
    assert usage.current_usage.embedding_tokens["total"] == 1000
    assert captured["path"].endswith(f"/organizations/{ORG_KEY}/usage/")


def test_management_api_key_lifecycle():
    captured: dict[str, Any] = {"paths": [], "bodies": []}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["paths"].append((request.method, request.url.path))
        if request.method == "GET" and request.url.path.endswith("/api-keys/"):
            payload = {
                "count": 1,
                "next": None,
                "previous": None,
                "results": [MANAGEMENT_API_KEY_JSON],
            }
            return httpx.Response(200, json=payload)
        if request.method == "POST":
            captured["bodies"].append(json.loads(request.content.decode()))
            return httpx.Response(201, json=MANAGEMENT_API_KEY_JSON)
        if request.method == "GET":
            return httpx.Response(200, json=MANAGEMENT_API_KEY_JSON)
        if request.method == "PUT":
            captured["bodies"].append(json.loads(request.content.decode()))
            return httpx.Response(
                200, json=MANAGEMENT_API_KEY_JSON | {"description": "Updated"}
            )
        if request.method == "DELETE":
            return httpx.Response(204)
        raise AssertionError(f"Unhandled request {request.method} {request.url}")

    client = build_management_client(handler)
    keys = client.list_management_api_keys()
    assert keys.results[0].public_key == "manage_pub_abc"

    created = client.create_management_api_key(
        {"description": "Ops key", "role": "role-1"}
    )
    assert created.secret_key == "manage_sec_xyz"
    assert captured["bodies"][0] == {"description": "Ops key", "role": "role-1"}

    detail = client.get_management_api_key("api-key-1")
    assert detail.key == "api-key-1"

    updated = client.update_management_api_key("api-key-1", {"description": "Updated"})
    assert updated.description == "Updated"

    client.delete_management_api_key("api-key-1")
    assert captured["paths"][0][1].endswith("/permissions/management-api/api-keys/")
    assert captured["paths"][-1][0] == "DELETE"


def test_flux_api_key_lifecycle():
    captured: dict[str, Any] = {"paths": [], "bodies": []}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["paths"].append((request.method, request.url.path))
        if request.method == "GET" and request.url.path.endswith("/flux-api/api-keys/"):
            payload = {
                "count": 1,
                "next": None,
                "previous": None,
                "results": [FLUX_API_KEY_JSON],
            }
            return httpx.Response(200, json=payload)
        if request.method == "POST":
            captured["bodies"].append(json.loads(request.content.decode()))
            return httpx.Response(201, json=FLUX_API_KEY_JSON)
        if request.method == "GET":
            return httpx.Response(200, json=FLUX_API_KEY_JSON)
        if request.method == "PUT":
            captured["bodies"].append(json.loads(request.content.decode()))
            return httpx.Response(
                200, json=FLUX_API_KEY_JSON | {"description": "Updated Flux Key"}
            )
        if request.method == "DELETE":
            return httpx.Response(204)
        raise AssertionError("Unexpected call")

    client = build_management_client(handler)
    keys = client.list_flux_api_keys()
    assert keys.results[0].public_key == "flux_pub_abc"

    created = client.create_flux_api_key({"description": "Flux key", "role": "role-1"})
    assert created.secret_key == "flux_sec_xyz"
    assert captured["bodies"][0] == {"description": "Flux key", "role": "role-1"}

    detail = client.get_flux_api_key("flux-key-1")
    assert detail.key == "flux-key-1"

    updated = client.update_flux_api_key(
        "flux-key-1", {"description": "Updated Flux Key"}
    )
    assert updated.description == "Updated Flux Key"

    client.delete_flux_api_key("flux-key-1")
    assert captured["paths"][0][1].endswith("/permissions/flux-api/api-keys/")
    assert captured["paths"][-1][0] == "DELETE"


def test_flux_api_key_bearer_token_lifecycle():
    """Issue and revoke address the SUB-RESOURCE, never the key itself.

    A request to the key's own URL would delete the key and take its
    Simple/Secure credentials with it — the token is a separate credential
    precisely so it can be replaced without disturbing them.
    """
    captured: dict[str, Any] = {"paths": []}
    token_json = {
        "bearer_token": "fxk_A7fQ2mXeKp3vR8sT1uW5yZ2bC6dF9gH0jL4nQ7x",
        "bearer_token_prefix": "fxk_A7fQ2mXe",
        "bearer_token_issued_at": "2026-08-09T10:24:11.482Z",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured["paths"].append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(200, json=token_json)
        if request.method == "DELETE":
            return httpx.Response(204)
        raise AssertionError("Unexpected call")

    client = build_management_client(handler)

    issued = client.issue_flux_api_key_bearer_token("flux-key-1")
    assert issued.bearer_token == token_json["bearer_token"]
    assert issued.bearer_token_prefix == "fxk_A7fQ2mXe"
    assert captured["paths"][0] == (
        "POST",
        "/v1/env123/permissions/flux-api/api-keys/flux-key-1/bearer-token/",
    )

    client.revoke_flux_api_key_bearer_token("flux-key-1")
    method, path = captured["paths"][-1]
    assert method == "DELETE"
    assert path.endswith("/api-keys/flux-key-1/bearer-token/")
    assert not path.endswith("/api-keys/flux-key-1/")


def test_flux_api_key_bearer_fields_are_optional():
    """A server predating the feature omits them; the model must still validate."""
    from foxnose_sdk import FluxAPIKeySummary

    key = FluxAPIKeySummary.model_validate(FLUX_API_KEY_JSON)
    assert key.bearer_token_prefix is None
    assert key.bearer_token_issued_at is None

    with_token = FluxAPIKeySummary.model_validate(
        FLUX_API_KEY_JSON
        | {
            "bearer_token_prefix": "fxk_A7fQ2mXe",
            "bearer_token_issued_at": "2026-08-09T10:24:11.482Z",
        }
    )
    assert with_token.bearer_token_prefix == "fxk_A7fQ2mXe"
    # Only the prefix is ever exposed on a key read — never the credential.
    assert not hasattr(with_token, "bearer_token")


def test_management_role_crud():
    captured: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        if request.method == "GET" and request.url.path.endswith("/roles/"):
            payload = {
                "count": 1,
                "next": None,
                "previous": None,
                "results": [MANAGEMENT_ROLE_JSON],
            }
            return httpx.Response(200, json=payload)
        if request.method == "POST":
            return httpx.Response(201, json=MANAGEMENT_ROLE_JSON)
        if request.method == "GET":
            return httpx.Response(200, json=MANAGEMENT_ROLE_JSON)
        if request.method == "PUT":
            body = json.loads(request.content.decode())
            return httpx.Response(200, json=MANAGEMENT_ROLE_JSON | body)
        if request.method == "DELETE":
            return httpx.Response(204)
        raise AssertionError("Unexpected request")

    client = build_management_client(handler)
    roles = client.list_management_roles()
    assert roles.results[0].name == "Editors"

    created = client.create_management_role({"name": "Editors"})
    assert created.key == "role-1"

    detail = client.get_management_role("role-1")
    assert detail.full_access is False

    updated = client.update_management_role("role-1", {"description": "Updated"})
    assert updated.description == "Updated"

    client.delete_management_role("role-1")
    assert captured[0].endswith("/permissions/management-api/roles/")
    assert captured[-1].endswith("/permissions/management-api/roles/role-1/")


def test_management_role_permissions_workflow():
    recorded: list[tuple[str, str]] = []
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path.endswith(
            "/permissions/objects/"
        ):
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "next": None,
                    "previous": None,
                    "results": [PERMISSION_OBJECT_JSON],
                },
            )
        if request.method == "GET" and request.url.path.endswith("/permissions/"):
            return httpx.Response(200, json=[ROLE_PERMISSION_JSON])
        if request.method == "POST" and request.url.path.endswith(
            "/permissions/objects/"
        ):
            body = json.loads(request.content.decode())
            bodies.append(body)
            return httpx.Response(201)
        if request.method == "POST" and request.url.path.endswith(
            "/permissions/batch/"
        ):
            body = json.loads(request.content.decode())
            bodies.append(body)
            return httpx.Response(200, json=body)
        if request.method == "POST":
            body = json.loads(request.content.decode())
            bodies.append(body)
            return httpx.Response(201, json=ROLE_PERMISSION_JSON | body)
        if request.method == "DELETE" and request.url.path.endswith("/permissions/"):
            return httpx.Response(204)
        if request.method == "DELETE" and request.url.path.endswith(
            "/permissions/objects/"
        ):
            bodies.append(json.loads(request.content.decode()))
            return httpx.Response(204)
        raise AssertionError("Unexpected request")

    client = build_management_client(handler)
    permissions = client.list_management_role_permissions("role-1")
    assert permissions[0].content_type == "collection-items"

    created = client.upsert_management_role_permission("role-1", ROLE_PERMISSION_JSON)
    assert created.actions == ["read"]

    client.delete_management_role_permission("role-1", "collection-items")

    replaced = client.replace_management_role_permissions(
        "role-1", [ROLE_PERMISSION_JSON]
    )
    assert replaced[0].all_objects is True

    objects = client.list_management_permission_objects(
        "role-1", content_type="collection-items"
    )
    assert objects[0].object_key == "folder-1"

    added = client.add_management_permission_object("role-1", PERMISSION_OBJECT_JSON)
    assert added.content_type == "collection-items"
    assert added.object_key == "folder-1"

    client.delete_management_permission_object("role-1", PERMISSION_OBJECT_JSON)

    assert any("/permissions/batch/" in path for _, path in recorded)
    assert any(
        body.get("content_type") == "collection-items"
        for body in bodies
        if isinstance(body, dict)
    )


def test_upsert_management_role_permission_serializes_wire_shape():
    """The request body is forwarded verbatim: object-based grants carry
    ``all_objects``, non-object-based grants omit it entirely."""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        bodies.append(body)
        return httpx.Response(201, json=body)

    client = build_management_client(handler)

    structure = client.upsert_management_role_permission(
        "role-1", {"content_type": "collection-structure", "actions": ["read"]}
    )
    items = client.upsert_management_role_permission(
        "role-1",
        {"content_type": "collection-items", "actions": ["read"], "all_objects": True},
    )

    assert bodies[0] == {"content_type": "collection-structure", "actions": ["read"]}
    assert "all_objects" not in bodies[0]
    assert bodies[1] == {
        "content_type": "collection-items",
        "actions": ["read"],
        "all_objects": True,
    }

    # Non-object-based permissions come back with all_objects unset.
    assert structure.all_objects is None
    assert items.all_objects is True


def test_role_permission_accepts_null_all_objects():
    """Non-object-based content types return ``all_objects: null``; the model
    must parse that instead of requiring a boolean."""
    assert (
        RolePermission.model_validate(
            {"content_type": "collection-structure", "actions": ["read"]}
        ).all_objects
        is None
    )
    assert (
        RolePermission.model_validate(
            {
                "content_type": "collection-structure",
                "actions": ["read"],
                "all_objects": None,
            }
        ).all_objects
        is None
    )


def test_flux_role_crud_and_permissions():
    captured: list[str] = []
    bodies: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        if request.method == "GET" and request.url.path.endswith("/roles/"):
            payload = {
                "count": 1,
                "next": None,
                "previous": None,
                "results": [FLUX_ROLE_JSON],
            }
            return httpx.Response(200, json=payload)
        if request.method == "POST" and request.url.path.endswith(
            "/permissions/objects/"
        ):
            body = json.loads(request.content.decode())
            bodies.append(body)
            return httpx.Response(201)
        if request.method == "POST" and request.url.path.endswith(
            "/permissions/batch/"
        ):
            body = json.loads(request.content.decode())
            bodies.append(body)
            return httpx.Response(200, json=body)
        if request.method == "POST" and request.url.path.endswith("/permissions/"):
            body = json.loads(request.content.decode())
            bodies.append(body)
            return httpx.Response(201, json=FLUX_ROLE_PERMISSION_JSON | body)
        if request.method == "POST":
            return httpx.Response(201, json=FLUX_ROLE_JSON)
        if request.method == "GET" and request.url.path.endswith(
            "/permissions/objects/"
        ):
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "next": None,
                    "previous": None,
                    "results": [FLUX_PERMISSION_OBJECT_JSON],
                },
            )
        if request.method == "GET" and request.url.path.endswith("/permissions/"):
            return httpx.Response(200, json=[FLUX_ROLE_PERMISSION_JSON])
        if request.method == "GET":
            return httpx.Response(200, json=FLUX_ROLE_JSON)
        if request.method == "PUT":
            patch = json.loads(request.content.decode())
            return httpx.Response(200, json=FLUX_ROLE_JSON | patch)
        if request.method == "DELETE" and request.url.path.endswith(
            "/permissions/objects/"
        ):
            bodies.append(json.loads(request.content.decode()))
            return httpx.Response(204)
        if request.method == "DELETE":
            return httpx.Response(204)
        raise AssertionError("Unexpected request")

    client = build_management_client(handler)
    roles = client.list_flux_roles()
    assert roles.results[0].key == "flux-role-1"

    created = client.create_flux_role({"name": "Flux Readers"})
    assert created.name == "Flux Readers"

    detail = client.get_flux_role("flux-role-1")
    assert detail.description == "Read blog APIs"

    updated = client.update_flux_role("flux-role-1", {"description": "Updated Flux"})
    assert updated.description == "Updated Flux"

    perms = client.list_flux_role_permissions("flux-role-1")
    assert perms[0].content_type == "flux-apis"

    upserted = client.upsert_flux_role_permission(
        "flux-role-1", FLUX_ROLE_PERMISSION_JSON
    )
    assert upserted.actions == FLUX_ROLE_PERMISSION_JSON["actions"]

    client.delete_flux_role_permission("flux-role-1", "flux-apis")

    replaced = client.replace_flux_role_permissions(
        "flux-role-1", [FLUX_ROLE_PERMISSION_JSON]
    )
    assert replaced[0].all_objects is False

    objects = client.list_flux_permission_objects(
        "flux-role-1", content_type="flux-apis"
    )
    assert objects[0].object_key == "api-1"
    assert any(
        "/permissions/flux-api/roles/flux-role-1/permissions/objects/" in url
        and "content_type=flux-apis" in url
        for url in captured
    )

    added = client.add_flux_permission_object(
        "flux-role-1", FLUX_PERMISSION_OBJECT_JSON
    )
    assert added.content_type == "flux-apis"
    assert added.object_key == "api-1"

    client.delete_flux_permission_object("flux-role-1", FLUX_PERMISSION_OBJECT_JSON)

    client.delete_flux_role("flux-role-1")
    assert captured[0].endswith("/permissions/flux-api/roles/")
    assert captured[-1].endswith("/permissions/flux-api/roles/flux-role-1/")


def test_list_environments_handles_array():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[ENVIRONMENT_JSON])

    client = build_management_client(handler)
    envs = client.list_environments(ORG_KEY, PROJECT_KEY)
    assert envs[0].host == "prod.fxns.io"


def test_locale_crud_flow():
    captured: list[tuple[str, str]] = []
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path.endswith("/locales/"):
            return httpx.Response(200, json=[LOCALE_JSON])
        if request.method == "POST":
            bodies.append(json.loads(request.content.decode()))
            return httpx.Response(201, json=LOCALE_JSON)
        if request.method == "GET":
            return httpx.Response(200, json=LOCALE_JSON)
        if request.method == "PUT":
            update = json.loads(request.content.decode())
            bodies.append(update)
            return httpx.Response(200, json=LOCALE_JSON | update)
        if request.method == "DELETE":
            return httpx.Response(204)
        raise AssertionError("Unexpected locale request")

    client = build_management_client(handler)
    locales = client.list_locales()
    assert locales[0].code == "fr"

    created = client.create_locale(
        {"name": "Spanish", "code": "es", "is_default": False}
    )
    assert created.name == "Français"

    detail = client.get_locale("fr")
    assert detail.is_default is False

    updated = client.update_locale("fr", {"name": "French", "is_default": True})
    assert updated.name == "French"
    assert updated.is_default is True

    client.delete_locale("fr")
    assert captured[0][1].endswith("/locales/")
    assert captured[-1][0] == "DELETE"
    assert bodies[0]["code"] == "es"


def test_list_resources_returns_model():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        payload = {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [RESOURCE_JSON],
        }
        return httpx.Response(200, json=payload)

    client = build_management_client(handler)
    response = client.list_resources("folder-1")
    assert response.count == 1
    assert response.results[0].key == "resource-1"
    assert captured["path"] == "/v1/env123/folders/folder-1/resources/"


def test_create_resource_with_external_id():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode())
        resource_json = {**RESOURCE_JSON, "external_id": "ext-1"}
        return httpx.Response(201, json=resource_json)

    client = build_management_client(handler)
    result = client.create_resource(
        "folder-1", {"data": {"title": "Hello"}}, external_id="ext-1"
    )
    assert result.key == "resource-1"
    assert result.external_id == "ext-1"
    assert captured["body"]["external_id"] == "ext-1"
    assert captured["body"]["data"]["title"] == "Hello"
    # external_id goes in the body, not in query params
    assert "external_id=" not in captured["url"]


def test_upsert_resource_sends_put_with_external_id():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode())
        resource_json = {**RESOURCE_JSON, "external_id": "my-ext-id"}
        return httpx.Response(200, json=resource_json)

    client = build_management_client(handler)
    result = client.upsert_resource(
        "folder-1",
        {"data": {"title": "Upserted"}},
        external_id="my-ext-id",
    )
    assert captured["method"] == "PUT"
    assert captured["url"].endswith("/resources/?external_id=my-ext-id")
    assert captured["body"]["data"]["title"] == "Upserted"
    assert result.key == "resource-1"
    assert result.external_id == "my-ext-id"


def test_create_resource_without_external_id_omits_field_from_body():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(201, json=RESOURCE_JSON)

    client = build_management_client(handler)
    client.create_resource("folder-1", {"data": {"title": "Hello"}})
    assert "external_id" not in captured["body"]


def test_create_resource_does_not_mutate_original_payload():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json=RESOURCE_JSON)

    client = build_management_client(handler)
    original = {"data": {"title": "Hello"}}
    client.create_resource("folder-1", original, external_id="ext-1")
    # original dict must not be modified
    assert "external_id" not in original


def test_create_resource_kwarg_overrides_payload_external_id():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        resource_json = {**RESOURCE_JSON, "external_id": "from-kwarg"}
        return httpx.Response(201, json=resource_json)

    client = build_management_client(handler)
    result = client.create_resource(
        "folder-1",
        {"data": {"title": "Hello"}, "external_id": "from-body"},
        external_id="from-kwarg",
    )
    assert captured["body"]["external_id"] == "from-kwarg"
    assert result.external_id == "from-kwarg"


def test_upsert_resource_does_not_put_external_id_in_body():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        captured["url"] = str(request.url)
        resource_json = {**RESOURCE_JSON, "external_id": "ext-1"}
        return httpx.Response(200, json=resource_json)

    client = build_management_client(handler)
    client.upsert_resource(
        "folder-1",
        {"data": {"title": "Hello"}},
        external_id="ext-1",
    )
    # upsert sends external_id as query param, not in body
    assert "external_id" not in captured["body"]
    assert "external_id=ext-1" in captured["url"]


def test_upsert_resource_accepts_folder_object():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        resource_json = {**RESOURCE_JSON, "external_id": "ext-1"}
        return httpx.Response(200, json=resource_json)

    client = build_management_client(handler)
    folder = FolderSummary.model_validate(FOLDER_JSON)
    result = client.upsert_resource(
        folder,
        {"data": {"title": "Via object"}},
        external_id="ext-1",
    )
    assert "folder-1" in captured["url"]
    assert result.external_id == "ext-1"


def test_resource_summary_parses_external_id():
    resource_with_ext = {**RESOURCE_JSON, "external_id": "my-ext"}
    summary = ResourceSummary.model_validate(resource_with_ext)
    assert summary.external_id == "my-ext"

    summary_without = ResourceSummary.model_validate(RESOURCE_JSON)
    assert summary_without.external_id is None


def test_resource_summary_parses_without_external_id_field():
    """Backward compatibility: API responses without external_id field parse OK."""
    raw = {k: v for k, v in RESOURCE_JSON.items() if k != "external_id"}
    summary = ResourceSummary.model_validate(raw)
    assert summary.external_id is None


# ---------------------------------------------------------------------------
# batch_upsert_resources
# ---------------------------------------------------------------------------


def test_batch_upsert_resources_success():
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        ext_id = str(request.url).split("external_id=")[1].split("&")[0]
        resource_json = {**RESOURCE_JSON, "external_id": ext_id}
        call_count += 1
        return httpx.Response(200, json=resource_json)

    client = build_management_client(handler)
    items = [
        BatchUpsertItem(external_id=f"ext-{i}", payload={"title": f"Item {i}"})
        for i in range(3)
    ]
    result = client.batch_upsert_resources("folder-1", items)

    assert isinstance(result, BatchUpsertResult)
    assert result.success_count == 3
    assert result.failure_count == 0
    assert result.has_failures is False
    assert result.total == 3
    assert call_count == 3
    returned_ext_ids = {r.external_id for r in result.succeeded}
    assert returned_ext_ids == {"ext-0", "ext-1", "ext-2"}


def test_batch_upsert_resources_empty_list():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("handler should not be called")

    client = build_management_client(handler)
    result = client.batch_upsert_resources("folder-1", [])

    assert result.success_count == 0
    assert result.failure_count == 0
    assert result.total == 0
    assert result.has_failures is False


def test_batch_upsert_resources_partial_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        ext_id = str(request.url).split("external_id=")[1].split("&")[0]
        # Fail requests where external_id ends with "1" (index 1)
        if ext_id == "ext-1":
            return httpx.Response(
                400, json={"message": "Bad request", "error_code": "validation_error"}
            )
        resource_json = {**RESOURCE_JSON, "external_id": ext_id}
        return httpx.Response(200, json=resource_json)

    client = build_management_client(handler)
    items = [
        BatchUpsertItem(external_id=f"ext-{i}", payload={"title": f"Item {i}"})
        for i in range(3)
    ]
    result = client.batch_upsert_resources("folder-1", items)

    assert result.success_count == 2
    assert result.failure_count == 1
    assert result.has_failures is True
    assert len(result.failed) == 1
    error = result.failed[0]
    assert isinstance(error, BatchItemError)
    assert error.external_id == "ext-1"
    assert isinstance(error.exception, FoxnoseAPIError)
    assert error.exception.status_code == 400


def test_batch_upsert_resources_fail_fast():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json={"message": "Bad request", "error_code": "validation_error"}
        )

    client = build_management_client(handler)
    items = [
        BatchUpsertItem(external_id=f"ext-{i}", payload={"title": f"Item {i}"})
        for i in range(5)
    ]
    with pytest.raises(FoxnoseAPIError) as exc_info:
        client.batch_upsert_resources("folder-1", items, fail_fast=True)
    assert exc_info.value.status_code == 400


def test_batch_upsert_resources_max_concurrency():
    import threading

    peak = 0
    current = 0
    lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal peak, current
        with lock:
            current += 1
            if current > peak:
                peak = current
        import time

        time.sleep(0.05)
        with lock:
            current -= 1
        ext_id = str(request.url).split("external_id=")[1].split("&")[0]
        return httpx.Response(200, json={**RESOURCE_JSON, "external_id": ext_id})

    client = build_management_client(handler)
    items = [
        BatchUpsertItem(external_id=f"ext-{i}", payload={"title": f"Item {i}"})
        for i in range(6)
    ]
    result = client.batch_upsert_resources("folder-1", items, max_concurrency=2)
    assert result.success_count == 6
    assert peak <= 2


def test_batch_upsert_resources_progress_callback():
    def handler(request: httpx.Request) -> httpx.Response:
        ext_id = str(request.url).split("external_id=")[1].split("&")[0]
        return httpx.Response(200, json={**RESOURCE_JSON, "external_id": ext_id})

    progress_calls: list[tuple[int, int]] = []

    client = build_management_client(handler)
    items = [
        BatchUpsertItem(external_id=f"ext-{i}", payload={"title": f"Item {i}"})
        for i in range(3)
    ]
    result = client.batch_upsert_resources(
        "folder-1",
        items,
        on_progress=lambda done, total: progress_calls.append((done, total)),
    )
    assert result.success_count == 3
    assert len(progress_calls) == 3
    # All calls should have total=3
    assert all(total == 3 for _, total in progress_calls)
    # Completed counts should cover 1, 2, 3
    completed_values = sorted(done for done, _ in progress_calls)
    assert completed_values == [1, 2, 3]


def test_batch_upsert_resources_rejects_zero_concurrency():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=RESOURCE_JSON)

    client = build_management_client(handler)
    items = [BatchUpsertItem(external_id="ext-1", payload={"title": "Item"})]
    with pytest.raises(ValueError, match="max_concurrency must be at least 1"):
        client.batch_upsert_resources("folder-1", items, max_concurrency=0)


def test_publish_revision_uses_nested_path():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        return httpx.Response(200, json=REVISION_JSON)

    client = build_management_client(handler)
    revision = client.publish_revision("folder-1", "resource-1", "rev-1")
    assert revision.key == "rev-1"
    assert (
        captured["path"]
        == "/v1/env123/folders/folder-1/resources/resource-1/revisions/rev-1/publish/"
    )


def test_get_revision_data_returns_dict():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"title": "Sample"})

    client = build_management_client(handler)
    data = client.get_revision_data("folder-1", "resource-1", "rev-2")
    assert data["title"] == "Sample"


def test_list_components_and_versions():
    recorded: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(str(request.url))
        if request.url.path.endswith("/components/"):
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "next": None,
                    "previous": None,
                    "results": [COMPONENT_JSON],
                },
            )
        return httpx.Response(
            200,
            json={
                "count": 1,
                "next": None,
                "previous": None,
                "results": [VERSION_JSON],
            },
        )

    client = build_management_client(handler)
    components = client.list_components()
    assert components.results[0].key == "component-1"
    versions = client.list_component_versions("component-1")
    assert versions.results[0].key == "ver-1"
    assert recorded[0].endswith("/components/")
    assert recorded[1].endswith("/components/component-1/model/versions/")


def test_create_component_version_with_copy():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(201, json=VERSION_JSON)

    client = build_management_client(handler)
    version = client.create_component_version(
        "component-1", {"name": "Draft"}, copy_from="ver-0"
    )
    assert version.key == "ver-1"
    assert "copy_from=ver-0" in captured["url"]
    assert captured["body"]["name"] == "Draft"


def test_publish_component_version_and_fields():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.setdefault("paths", []).append(str(request.url))
        if request.url.path.endswith("/publish/"):
            return httpx.Response(
                200, json=VERSION_JSON | {"published_at": "2024-01-11T00:00:00Z"}
            )
        return httpx.Response(
            200,
            json={"count": 1, "next": None, "previous": None, "results": [FIELD_JSON]},
        )

    client = build_management_client(handler)
    published = client.publish_component_version("component-1", "ver-1")
    assert published.published_at is not None
    fields = client.list_component_fields(
        "component-1", "ver-1", params={"path": "title"}
    )
    assert fields.results[0].path == "title"
    assert captured["paths"][0].endswith(
        "/components/component-1/model/versions/ver-1/publish/"
    )
    assert "path=title" in captured["paths"][1]


def test_update_component_field_uses_field_endpoint():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json=FIELD_JSON | {"name": "Updated"})

    client = build_management_client(handler)
    field = client.update_component_field(
        "component-1", "ver-1", "title", {"name": "Updated"}
    )
    assert field.name == "Updated"
    assert (
        "/components/component-1/model/versions/ver-1/schema/tree/field/"
        in captured["url"]
    )
    assert "path=title" in captured["url"]


def test_folder_version_and_field_management():
    captured: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        if request.method == "GET" and request.url.path.endswith("/schema/tree/"):
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "next": None,
                    "previous": None,
                    "results": [FIELD_JSON],
                },
            )
        if request.method == "POST" and request.url.path.endswith("/schema/tree/"):
            body = json.loads(request.content.decode())
            return httpx.Response(201, json=FIELD_JSON | {"name": body["name"]})
        if request.method == "POST" and request.url.path.endswith(
            "/schema/tree/field/"
        ):
            body = json.loads(request.content.decode())
            return httpx.Response(200, json=FIELD_JSON | {"name": body["name"]})
        return httpx.Response(200, json=VERSION_JSON)

    client = build_management_client(handler)
    version = client.create_folder_version("folder-1", {"name": "Draft"})
    assert version.key == "ver-1"

    fields = client.list_folder_fields("folder-1", "ver-1")
    assert fields.results[0].key == "title"

    created = client.create_folder_field(
        "folder-1", "ver-1", {"name": "Title", "key": "title"}
    )
    assert created.name == "Title"
    assert captured[0].endswith("/folders/folder-1/model/versions/")
    assert "/folders/folder-1/model/versions/ver-1/schema/tree/" in captured[1]


def test_add_api_folder_supports_route_descriptions():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["method"] = request.method
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            201,
            json=API_FOLDER_JSON | captured["body"],
        )

    client = build_management_client(handler)
    added = client.add_api_folder(
        "api-1",
        "folder-1",
        allowed_methods=[],
        description_get_one="Get one article",
        description_get_many="List articles",
        description_search="Search articles",
        description_schema="",
    )
    assert captured["method"] == "POST"
    assert captured["path"] == "/v1/env123/api/api-1/folders/"
    assert captured["body"]["folder"] == "folder-1"
    assert captured["body"]["allowed_methods"] == []
    assert captured["body"]["description_schema"] == ""
    assert added.description_get_one == "Get one article"
    assert added.description_get_many == "List articles"
    assert added.description_search == "Search articles"
    assert added.description_schema == ""


def test_update_api_folder_supports_route_descriptions():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["method"] = request.method
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json=API_FOLDER_JSON | captured["body"],
        )

    client = build_management_client(handler)
    updated = client.update_api_folder(
        "api-1",
        "folder-1",
        allowed_methods=["get_many"],
        description_get_one="",
        description_get_many="Public feed",
        description_search="Search public feed",
        description_schema="Read feed schema",
    )
    assert captured["method"] == "PUT"
    assert captured["path"] == "/v1/env123/api/api-1/folders/folder-1/"
    assert captured["body"]["allowed_methods"] == ["get_many"]
    assert captured["body"]["description_get_one"] == ""
    assert updated.description_get_one == ""
    assert updated.description_get_many == "Public feed"
    assert updated.description_search == "Search public feed"
    assert updated.description_schema == "Read feed schema"


def test_create_api_passes_agent_and_cors_fields_and_parses_response():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["method"] = request.method
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            201,
            json={
                "key": "api-1",
                "environment": "env123",
                "created_at": "2026-07-23T00:00:00Z",
                **captured["body"],
                # A field this SDK version does not model yet (forward-compat):
                "some_future_flag": True,
            },
        )

    client = build_management_client(handler)
    api = client.create_api(
        {
            "name": "Storefront",
            "prefix": "shop",
            "is_auth_required": False,
            "mcp_enabled": False,
            "router_introspection_enabled": True,
            "cors_origins": ["*"],
        }
    )

    # Payload passes through unchanged.
    assert captured["method"] == "POST"
    assert captured["path"] == "/v1/env123/api/"
    assert captured["body"]["cors_origins"] == ["*"]
    assert captured["body"]["mcp_enabled"] is False
    assert captured["body"]["router_introspection_enabled"] is True

    # Response parses the new typed fields, and ignores unknown future fields.
    assert api.cors_origins == ["*"]
    assert api.mcp_enabled is False
    assert api.router_introspection_enabled is True
    assert not hasattr(api, "some_future_flag")


def test_update_api_passes_agent_and_cors_fields():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["method"] = request.method
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "key": "api-1",
                "name": "Storefront",
                "prefix": "shop",
                "environment": "env123",
                "is_auth_required": False,
                "created_at": "2026-07-23T00:00:00Z",
                **captured["body"],
            },
        )

    client = build_management_client(handler)
    api = client.update_api(
        "api-1",
        {
            "mcp_enabled": False,
            "router_introspection_enabled": True,
            "cors_origins": ["https://app.example.com"],
        },
    )
    assert captured["method"] == "PUT"
    assert captured["path"] == "/v1/env123/api/api-1/"
    assert captured["body"]["mcp_enabled"] is False
    assert captured["body"]["router_introspection_enabled"] is True
    assert captured["body"]["cors_origins"] == ["https://app.example.com"]
    assert api.mcp_enabled is False
    assert api.router_introspection_enabled is True
    assert api.cors_origins == ["https://app.example.com"]


def test_api_info_defaults_when_server_omits_new_fields():
    # Older servers won't send the new fields; the model must still parse with
    # sensible defaults (CORS off, agent features on).
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "key": "api-1",
                "name": "Legacy API",
                "prefix": "v1",
                "environment": "env123",
                "is_auth_required": True,
                "created_at": "2026-01-01T00:00:00Z",
            },
        )

    client = build_management_client(handler)
    api = client.get_api("api-1")
    assert api.cors_origins == []
    assert api.mcp_enabled is True
    assert api.router_introspection_enabled is True


def test_flux_client_builds_paths_correctly():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.setdefault("paths", []).append(request.url.path)
        if request.url.path.endswith("/_router"):
            return httpx.Response(200, json={"api": "blog", "routes": []})
        if request.url.path.endswith("/_schema"):
            return httpx.Response(
                200,
                json={
                    "json_schema": {"type": "object"},
                    "searchable_fields": ["title"],
                    "non_searchable_fields": [],
                    "path": "/blog/articles",
                    "actions": ["get_many", "get_one"],
                },
            )
        return httpx.Response(200, json={"results": []})

    flux = FluxClient(
        base_url="https://env.fxns.io",
        api_prefix="blog",
        auth=SimpleKeyAuth("pub", "secret"),
    )
    flux._transport = HttpTransport(  # type: ignore[attr-defined]
        config=FoxnoseConfig(base_url="https://env.fxns.io"),
        auth=SimpleKeyAuth("pub", "secret"),
        sync_client=httpx.Client(
            base_url="https://env.fxns.io", transport=httpx.MockTransport(handler)
        ),
    )
    flux.list_resources("articles")
    flux.search("articles", body={"where": {"$": {"all_of": []}}})
    router = flux.get_router()
    schema = flux.get_schema("articles")
    assert router["api"] == "blog"
    assert schema["path"] == "/blog/articles"
    assert captured["paths"] == [
        "/blog/articles",
        "/blog/articles/_search",
        "/blog/_router",
        "/blog/articles/_schema",
    ]


def test_flux_create_and_update_resource():
    calls: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            (request.method, request.url.path, json.loads(request.content.decode()))
        )
        return httpx.Response(
            201,
            json={
                "resource_key": "res_1",
                "revision_key": "rev_1",
                "write_units": 1,
                "published": True,
            },
        )

    flux = _build_flux_client(handler)
    created = flux.create_resource("articles", {"title": "Hi"}, key="ext-1")
    assert created["resource_key"] == "res_1"
    assert created["published"] is True
    flux.update_resource("users/usr_1/memories", "res_1", {"title": "Bye"})

    assert calls[0] == (
        "POST",
        "/v1/articles/",
        {"data": {"title": "Hi"}, "key": "ext-1"},
    )
    assert calls[1] == (
        "PUT",
        "/v1/users/usr_1/memories/res_1/",
        {"data": {"title": "Bye"}},
    )


def test_flux_create_conflict_raises_typed_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={
                "message": "dup",
                "error_code": "external_id_conflict",
                "detail": None,
            },
        )

    flux = _build_flux_client(handler)
    with pytest.raises(ExternalIdConflict):
        flux.create_resource("articles", {"title": "Hi"}, key="dup")


def test_flux_update_502_is_not_retried():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            502,
            json={
                "error_code": "upstream_error",
                "message": "Upstream write failed",
                "detail": None,
            },
        )

    flux = _build_flux_client(handler)
    with pytest.raises(UpstreamError):
        flux.update_resource("articles", "res_1", {"title": "x"})
    assert calls["n"] == 1  # exactly one attempt; a write 502 is never retried


def test_flux_write_transport_error_is_not_retried():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("boom", request=request)

    flux = _build_flux_client(handler)
    with pytest.raises(FoxnoseTransportError):
        flux.create_resource("articles", {"title": "Hi"})
    assert calls["n"] == 1  # single attempt; a write transport error is never retried


# ---------------------------------------------------------------------------
# _resolve_key unit tests
# ---------------------------------------------------------------------------


def test_resolve_key_with_string():
    assert _resolve_key("some-key") == "some-key"


def test_resolve_key_with_model_object():
    folder = FolderSummary.model_validate(FOLDER_JSON)
    assert _resolve_key(folder) == "folder-1"


def test_resolve_key_raises_for_object_without_key():
    class NoKey:
        pass

    with pytest.raises(TypeError, match="object with a 'key' attribute"):
        _resolve_key(NoKey())  # type: ignore[arg-type]


def test_resolve_key_raises_for_non_string_key():
    class BadKey:
        key = 42

    with pytest.raises(TypeError, match="'key' to be a string"):
        _resolve_key(BadKey())  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# payload coercion helpers
# ---------------------------------------------------------------------------


def test_coerce_list_payload_handles_none_dict_and_scalar():
    assert _coerce_list_payload(None) == []
    assert _coerce_list_payload({"content_type": "flux-apis"}) == [
        {"content_type": "flux-apis"}
    ]
    assert _coerce_list_payload("single-item") == ["single-item"]


def test_coerce_permission_object_payload_handles_mapping_and_object_alias():
    payload = _coerce_permission_object_payload(
        {"content_type": "flux-apis", "object": "api-1"},
        {"content_type": "flux-apis", "object_key": "ignored"},
    )
    assert payload["content_type"] == "flux-apis"
    assert payload["object_key"] == "api-1"


def test_coerce_permission_object_payload_falls_back_to_request_object():
    payload = _coerce_permission_object_payload(
        None,
        {"content_type": "flux-apis", "object": "api-2"},
    )
    assert payload == {"content_type": "flux-apis", "object_key": "api-2"}


# ---------------------------------------------------------------------------
# Model objects as identifiers (sync client)
# ---------------------------------------------------------------------------


def test_list_resources_accepts_folder_object():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        payload = {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [RESOURCE_JSON],
        }
        return httpx.Response(200, json=payload)

    client = build_management_client(handler)
    folder = FolderSummary.model_validate(FOLDER_JSON)
    response = client.list_resources(folder)
    assert response.count == 1
    assert captured["path"] == "/v1/env123/folders/folder-1/resources/"


def test_get_revision_accepts_model_objects():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        return httpx.Response(200, json=REVISION_JSON)

    client = build_management_client(handler)
    folder = FolderSummary.model_validate(FOLDER_JSON)
    resource = ResourceSummary.model_validate(RESOURCE_JSON)
    revision = RevisionSummary.model_validate(REVISION_JSON)
    result = client.get_revision(folder, resource, revision)
    assert result.key == "rev-1"
    assert (
        captured["path"]
        == "/v1/env123/folders/folder-1/resources/resource-1/revisions/rev-1/"
    )


def test_create_resource_accepts_folder_object():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(201, json=RESOURCE_JSON)

    client = build_management_client(handler)
    folder = FolderSummary.model_validate(FOLDER_JSON)
    result = client.create_resource(folder, {"data": {"title": "Hello"}})
    assert result.key == "resource-1"
    assert "/folders/folder-1/resources/" in captured["url"]


# ---------------------------------------------------------------------------
# Vector search models — validation tests
# ---------------------------------------------------------------------------


def test_search_mode_enum_values():
    assert SearchMode.TEXT.value == "text"
    assert SearchMode.VECTOR.value == "vector"
    assert SearchMode.VECTOR_BOOSTED.value == "vector_boosted"
    assert SearchMode.HYBRID.value == "hybrid"
    # str subclass
    assert isinstance(SearchMode.TEXT, str)
    assert SearchMode.TEXT == "text"


def test_vector_search_defaults():
    vs = VectorSearch(query="hello")
    assert vs.top_k == 10
    assert vs.fields is None
    assert vs.similarity_threshold is None


def test_vector_search_top_k_validation():
    with pytest.raises(ValueError, match="top_k must be >= 1"):
        VectorSearch(query="hello", top_k=0)


def test_vector_search_threshold_validation():
    with pytest.raises(ValueError, match="between 0.0 and 1.0"):
        VectorSearch(query="hello", similarity_threshold=1.5)
    with pytest.raises(ValueError, match="between 0.0 and 1.0"):
        VectorSearch(query="hello", similarity_threshold=-0.1)


def test_vector_search_nan_threshold():
    with pytest.raises(ValueError, match="finite"):
        VectorSearch(query="hello", similarity_threshold=float("nan"))


def test_vector_field_search_empty_vector():
    with pytest.raises(ValueError, match="must not be empty"):
        VectorFieldSearch(field="embedding", query_vector=[])


def test_vector_field_search_nan_in_vector():
    with pytest.raises(ValueError, match="finite"):
        VectorFieldSearch(field="embedding", query_vector=[1.0, float("nan"), 3.0])


def test_vector_field_search_inf_in_vector():
    with pytest.raises(ValueError, match="finite"):
        VectorFieldSearch(field="embedding", query_vector=[float("inf"), 2.0])


def test_vector_field_search_top_k_validation():
    with pytest.raises(ValueError, match="top_k must be >= 1"):
        VectorFieldSearch(field="emb", query_vector=[1.0], top_k=0)


def test_vector_boost_config_max_boost_results_validation():
    with pytest.raises(ValueError, match="max_boost_results must be >= 1"):
        VectorBoostConfig(max_boost_results=0)


def test_vector_boost_config_defaults():
    cfg = VectorBoostConfig()
    assert cfg.boost_factor == 1.5
    assert cfg.max_boost_results == 20
    assert cfg.similarity_threshold is None


def test_vector_boost_config_factor_validation():
    with pytest.raises(ValueError, match="must be > 0"):
        VectorBoostConfig(boost_factor=0)
    with pytest.raises(ValueError, match="must be > 0"):
        VectorBoostConfig(boost_factor=-1)


def test_vector_boost_config_nan_factor():
    with pytest.raises(ValueError, match="finite"):
        VectorBoostConfig(boost_factor=float("nan"))


def test_vector_boost_config_threshold_range():
    with pytest.raises(ValueError, match="between 0.0 and 1.0"):
        VectorBoostConfig(similarity_threshold=2.0)


def test_hybrid_config_defaults():
    cfg = HybridConfig()
    assert cfg.vector_weight == 0.6
    assert cfg.text_weight == 0.4
    assert cfg.rerank_results is True


def test_hybrid_config_weights_must_sum_to_one():
    with pytest.raises(ValueError, match="must equal 1.0"):
        HybridConfig(vector_weight=0.3, text_weight=0.3)


def test_hybrid_config_nan_weight():
    with pytest.raises(ValueError, match="finite"):
        HybridConfig(vector_weight=float("nan"), text_weight=0.4)


def test_hybrid_config_out_of_range_weight():
    with pytest.raises(ValueError, match="between 0.0 and 1.0"):
        HybridConfig(vector_weight=1.5, text_weight=-0.5)


# ---------------------------------------------------------------------------
# SearchRequest — cross-field validation tests
# ---------------------------------------------------------------------------


def test_search_request_text_mode_rejects_vector_search():
    with pytest.raises(ValueError, match="not allowed in text"):
        SearchRequest(
            search_mode=SearchMode.TEXT,
            vector_search=VectorSearch(query="hello"),
        )


def test_search_request_text_mode_rejects_vector_field_search():
    with pytest.raises(ValueError, match="not allowed in text"):
        SearchRequest(
            search_mode=SearchMode.TEXT,
            vector_field_search=VectorFieldSearch(field="emb", query_vector=[1.0]),
        )


def test_search_request_text_mode_rejects_boost_config():
    with pytest.raises(ValueError, match="not allowed in text"):
        SearchRequest(
            search_mode=SearchMode.TEXT,
            vector_boost_config=VectorBoostConfig(),
        )


def test_search_request_text_mode_rejects_hybrid_config():
    with pytest.raises(ValueError, match="not allowed in text"):
        SearchRequest(
            search_mode=SearchMode.TEXT,
            hybrid_config=HybridConfig(),
        )


def test_search_request_mutual_exclusion():
    with pytest.raises(ValueError, match="mutually exclusive"):
        SearchRequest(
            search_mode=SearchMode.VECTOR,
            vector_search=VectorSearch(query="hello"),
            vector_field_search=VectorFieldSearch(field="emb", query_vector=[1.0]),
        )


def test_search_request_vector_mode_requires_vector_config():
    with pytest.raises(ValueError, match="requires vector_search"):
        SearchRequest(search_mode=SearchMode.VECTOR)


def test_search_request_vector_mode_rejects_boost_config():
    with pytest.raises(ValueError, match="not allowed in vector"):
        SearchRequest(
            search_mode=SearchMode.VECTOR,
            vector_search=VectorSearch(query="hello"),
            vector_boost_config=VectorBoostConfig(),
        )


def test_search_request_vector_mode_rejects_hybrid_config():
    with pytest.raises(ValueError, match="not allowed in vector"):
        SearchRequest(
            search_mode=SearchMode.VECTOR,
            vector_search=VectorSearch(query="hello"),
            hybrid_config=HybridConfig(),
        )


def test_search_request_hybrid_mode_rejects_vector_field_search():
    with pytest.raises(ValueError, match="not allowed in hybrid"):
        SearchRequest(
            search_mode=SearchMode.HYBRID,
            find_text={"query": "test"},
            vector_field_search=VectorFieldSearch(field="emb", query_vector=[1.0]),
        )


def test_search_request_hybrid_mode_requires_vector_search():
    with pytest.raises(ValueError, match="requires vector_search"):
        SearchRequest(
            search_mode=SearchMode.HYBRID,
            find_text={"query": "test"},
        )


def test_search_request_hybrid_mode_requires_text():
    with pytest.raises(ValueError, match="requires find_text"):
        SearchRequest(
            search_mode=SearchMode.HYBRID,
            vector_search=VectorSearch(query="hello"),
        )


def test_search_request_hybrid_rejects_boost_config():
    with pytest.raises(ValueError, match="not allowed in hybrid"):
        SearchRequest(
            search_mode=SearchMode.HYBRID,
            find_text={"query": "test"},
            vector_search=VectorSearch(query="hello"),
            hybrid_config=HybridConfig(),
            vector_boost_config=VectorBoostConfig(),
        )


def test_search_request_boosted_mode_requires_text():
    with pytest.raises(ValueError, match="requires find_text"):
        SearchRequest(
            search_mode=SearchMode.VECTOR_BOOSTED,
            vector_search=VectorSearch(query="hello"),
            vector_boost_config=VectorBoostConfig(),
        )


def test_search_request_boosted_mode_requires_vector():
    with pytest.raises(ValueError, match="requires vector_search"):
        SearchRequest(
            search_mode=SearchMode.VECTOR_BOOSTED,
            find_text={"query": "test"},
            vector_boost_config=VectorBoostConfig(),
        )


def test_search_request_boosted_rejects_hybrid_config():
    with pytest.raises(ValueError, match="not allowed in vector_boosted"):
        SearchRequest(
            search_mode=SearchMode.VECTOR_BOOSTED,
            find_text={"query": "test"},
            vector_search=VectorSearch(query="hello"),
            vector_boost_config=VectorBoostConfig(),
            hybrid_config=HybridConfig(),
        )


def test_search_request_valid_text_mode():
    req = SearchRequest(find_text={"query": "test"})
    assert req.search_mode == SearchMode.TEXT


def test_search_request_valid_vector_mode():
    req = SearchRequest(
        search_mode=SearchMode.VECTOR,
        vector_search=VectorSearch(query="hello"),
    )
    dumped = req.model_dump(exclude_none=True)
    assert dumped["search_mode"] == "vector"
    assert dumped["vector_search"]["query"] == "hello"
    assert "vector_field_search" not in dumped
    assert "hybrid_config" not in dumped


def test_search_request_valid_hybrid_mode():
    req = SearchRequest(
        search_mode=SearchMode.HYBRID,
        find_text={"query": "test"},
        vector_search=VectorSearch(query="hello"),
        hybrid_config=HybridConfig(vector_weight=0.7, text_weight=0.3),
    )
    dumped = req.model_dump(exclude_none=True)
    assert dumped["search_mode"] == "hybrid"
    assert dumped["hybrid_config"]["vector_weight"] == 0.7


def test_search_request_extra_allow_forwards_unknown():
    req = SearchRequest(
        find_text={"query": "test"},
        where={"category": "news"},  # type: ignore[call-arg]
        sort="-published_at",  # type: ignore[call-arg]
    )
    dumped = req.model_dump(exclude_none=True)
    assert dumped["where"] == {"category": "news"}
    assert dumped["sort"] == "-published_at"


# ---------------------------------------------------------------------------
# FluxClient vector search — integration tests
# ---------------------------------------------------------------------------


def _build_flux_client(handler: Callable[..., httpx.Response]) -> FluxClient:
    client = FluxClient(
        base_url="https://env.fxns.io",
        api_prefix="v1",
        auth=SimpleKeyAuth("pub", "secret"),
    )
    client._transport = HttpTransport(
        config=FoxnoseConfig(base_url="https://env.fxns.io"),
        auth=SimpleKeyAuth("pub", "secret"),
        sync_client=httpx.Client(
            base_url="https://env.fxns.io",
            transport=httpx.MockTransport(handler),
        ),
    )
    return client


SEARCH_RESPONSE = {"results": [], "count": 0, "next": None}


def test_flux_vector_search_sends_correct_body():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.vector_search("articles", query="semantic query", top_k=5)
    assert captured["path"] == "/v1/articles/_search"
    assert captured["body"]["search_mode"] == "vector"
    assert captured["body"]["vector_search"]["query"] == "semantic query"
    assert captured["body"]["vector_search"]["top_k"] == 5
    assert "vector_field_search" not in captured["body"]


def test_flux_vector_field_search_sends_correct_body():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.vector_field_search(
        "articles",
        field="speaker_embedding",
        query_vector=[0.1, 0.2, 0.3],
        similarity_threshold=0.8,
    )
    body = captured["body"]
    assert body["search_mode"] == "vector"
    assert body["vector_field_search"]["field"] == "speaker_embedding"
    assert body["vector_field_search"]["query_vector"] == [0.1, 0.2, 0.3]
    assert body["vector_field_search"]["similarity_threshold"] == 0.8


def test_flux_hybrid_search_sends_correct_body():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.hybrid_search(
        "articles",
        query="semantic query",
        find_text={"query": "keyword"},
        vector_weight=0.7,
        text_weight=0.3,
    )
    body = captured["body"]
    assert body["search_mode"] == "hybrid"
    assert body["find_text"] == {"query": "keyword"}
    assert body["vector_search"]["query"] == "semantic query"
    assert body["hybrid_config"]["vector_weight"] == 0.7
    assert body["hybrid_config"]["text_weight"] == 0.3


def test_flux_boosted_search_sends_correct_body():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.boosted_search(
        "articles",
        find_text={"query": "keyword"},
        query="semantic boost",
        boost_factor=2.0,
        max_boost_results=10,
    )
    body = captured["body"]
    assert body["search_mode"] == "vector_boosted"
    assert body["find_text"] == {"query": "keyword"}
    assert body["vector_search"]["query"] == "semantic boost"
    assert body["vector_boost_config"]["boost_factor"] == 2.0
    assert body["vector_boost_config"]["max_boost_results"] == 10


def test_flux_boosted_search_with_custom_embedding():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.boosted_search(
        "articles",
        find_text={"query": "keyword"},
        field="emb",
        query_vector=[0.1, 0.2],
    )
    body = captured["body"]
    assert body["vector_field_search"]["field"] == "emb"
    assert "vector_search" not in body


def test_flux_boosted_search_requires_embedding_params():
    flux = _build_flux_client(lambda r: httpx.Response(200, json=SEARCH_RESPONSE))
    with pytest.raises(ValueError, match="Provide either"):
        flux.boosted_search("articles", find_text={"query": "keyword"})


def test_flux_vector_search_extra_body():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.vector_search(
        "articles",
        query="hello",
        where={"category": "tech"},
        sort="-score",
    )
    body = captured["body"]
    assert body["where"] == {"category": "tech"}
    assert body["sort"] == "-score"


def test_flux_boosted_search_rejects_both_query_and_field():
    flux = _build_flux_client(lambda r: httpx.Response(200, json=SEARCH_RESPONSE))
    with pytest.raises(ValueError, match="not both"):
        flux.boosted_search(
            "articles",
            find_text={"query": "keyword"},
            query="auto query",
            field="emb",
            query_vector=[0.1],
        )


def test_flux_extra_body_rejects_conflicting_keys():
    flux = _build_flux_client(lambda r: httpx.Response(200, json=SEARCH_RESPONSE))
    with pytest.raises(ValueError, match="conflict with SearchRequest"):
        flux.vector_search(
            "articles",
            query="hello",
            search_mode="text",  # conflicts with validated field
        )


def test_flux_search_backward_compatible():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.search("articles", body={"find_text": {"query": "old style"}, "limit": 5})
    assert captured["body"] == {"find_text": {"query": "old style"}, "limit": 5}


# ---------------------------------------------------------------------------
# `search()` query params (truncate_text) and `query_params` on the four
# search wrappers.
# ---------------------------------------------------------------------------


def test_flux_search_sends_truncate_text_in_query_string_not_body():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.search(
        "articles",
        body={"find_text": {"query": "hello"}},
        params={"truncate_text": 50},
    )
    assert captured["query"] == {"truncate_text": "50"}
    assert "truncate_text" not in captured["body"]


def test_flux_vector_search_forwards_query_params_to_query_string():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.vector_search(
        "articles",
        query="hello",
        query_params={"truncate_text": 50},
    )
    assert captured["query"] == {"truncate_text": "50"}


def test_flux_vector_field_search_forwards_query_params_to_query_string():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.vector_field_search(
        "articles",
        field="emb",
        query_vector=[0.1, 0.2],
        query_params={"truncate_text": 50},
    )
    assert captured["query"] == {"truncate_text": "50"}


def test_flux_hybrid_search_forwards_query_params_to_query_string():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.hybrid_search(
        "articles",
        query="hello",
        find_text={"query": "hello"},
        query_params={"truncate_text": 50},
    )
    assert captured["query"] == {"truncate_text": "50"}


def test_flux_boosted_search_forwards_query_params_to_query_string():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.boosted_search(
        "articles",
        find_text={"query": "keyword"},
        query="hello",
        query_params={"truncate_text": 50},
    )
    assert captured["query"] == {"truncate_text": "50"}


def test_merge_extra_rejects_truncate_text_and_names_query_params():
    flux = _build_flux_client(lambda r: httpx.Response(200, json=SEARCH_RESPONSE))
    with pytest.raises(ValueError, match="query_params"):
        flux.vector_search("articles", query="hello", truncate_text=50)


def test_flux_vector_search_params_extra_body_still_lands_in_body():
    """Regression pin: a caller already passing `params={...}` as a body extra
    (collected via **extra_body, since `vector_search` has no `params`
    keyword) must keep landing in the JSON body unchanged. `query_params` is
    additive and must not reroute a pre-existing `params` extra to the query
    string.
    """
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flux.vector_search(
        "articles",
        query="hello",
        params={"some": "value"},
    )
    assert captured["body"]["params"] == {"some": "value"}
    assert captured["query"] == {}


# ---------------------------------------------------------------------------
# Cross-parent (flat) address path-construction pins.
#
# These prove the SDK builds the URL for a fully-flat and a partially-flat
# collection path correctly. They do NOT prove the server serves a given
# read method at that level -- that is a server-side contract (see the two
# `read_methods` discrepancies raised with the API team).
# ---------------------------------------------------------------------------


def test_flux_builds_fully_flat_path_for_list_get_search_schema():
    captured: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.url.path)
        if request.url.path.endswith("/_schema"):
            return httpx.Response(
                200,
                json={
                    "json_schema": {"type": "object"},
                    "searchable_fields": [],
                    "non_searchable_fields": [],
                    "path": "/v1/realty/accounts/listings/photos",
                    "actions": [],
                },
            )
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    flat_path = "realty/accounts/listings/photos"
    flux.list_resources(flat_path)
    flux.get_resource(flat_path, "photo-1")
    flux.search(flat_path, body={"find_text": {"query": "x"}})
    flux.get_schema(flat_path)
    assert captured == [
        "/v1/realty/accounts/listings/photos",
        "/v1/realty/accounts/listings/photos/photo-1",
        "/v1/realty/accounts/listings/photos/_search",
        "/v1/realty/accounts/listings/photos/_schema",
    ]


def test_flux_builds_partially_flat_path_for_list_get_search_schema():
    captured: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.url.path)
        if request.url.path.endswith("/_schema"):
            return httpx.Response(
                200,
                json={
                    "json_schema": {"type": "object"},
                    "searchable_fields": [],
                    "non_searchable_fields": [],
                    "path": "/v1/realty/accounts/{accounts_key}/listings/photos",
                    "actions": [],
                },
            )
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)
    partial_path = "realty/accounts/acc-1/listings/photos"
    flux.list_resources(partial_path)
    flux.get_resource(partial_path, "photo-1")
    flux.search(partial_path, body={"find_text": {"query": "x"}})
    flux.get_schema(partial_path)
    assert captured == [
        "/v1/realty/accounts/acc-1/listings/photos",
        "/v1/realty/accounts/acc-1/listings/photos/photo-1",
        "/v1/realty/accounts/acc-1/listings/photos/_search",
        "/v1/realty/accounts/acc-1/listings/photos/_schema",
    ]


# ---------------------------------------------------------------------------
# APIFolderSummary / cross-parent connection shape.
# ---------------------------------------------------------------------------

PRODUCTION_CONNECTION_JSON = {
    "folder": "9wjjtw76dyj0",
    "api": "949sr5xz7kcj",
    "created_at": "2026-08-01T06:43:11.331505-05:00",
    "allowed_methods": ["get_one", "get_many"],
    "description_get_one": "Returns one resource by id.",
    "description_get_many": "Returns a paginated list of resources.",
    "description_search": "Searches resources by filters.",
    "description_schema": "Returns JSON schema for this resource.",
    "unscoped_ancestors": [
        "01debe0d-0325-42b1-9bfd-ef52046cd785",
        "432880c9-ae43-4462-b4f3-f16c18068ea5",
    ],
    "unscoped_levels": [0],
    "expose_owner": False,
    "flat_route": {
        "path": "/realty/accounts/listings/photos",
        "omitted_ancestors": [
            "01debe0d-0325-42b1-9bfd-ef52046cd785",
            "432880c9-ae43-4462-b4f3-f16c18068ea5",
        ],
        "enabled": True,
        "read_methods": ["get_one", "get_many"],
        "available": True,
        "unavailable_reason": None,
        "published_generation": 18,
        "router_generation": 18,
    },
    "flat_routes": [
        {
            "level": 0,
            "path": "/realty/accounts/listings/photos",
            "omitted_ancestors": [
                "01debe0d-0325-42b1-9bfd-ef52046cd785",
                "432880c9-ae43-4462-b4f3-f16c18068ea5",
            ],
            "retained_ancestors": [],
            "enabled": True,
            "read_methods": ["get_one", "get_many"],
            "available": True,
            "unavailable_reason": None,
            "published_generation": 18,
            "router_generation": 18,
        },
        {
            "level": 1,
            "path": "/realty/accounts/{accounts_key}/listings/photos",
            "omitted_ancestors": ["432880c9-ae43-4462-b4f3-f16c18068ea5"],
            "retained_ancestors": ["01debe0d-0325-42b1-9bfd-ef52046cd785"],
            "enabled": False,
            "read_methods": ["get_one", "get_many"],
            "available": True,
            "unavailable_reason": None,
            "published_generation": 18,
            "router_generation": 18,
        },
    ],
}


def test_api_folder_summary_parses_full_production_connection():
    summary = APIFolderSummary.model_validate(PRODUCTION_CONNECTION_JSON)
    assert summary.unscoped_levels == [0]
    assert summary.unscoped_ancestors == [
        "01debe0d-0325-42b1-9bfd-ef52046cd785",
        "432880c9-ae43-4462-b4f3-f16c18068ea5",
    ]
    assert summary.expose_owner is False
    assert summary.flat_route is not None
    assert summary.flat_route.path == "/realty/accounts/listings/photos"
    assert summary.flat_routes is not None
    assert len(summary.flat_routes) == 2
    assert summary.flat_routes[0].level == 0
    assert summary.flat_routes[0].retained_ancestors == []
    assert summary.flat_routes[1].level == 1
    assert summary.flat_routes[1].retained_ancestors == [
        "01debe0d-0325-42b1-9bfd-ef52046cd785"
    ]


def test_api_folder_summary_parses_null_flat_route_and_flat_routes():
    payload = {**API_FOLDER_JSON, "flat_route": None, "flat_routes": None}
    summary = APIFolderSummary.model_validate(payload)
    assert summary.flat_route is None
    assert summary.flat_routes is None
    # Genuinely absent (not present in API_FOLDER_JSON at all) -> defaults.
    assert summary.unscoped_levels == []
    assert summary.unscoped_ancestors == []
    assert summary.expose_owner is False


def test_api_folder_summary_preserves_unknown_fields_via_extra_allow():
    payload = {
        **PRODUCTION_CONNECTION_JSON,
        "some_future_top_level_flag": True,
        "flat_routes": [
            {
                **PRODUCTION_CONNECTION_JSON["flat_routes"][0],
                "some_future_route_flag": "x",
            }
        ],
    }
    summary = APIFolderSummary.model_validate(payload)
    assert summary.model_extra is not None
    assert summary.model_extra["some_future_top_level_flag"] is True
    assert summary.flat_routes[0].model_extra["some_future_route_flag"] == "x"


# ---------------------------------------------------------------------------
# add_api_collection / update_api_collection (+ deprecated add_api_folder /
# update_api_folder aliases) send unscoped_levels / unscoped_ancestors when
# given, and omit them when not.
# ---------------------------------------------------------------------------


def test_add_api_collection_sends_unscoped_fields_when_given_and_omits_when_not():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(201, json=API_FOLDER_JSON | captured["body"])

    client = build_management_client(handler)
    client.add_api_collection(
        "api-1",
        "folder-1",
        unscoped_levels=[0],
        unscoped_ancestors=["anc-1"],
    )
    assert captured["body"]["unscoped_levels"] == [0]
    assert captured["body"]["unscoped_ancestors"] == ["anc-1"]

    client.add_api_collection("api-1", "folder-1")
    assert "unscoped_levels" not in captured["body"]
    assert "unscoped_ancestors" not in captured["body"]


def test_update_api_collection_sends_unscoped_fields_when_given_and_omits_when_not():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json=API_FOLDER_JSON | captured["body"])

    client = build_management_client(handler)
    client.update_api_collection(
        "api-1",
        "folder-1",
        unscoped_levels=[0, 1],
        unscoped_ancestors=["anc-1", "anc-2"],
    )
    assert captured["body"]["unscoped_levels"] == [0, 1]
    assert captured["body"]["unscoped_ancestors"] == ["anc-1", "anc-2"]

    client.update_api_collection("api-1", "folder-1")
    assert "unscoped_levels" not in captured["body"]
    assert "unscoped_ancestors" not in captured["body"]


def test_add_api_folder_deprecated_alias_sends_unscoped_fields_when_given_and_omits_when_not():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(201, json=API_FOLDER_JSON | captured["body"])

    client = build_management_client(handler)
    client.add_api_folder(
        "api-1",
        "folder-1",
        unscoped_levels=[0],
        unscoped_ancestors=["anc-1"],
    )
    assert captured["body"]["unscoped_levels"] == [0]
    assert captured["body"]["unscoped_ancestors"] == ["anc-1"]

    client.add_api_folder("api-1", "folder-1")
    assert "unscoped_levels" not in captured["body"]
    assert "unscoped_ancestors" not in captured["body"]


def test_update_api_folder_deprecated_alias_sends_unscoped_fields_when_given_and_omits_when_not():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json=API_FOLDER_JSON | captured["body"])

    client = build_management_client(handler)
    client.update_api_folder(
        "api-1",
        "folder-1",
        unscoped_levels=[0, 1],
        unscoped_ancestors=["anc-1", "anc-2"],
    )
    assert captured["body"]["unscoped_levels"] == [0, 1]
    assert captured["body"]["unscoped_ancestors"] == ["anc-1", "anc-2"]

    client.update_api_folder("api-1", "folder-1")
    assert "unscoped_levels" not in captured["body"]
    assert "unscoped_ancestors" not in captured["body"]


# ---------------------------------------------------------------------------
# Pins for two "the server validates, not us" decisions: truncate_text bounds
# and the unscoped_levels/unscoped_ancestors pairing are both enforced by the
# server, not the SDK. These tests exist ONLY to fail loudly if a future
# change accidentally adds client-side validation for either -- they assert
# that the value/field reaches the request, not that it is "correct".
# ---------------------------------------------------------------------------


def test_flux_search_forwards_out_of_range_and_non_integer_truncate_text_without_raising():
    """Regression pin: truncate_text bounds (integer, >= 1) are validated by
    the server via a 422, not the SDK. An out-of-range value (0) and a
    non-integer value must keep forwarding to the query string unchanged --
    not raise -- or client-side validation has crept into the SDK.
    """
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = dict(request.url.params)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    flux = _build_flux_client(handler)

    flux.search(
        "articles",
        body={"find_text": {"query": "hello"}},
        params={"truncate_text": 0},
    )
    assert captured["query"]["truncate_text"] == "0"

    flux.search(
        "articles",
        body={"find_text": {"query": "hello"}},
        params={"truncate_text": "not-an-integer"},
    )
    assert captured["query"]["truncate_text"] == "not-an-integer"


def test_add_api_collection_forwards_unscoped_levels_or_unscoped_ancestors_alone_without_requiring_both():
    """Regression pin: the API requires unscoped_levels and unscoped_ancestors
    to be sent together, but enforcing that pairing is the server's job (see
    add_api_collection's docstring), not the SDK's. Either field alone must
    still reach the request body -- if this starts raising, client-side
    pairing validation has crept into the SDK.
    """
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(201, json=API_FOLDER_JSON | captured["body"])

    client = build_management_client(handler)

    client.add_api_collection("api-1", "folder-1", unscoped_levels=[0])
    assert captured["body"]["unscoped_levels"] == [0]
    assert "unscoped_ancestors" not in captured["body"]

    client.add_api_collection("api-1", "folder-1", unscoped_ancestors=["anc-1"])
    assert captured["body"]["unscoped_ancestors"] == ["anc-1"]
    assert "unscoped_levels" not in captured["body"]
