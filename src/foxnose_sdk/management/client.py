from __future__ import annotations

import asyncio
import concurrent.futures
import re
from datetime import datetime
from collections.abc import Callable, Sequence
from typing import Any, Mapping, Union
from urllib.parse import quote

from pydantic import BaseModel

from .._deprecation import warn_deprecated_method
from ..auth import AuthStrategy, SecureKeyAuth
from ..config import FoxnoseConfig, RetryConfig
from ..http import HttpTransport
from .models import (
    APICollectionList,
    APICollectionSummary,
    APIFolderList,
    APIFolderSummary,
    APIInfo,
    APIList,
    BatchItemError,
    BatchUpsertItem,
    BatchUpsertResult,
    ComponentList,
    ComponentSummary,
    EnvironmentList,
    EnvironmentSummary,
    FieldList,
    FieldSummary,
    FileDownload,
    FilePageDetail,
    FileRecordView,
    FileReviewQueue,
    FilesPolicy,
    FilesPolicyBody,
    FileTombstoneList,
    FluxAPIKeyList,
    FluxAPIKeyBearerToken,
    FluxAPIKeySummary,
    FluxRoleList,
    FluxRoleSummary,
    CollectionList,
    CollectionSummary,
    FolderList,
    FolderSummary,
    LocaleList,
    LocaleSummary,
    ManagementAPIKeyList,
    ManagementAPIKeySummary,
    ManagementRoleList,
    ManagementRoleSummary,
    MyPermissions,
    OrganizationList,
    OrganizationPlanStatus,
    OrganizationSummary,
    OrganizationUsage,
    ProjectList,
    ProjectSummary,
    RegionInfo,
    ResourceList,
    ResourceSummary,
    RevisionList,
    RevisionSummary,
    RolePermission,
    RolePermissionObject,
    SchemaVersionList,
    SchemaVersionSummary,
    SyncComponentResponse,
    UploadLink,
    UploadLinkCreated,
    UploadLinkList,
    WebhookAttemptList,
    WebhookEndpoint,
    WebhookEndpointCreated,
    WebhookEndpointDeliveryList,
    WebhookEndpointList,
    WebhookEventDetail,
    WebhookEventList,
    WebhookEventTypeList,
    WebhookRecovery,
    WebhookRedeliveryResult,
    WebhookSecret,
    WebhookSecretRotation,
    WebhookTestEvent,
    GuardrailsBatchResult,
    GuardrailsCatalog,
    GuardrailsPolicy,
    GuardrailsPolicyBody,
    GuardrailsReviewQueue,
    GuardrailsUsage,
    HeldRevisionDecision,
    HeldRevisionList,
    MarkReviewedResult,
    RevisionGuardrails,
    TenantLimits,
    TenantSigningKey,
    TenantSigningKeyCreated,
    TenantSigningKeyList,
    TenantTokenRevocation,
)


def _resolve_key(value: str | BaseModel) -> str:
    """Extract a string key from a value that is either a string or a model with a ``key`` attribute."""
    if isinstance(value, str):
        return value
    try:
        key = value.key  # type: ignore[union-attr]
    except AttributeError:
        raise TypeError(
            f"Expected a string or an object with a 'key' attribute, "
            f"got {type(value).__name__}"
        )
    if not isinstance(key, str):
        raise TypeError(f"Expected 'key' to be a string, got {type(key).__name__}")
    return key


def _upload_link_body(
    *,
    owner: ResourceRef,
    title: str,
    instructions: str | None,
    max_files: int | None,
    allowed_kinds: Sequence[str] | None,
    expires_in: int | None,
) -> dict[str, Any]:
    """Build the body of an upload-link create, leaving out what was not given."""
    body: dict[str, Any] = {"owner": _resolve_key(owner), "title": title}
    if instructions is not None:
        body["instructions"] = instructions
    if max_files is not None:
        body["max_files"] = max_files
    if allowed_kinds is not None:
        body["allowed_kinds"] = list(allowed_kinds)
    if expires_in is not None:
        body["expires_in"] = expires_in
    return body


def _files_policy_body(payload: FilesPolicyBody | Mapping[str, Any]) -> Any:
    """A policy PUT replaces the policy: what is unset here is left to its default."""
    if isinstance(payload, FilesPolicyBody):
        return payload.model_dump(exclude_none=True)
    return payload


def _webhook_endpoint_body(
    *,
    url: str | None,
    event_types: Sequence[str] | None,
    description: str | None,
    collection_keys: Sequence[CollectionRef] | None,
    payload_mode: str | None,
    version: int | None,
    status: str | None = None,
) -> dict[str, Any]:
    """Build the body of an endpoint create or update, leaving out what was not given."""
    body: dict[str, Any] = {}
    if url is not None:
        body["url"] = url
    if event_types is not None:
        body["event_types"] = list(event_types)
    if description is not None:
        body["description"] = description
    if collection_keys is not None:
        body["collection_keys"] = [_resolve_key(key) for key in collection_keys]
    if payload_mode is not None:
        body["payload_mode"] = payload_mode
    if version is not None:
        body["version"] = version
    if status is not None:
        body["status"] = status
    return body


def _iso_datetime(value: datetime | str) -> str:
    """A ``datetime`` as ISO 8601; a string is passed through as it is."""
    return value.isoformat() if isinstance(value, datetime) else value


def _coerce_list_payload(payload: Any) -> list[Any]:
    """Normalize list-like API payloads.

    Supports both legacy list responses and paginated envelopes that expose
    list items under ``results``.
    """
    if payload is None:
        return []
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        results = payload.get("results")
        if isinstance(results, list):
            return results
        return [payload]
    return [payload]


def _coerce_permission_object_payload(
    payload: Any, request_payload: Mapping[str, Any]
) -> dict[str, Any]:
    """Normalize permission-object payloads for create operations.

    Some API endpoints return `201 Created` with an empty response body.
    In that case we reconstruct the object from the original request payload.
    """
    if isinstance(payload, Mapping):
        data = dict(payload)
        if "object_key" not in data and "object" in data:
            data["object_key"] = data.pop("object")
        return data

    object_key = request_payload.get("object_key")
    if object_key is None:
        object_key = request_payload.get("object")
    return {
        "content_type": request_payload.get("content_type"),
        "object_key": object_key,
    }


FolderRef = Union[str, FolderSummary]
# Collection-named alias — same union, preferred name in new code.
CollectionRef = FolderRef
ResourceRef = Union[str, ResourceSummary]
RevisionRef = Union[str, RevisionSummary]
ComponentRef = Union[str, ComponentSummary]
SchemaVersionRef = Union[str, SchemaVersionSummary]
OrgRef = Union[str, OrganizationSummary]
ProjectRef = Union[str, ProjectSummary]
EnvironmentRef = Union[str, EnvironmentSummary]
ManagementRoleRef = Union[str, ManagementRoleSummary]
FluxRoleRef = Union[str, FluxRoleSummary]
ManagementAPIKeyRef = Union[str, ManagementAPIKeySummary]
FluxAPIKeyRef = Union[str, FluxAPIKeySummary]
APIRef = Union[str, APIInfo]


_UNSET: Any = object()


def _exact_int(value: Any, name: str) -> Any:
    """``value`` when it is ``None`` or an int (never a bool); otherwise raise."""
    if value is not None and (type(value) is not int):
        raise ValueError(f"{name} must be an integer or None")
    return value


def _limit_values(limits: Mapping[str, Any], name: str) -> dict[str, Any]:
    """Per-key limits, each an integer or ``None``."""
    return {key: _exact_int(value, f"{name}.{key}") for key, value in limits.items()}


def _signing_key_body(
    *,
    parent_key: FluxAPIKeyRef,
    anchor_collections: Sequence[CollectionRef],
    apis: Mapping[str, Sequence[str]],
    public_key: str | None,
    generate: bool,
    collections: Sequence[CollectionRef] | None,
    shared_read: Sequence[CollectionRef] | None,
    max_ttl_seconds: int | None,
    max_anchors: int | None,
    limits: Mapping[str, Any] | None,
    description: str | None,
) -> dict[str, Any]:
    """Build the body of a signing-key create, leaving out what was not given."""
    if (public_key is None) == (not generate):
        raise ValueError("Pass exactly one of public_key and generate=True")
    body: dict[str, Any] = {
        "parent_key": _resolve_key(parent_key),
        "anchor_collections": [_resolve_key(c) for c in anchor_collections],
        "apis": {prefix: list(actions) for prefix, actions in apis.items()},
    }
    if public_key is not None:
        body["public_key"] = public_key
    else:
        body["generate"] = True
    if collections is not None:
        body["collections"] = [_resolve_key(c) for c in collections]
    if shared_read is not None:
        body["shared_read"] = [_resolve_key(c) for c in shared_read]
    if max_ttl_seconds is not None:
        body["max_ttl_seconds"] = _exact_int(max_ttl_seconds, "max_ttl_seconds")
    if max_anchors is not None:
        body["max_anchors"] = _exact_int(max_anchors, "max_anchors")
    if limits is not None:
        body["limits"] = _limit_values(limits, "limits")
    if description is not None:
        body["description"] = description
    return body


# An ISO 8601 calendar date and time with a UTC offset, extended or basic form.
_TIMESTAMP_WITH_OFFSET = re.compile(
    r"(\d{4})(-?)(\d{2})\2(\d{2})[Tt ]"
    r"(\d{2})(?:(:?)(\d{2})(?:\6(\d{2})(?:[.,](\d+))?)?)?"
    r"(?:[Zz]|[+-](\d{2})(?::?(\d{2}))?)",
    re.ASCII,
)
_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _is_timestamp_with_offset(value: str) -> bool:
    """An ISO 8601 date and time with a UTC offset that core's parser reads.

    Calendar dates only (``YYYY-MM-DD`` or ``YYYYMMDD``), then ``T``, ``t`` or a
    space, a time, and ``Z``, ``+HH[[:]MM]`` or ``-HH[[:]MM]``. The date, the time
    and the offset must exist: no month 13, no 30 February, no hour 25, no offset
    +24:00.
    ``24:00`` is accepted as the end of the day, as core accepts it.
    """
    match = _TIMESTAMP_WITH_OFFSET.fullmatch(value)
    if match is None:
        return False
    year, month, day, hour = (int(match[i]) for i in (1, 3, 4, 5))
    minute, second = int(match[7] or 0), int(match[8] or 0)
    fraction = match[9] or ""
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    if year < 1 or not 1 <= month <= 12:
        return False
    days = 29 if month == 2 and leap else _DAYS_IN_MONTH[month - 1]
    if not 1 <= day <= days:
        return False
    if hour == 24:
        # midnight at the end of the day, which does not exist after 9999-12-31
        last_day = (year, month, day) == (9999, 12, 31)
        if minute or second or fraction.strip("0") or last_day:
            return False
    elif hour > 23 or minute > 59 or second > 59:
        return False
    if match[10] is not None and (int(match[10]) > 23 or int(match[11] or 0) > 59):
        return False
    return True


def _cutoff(value: datetime | str, name: str, *, allow_now: bool) -> str:
    """A cutoff time: a timezone-aware datetime, an ISO 8601 string with a UTC
    offset, or ``"now"`` where ``allow_now``."""
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        text = value.isoformat()
        # An offset with seconds (``+00:00:30``) is not one the server reads.
        if not _is_timestamp_with_offset(text):
            raise ValueError(f"{name} must have a UTC offset in whole minutes")
        return text
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a datetime or a string")
    if allow_now and value == "now":
        return value
    if not _is_timestamp_with_offset(value):
        expected = '"now" or ' if allow_now else ""
        raise ValueError(
            f"{name} must be {expected}an ISO 8601 timestamp with a UTC offset"
        )
    return value


def _signing_key_patch_body(
    *, description: Any, limits: Any, not_before: Any
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if description is not _UNSET:
        body["description"] = description
    if limits is not _UNSET:
        body["limits"] = None if limits is None else _limit_values(limits, "limits")
    if not_before is not _UNSET:
        body["not_before"] = _cutoff(not_before, "not_before", allow_now=True)
    if not body:
        raise ValueError("Pass at least one of description, limits and not_before")
    return body


def _revocation_body(
    *, jti: str | None, sub: str | None, before: datetime | str | None
) -> dict[str, Any]:
    if (jti is None) == (sub is None):
        raise ValueError("Pass exactly one of jti and sub")
    if jti is not None:
        if before is not None:
            raise ValueError("before applies to a sub revocation only")
        return {"jti": jti}
    body: dict[str, Any] = {"sub": sub}
    if before is not None:
        if isinstance(before, str) and before.strip().lower() == "now":
            raise ValueError(
                "before must be a time; leave it out for 60 seconds from now"
            )
        body["before"] = _cutoff(before, "before", allow_now=False)
    return body


def _guardrails_policy_body(payload: GuardrailsPolicyBody | Mapping[str, Any]) -> Any:
    """Send only what was set: a ``mode`` left out keeps the collection's mode.

    A mapping is checked like the model: an unknown field raises ``ValidationError``.
    """
    if not isinstance(payload, GuardrailsPolicyBody):
        payload = GuardrailsPolicyBody.model_validate(dict(payload))
    return payload.model_dump(exclude_unset=True)


HeldRevisionRef = Union[tuple[Any, Any], Mapping[str, Any]]


def _held_items(items: Sequence[HeldRevisionRef]) -> list[dict[str, str]]:
    """``(resource, revision)`` pairs or ``{"resource_key", "revision_key"}`` mappings."""
    result: list[dict[str, str]] = []
    for item in items:
        if isinstance(item, Mapping):
            resource, revision = item["resource_key"], item["revision_key"]
        else:
            resource, revision = item
        pair = {
            "resource_key": _resolve_key(resource),
            "revision_key": _resolve_key(revision),
        }
        if pair in result:
            raise ValueError("Each held revision may appear once")
        result.append(pair)
    if not 1 <= len(result) <= 50:
        raise ValueError("Pass 1 to 50 held revisions")
    return result


def _reject_body(reason: str | None) -> dict[str, Any] | None:
    return None if reason is None else {"reason": reason}


class _ManagementPathsMixin:
    """Mixin providing URL path helpers for Management API clients."""

    environment_key: str

    # Organization paths
    def _org_root(self, org_key: str) -> str:
        return f"/organizations/{org_key}"

    def _projects_base(self, org_key: str) -> str:
        return f"{self._org_root(org_key)}/projects"

    def _project_root(self, org_key: str, project_key: str) -> str:
        return f"{self._projects_base(org_key)}/{project_key}"

    def _environments_base(self, org_key: str, project_key: str) -> str:
        return f"{self._project_root(org_key, project_key)}/environments"

    def _environment_root(
        self, org_key: str, project_key: str, environment_key: str
    ) -> str:
        return f"{self._environments_base(org_key, project_key)}/{environment_key}"

    # Folder paths (deprecated — see Collection paths below).
    def _folders_root(self) -> str:
        return f"/v1/{self.environment_key}/folders"

    def _folders_tree_root(self) -> str:
        return f"{self._folders_root()}/tree"

    def _folders_tree_item(self) -> str:
        return f"{self._folders_tree_root()}/folder"

    def _folder_root(self, folder_key: str) -> str:
        return f"{self._folders_root()}/{folder_key}"

    def _folder_versions_base(self, folder_key: str) -> str:
        return f"{self._folder_root(folder_key)}/model/versions"

    def _folder_schema_tree(self, folder_key: str, version_key: str) -> str:
        return f"{self._folder_versions_base(folder_key)}/{version_key}/schema/tree"

    # Collection paths (canonical going forward; folder paths above hit the
    # deprecated /folders/ URL alias on the server side).
    def _collections_root(self) -> str:
        return f"/v1/{self.environment_key}/collections"

    def _collections_tree_root(self) -> str:
        return f"{self._collections_root()}/tree"

    def _collections_tree_item(self) -> str:
        return f"{self._collections_tree_root()}/collection"

    def _collection_root(self, collection_key: str) -> str:
        return f"{self._collections_root()}/{collection_key}"

    def _collection_versions_base(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/model/versions"

    def _collection_schema_tree(self, collection_key: str, version_key: str) -> str:
        return f"{self._collection_versions_base(collection_key)}/{version_key}/schema/tree"

    def _collection_sync_component(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/sync_component"

    def _api_collections_root(self, api_key: str) -> str:
        return f"{self._api_root(api_key)}/collections"

    # Component paths
    def _components_root(self) -> str:
        return f"/v1/{self.environment_key}/components"

    def _component_root(self, component_key: str) -> str:
        return f"{self._components_root()}/{component_key}"

    def _component_versions_base(self, component_key: str) -> str:
        return f"{self._component_root(component_key)}/model/versions"

    def _component_schema_tree(self, component_key: str, version_key: str) -> str:
        return (
            f"{self._component_versions_base(component_key)}/{version_key}/schema/tree"
        )

    # Resource paths
    def _resource_base(self, folder_key: str) -> str:
        return f"{self._folder_root(folder_key)}/resources"

    def _revision_base(self, folder_key: str, resource_key: str) -> str:
        return f"{self._resource_base(folder_key)}/{resource_key}/revisions"

    # Files paths
    def _upload_links_root(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/upload-links"

    def _upload_link_root(self, collection_key: str, upload_id: str) -> str:
        link = quote(upload_id, safe="")
        return f"{self._upload_links_root(collection_key)}/{link}"

    def _file_root(self, collection_key: str, resource_key: str) -> str:
        return f"{self._collection_root(collection_key)}/files/{resource_key}"

    def _file_tombstones_root(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/files/tombstones"

    def _files_policy_root(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/files-policy"

    def _files_review_root(self) -> str:
        return f"/v1/{self.environment_key}/files/review"

    # Tenant token paths
    def _tenant_signing_keys_root(self) -> str:
        return f"/v1/{self.environment_key}/tenant-signing-keys"

    def _tenant_signing_key_root(self, kid: str) -> str:
        return f"{self._tenant_signing_keys_root()}/{quote(kid, safe='')}"

    def _tenant_limits_root(self) -> str:
        return f"/v1/{self.environment_key}/tenant-limits"

    # Guardrails paths
    def _guardrails_policy_root(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/guardrails-policy"

    def _guardrails_held_root(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/guardrails/held"

    def _guardrails_usage_root(self, collection_key: str) -> str:
        return f"{self._collection_root(collection_key)}/guardrails/usage"

    def _revision_guardrails_root(
        self, collection_key: str, resource_key: str, revision_key: str
    ) -> str:
        resource = self._resource_guardrails_root(collection_key, resource_key)
        return f"{resource[: -len('/guardrails')]}/revisions/{revision_key}/guardrails"

    def _resource_guardrails_root(self, collection_key: str, resource_key: str) -> str:
        return f"{self._collection_root(collection_key)}/resources/{resource_key}/guardrails"

    def _my_permissions_root(self) -> str:
        return f"/v1/{self.environment_key}/permissions/me"

    # Webhooks paths
    def _webhooks_root(self) -> str:
        return f"/v1/{self.environment_key}/webhooks"

    def _webhook_endpoint_root(self, endpoint_id: str) -> str:
        return f"{self._webhooks_root()}/endpoints/{quote(endpoint_id, safe='')}"

    def _webhook_event_root(self, event_id: str) -> str:
        return f"{self._webhooks_root()}/events/{quote(event_id, safe='')}"

    # Management API key paths
    def _management_api_keys_root(self) -> str:
        return f"/v1/{self.environment_key}/permissions/management-api/api-keys"

    def _management_api_key_root(self, api_key: str) -> str:
        return f"{self._management_api_keys_root()}/{api_key}"

    # Flux API key paths
    def _flux_api_keys_root(self) -> str:
        return f"/v1/{self.environment_key}/permissions/flux-api/api-keys"

    def _flux_api_key_root(self, api_key: str) -> str:
        return f"{self._flux_api_keys_root()}/{api_key}"

    def _flux_api_key_bearer_token_root(self, api_key: str) -> str:
        return f"{self._flux_api_key_root(api_key)}/bearer-token"

    # API management paths
    def _apis_root(self) -> str:
        return f"/v1/{self.environment_key}/api"

    def _api_root(self, api_key: str) -> str:
        return f"{self._apis_root()}/{api_key}"

    def _api_folders_root(self, api_key: str) -> str:
        return f"{self._api_root(api_key)}/folders"

    # Management role paths
    def _management_roles_root(self) -> str:
        return f"/v1/{self.environment_key}/permissions/management-api/roles"

    def _management_role_root(self, role_key: str) -> str:
        return f"{self._management_roles_root()}/{role_key}"

    def _role_permissions_root(self, role_key: str) -> str:
        return f"{self._management_role_root(role_key)}/permissions"

    def _role_permissions_batch(self, role_key: str) -> str:
        return f"{self._role_permissions_root(role_key)}/batch"

    def _role_permission_objects_root(self, role_key: str) -> str:
        return f"{self._management_role_root(role_key)}/permissions/objects"

    # Flux role paths
    def _flux_roles_root(self) -> str:
        return f"/v1/{self.environment_key}/permissions/flux-api/roles"

    def _flux_role_root(self, role_key: str) -> str:
        return f"{self._flux_roles_root()}/{role_key}"

    def _flux_role_permissions_root(self, role_key: str) -> str:
        return f"{self._flux_role_root(role_key)}/permissions"

    def _flux_role_permissions_batch(self, role_key: str) -> str:
        return f"{self._flux_role_permissions_root(role_key)}/batch"

    def _flux_role_permission_objects_root(self, role_key: str) -> str:
        return f"{self._flux_role_root(role_key)}/permissions/objects"

    # Locale paths
    def _locales_root(self) -> str:
        return f"/v1/{self.environment_key}/locales"

    def _locale_root(self, code: str) -> str:
        return f"{self._locales_root()}/{code}"

    @staticmethod
    def _coerce_environment_list(payload: Any) -> EnvironmentList:
        if isinstance(payload, dict):
            if "results" in payload and isinstance(payload["results"], list):
                items = payload["results"]
            else:
                items = [payload]
        elif isinstance(payload, list):
            items = payload
        else:
            items = [payload]
        return [EnvironmentSummary.model_validate(item) for item in items]


def _management_auth(auth: AuthStrategy) -> AuthStrategy:
    """Apply the Management API default signature version to ``SecureKeyAuth``."""
    return auth.for_management() if isinstance(auth, SecureKeyAuth) else auth


class ManagementClient(_ManagementPathsMixin):
    """Synchronous client for the Foxnose Management API."""

    def __init__(
        self,
        *,
        base_url: str = "https://api.foxnose.net",
        environment_key: str,
        auth: AuthStrategy,
        timeout: float = 30.0,
        retry_config: RetryConfig | None = None,
        default_headers: Mapping[str, str] | None = None,
    ) -> None:
        if not environment_key:
            raise ValueError("environment_key must be provided")
        self.environment_key = environment_key
        config = FoxnoseConfig(
            base_url=base_url,
            timeout=timeout,
            default_headers=default_headers,
        )
        self._transport = HttpTransport(
            config=config, auth=_management_auth(auth), retry_config=retry_config
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any | None = None,
        headers: Mapping[str, str] | None = None,
        parse_json: bool = True,
    ) -> Any:
        """Low-level escape hatch for calling arbitrary endpoints."""
        return self._transport.request(
            method,
            path,
            params=params,
            json_body=json_body,
            headers=headers,
            parse_json=parse_json,
        )

    # ------------------------------------------------------------------ #
    # Organization operations
    # ------------------------------------------------------------------ #

    def list_organizations(self) -> OrganizationList:
        """List all organizations accessible to the authenticated user."""
        payload = self.request("GET", "/organizations/") or []
        if not isinstance(payload, list):
            payload = [payload]
        return [OrganizationSummary.model_validate(item) for item in payload]

    def get_organization(self, org_key: OrgRef) -> OrganizationSummary:
        """Retrieve details for a specific organization.

        Args:
            org_key: Unique identifier of the organization.
        """
        org_key = _resolve_key(org_key)
        data = self.request("GET", f"{self._org_root(org_key)}/")
        return OrganizationSummary.model_validate(data)

    def update_organization(
        self, org_key: OrgRef, payload: Mapping[str, Any]
    ) -> OrganizationSummary:
        """Update an organization's settings.

        Args:
            org_key: Unique identifier of the organization.
            payload: Fields to update (e.g., name, settings).
        """
        org_key = _resolve_key(org_key)
        data = self.request("PUT", f"{self._org_root(org_key)}/", json_body=payload)
        return OrganizationSummary.model_validate(data)

    def patch_organization(
        self, org_key: OrgRef, payload: Mapping[str, Any]
    ) -> OrganizationSummary:
        """Write the given fields of an organization and leave the rest alone.

        Args:
            org_key: Unique identifier of the organization.
            payload: Only the fields to change.

        Returns:
            The whole organization as stored.
        """
        org_key = _resolve_key(org_key)
        data = self.request("PATCH", f"{self._org_root(org_key)}/", json_body=payload)
        return OrganizationSummary.model_validate(data)

    def list_regions(self) -> list[RegionInfo]:
        """List all available deployment regions."""
        payload = self.request("GET", "/regions/") or []
        if not isinstance(payload, list):
            payload = [payload]
        return [RegionInfo.model_validate(item) for item in payload]

    def get_available_plans(self) -> OrganizationPlanStatus:
        """Retrieve the list of available subscription plans."""
        data = self.request("GET", "/plans/")
        return OrganizationPlanStatus.model_validate(data)

    def get_organization_plan(self, org_key: OrgRef) -> OrganizationPlanStatus:
        """Get the current subscription plan for an organization.

        Args:
            org_key: Unique identifier of the organization.
        """
        org_key = _resolve_key(org_key)
        data = self.request("GET", f"{self._org_root(org_key)}/plan/")
        return OrganizationPlanStatus.model_validate(data)

    def set_organization_plan(
        self, org_key: OrgRef, plan_code: str
    ) -> OrganizationPlanStatus:
        """Change the subscription plan for an organization.

        Args:
            org_key: Unique identifier of the organization.
            plan_code: Code of the plan to activate.
        """
        org_key = _resolve_key(org_key)
        data = self.request("POST", f"{self._org_root(org_key)}/plan/{plan_code}/")
        return OrganizationPlanStatus.model_validate(data)

    def get_organization_usage(self, org_key: OrgRef) -> OrganizationUsage:
        """Retrieve usage statistics for an organization.

        Args:
            org_key: Unique identifier of the organization.
        """
        org_key = _resolve_key(org_key)
        data = self.request("GET", f"{self._org_root(org_key)}/usage/")
        return OrganizationUsage.model_validate(data)

    # ------------------------------------------------------------------ #
    # Management API key operations
    # ------------------------------------------------------------------ #

    def list_management_api_keys(
        self, *, params: Mapping[str, Any] | None = None
    ) -> ManagementAPIKeyList:
        """List all Management API keys in the environment.

        Args:
            params: Optional query parameters for filtering/pagination.
        """
        data = self.request(
            "GET", f"{self._management_api_keys_root()}/", params=params
        )
        return ManagementAPIKeyList.model_validate(data)

    def create_management_api_key(
        self, payload: Mapping[str, Any]
    ) -> ManagementAPIKeySummary:
        """Create a new Management API key.

        Args:
            payload: Key configuration: a ``description`` and an optional single ``role``.
        """
        data = self.request(
            "POST", f"{self._management_api_keys_root()}/", json_body=payload
        )
        return ManagementAPIKeySummary.model_validate(data)

    def get_management_api_key(
        self, key: ManagementAPIKeyRef
    ) -> ManagementAPIKeySummary:
        """Retrieve details for a specific Management API key.

        Args:
            key: Unique identifier of the API key.
        """
        key = _resolve_key(key)
        data = self.request("GET", f"{self._management_api_key_root(key)}/")
        return ManagementAPIKeySummary.model_validate(data)

    def update_management_api_key(
        self, key: ManagementAPIKeyRef, payload: Mapping[str, Any]
    ) -> ManagementAPIKeySummary:
        """Update a Management API key.

        Args:
            key: Unique identifier of the API key.
            payload: Fields to update.
        """
        key = _resolve_key(key)
        data = self.request(
            "PUT", f"{self._management_api_key_root(key)}/", json_body=payload
        )
        return ManagementAPIKeySummary.model_validate(data)

    def delete_management_api_key(self, key: ManagementAPIKeyRef) -> None:
        """Delete a Management API key.

        Args:
            key: Unique identifier of the API key to delete.
        """
        key = _resolve_key(key)
        self.request(
            "DELETE", f"{self._management_api_key_root(key)}/", parse_json=False
        )

    def list_flux_api_keys(
        self, *, params: Mapping[str, Any] | None = None
    ) -> FluxAPIKeyList:
        """List all Flux API keys in the environment.

        Args:
            params: Optional query parameters for filtering/pagination.
        """
        data = self.request("GET", f"{self._flux_api_keys_root()}/", params=params)
        return FluxAPIKeyList.model_validate(data)

    def create_flux_api_key(self, payload: Mapping[str, Any]) -> FluxAPIKeySummary:
        """Create a new Flux API key.

        Args:
            payload: Key configuration: a ``description`` and an optional single ``role``.
        """
        data = self.request("POST", f"{self._flux_api_keys_root()}/", json_body=payload)
        return FluxAPIKeySummary.model_validate(data)

    def get_flux_api_key(self, key: FluxAPIKeyRef) -> FluxAPIKeySummary:
        """Retrieve details for a specific Flux API key.

        Args:
            key: Unique identifier of the API key.
        """
        key = _resolve_key(key)
        data = self.request("GET", f"{self._flux_api_key_root(key)}/")
        return FluxAPIKeySummary.model_validate(data)

    def update_flux_api_key(
        self, key: FluxAPIKeyRef, payload: Mapping[str, Any]
    ) -> FluxAPIKeySummary:
        """Update a Flux API key.

        Args:
            key: Unique identifier of the API key.
            payload: Fields to update.
        """
        key = _resolve_key(key)
        data = self.request(
            "PUT", f"{self._flux_api_key_root(key)}/", json_body=payload
        )
        return FluxAPIKeySummary.model_validate(data)

    def delete_flux_api_key(self, key: FluxAPIKeyRef) -> None:
        """Delete a Flux API key.

        Args:
            key: Unique identifier of the API key to delete.
        """
        key = _resolve_key(key)
        self.request("DELETE", f"{self._flux_api_key_root(key)}/", parse_json=False)

    def issue_flux_api_key_bearer_token(
        self, key: FluxAPIKeyRef
    ) -> FluxAPIKeyBearerToken:
        """Issue a bearer token for a Flux API key, or replace the existing one.

        A bearer token exists for clients that accept a single token value and
        send it as ``Authorization: Bearer <token>`` with no way to choose the
        scheme — hosted MCP connectors, notably the Claude API's
        ``mcp_servers``. Those clients cannot send ``Simple`` or ``Secure`` at
        all, which put every authentication-required Flux API out of their reach.

        THE PLAINTEXT IS RETURNED ONLY HERE, AND ONLY ONCE. The service stores a
        hash, exactly as it does for ``secret_key``, so a lost token is re-issued
        rather than recovered. Later key reads expose only
        ``bearer_token_prefix``.

        The key itself is untouched: ``public_key``, ``secret_key``, ``role`` and
        grants all survive, so ``Simple`` and ``Secure`` integrations keep
        working across a re-issue. That is what makes this the way to cut off a
        connector without recreating a key and reconfiguring everything using it.

        There is at most one token per key; calling this again replaces it.

        Args:
            key: Unique identifier of the API key.
        """
        key = _resolve_key(key)
        data = self.request("POST", f"{self._flux_api_key_bearer_token_root(key)}/")
        return FluxAPIKeyBearerToken.model_validate(data)

    def revoke_flux_api_key_bearer_token(self, key: FluxAPIKeyRef) -> None:
        """Revoke a Flux API key's bearer token. The key keeps working.

        Only the token is removed — the key, its role and its ``Simple`` /
        ``Secure`` credentials are untouched. Idempotent: succeeds whether or not
        a token was issued.

        Args:
            key: Unique identifier of the API key.
        """
        key = _resolve_key(key)
        self.request(
            "DELETE",
            f"{self._flux_api_key_bearer_token_root(key)}/",
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # API management operations
    # ------------------------------------------------------------------ #

    def list_apis(self, *, params: Mapping[str, Any] | None = None) -> APIList:
        """List all APIs in the environment.

        Args:
            params: Optional query parameters for filtering/pagination.
        """
        data = self.request("GET", f"{self._apis_root()}/", params=params)
        return APIList.model_validate(data)

    def create_api(self, payload: Mapping[str, Any]) -> APIInfo:
        """Create a new API endpoint configuration.

        Args:
            payload: API configuration including name and settings.
        """
        data = self.request("POST", f"{self._apis_root()}/", json_body=payload)
        return APIInfo.model_validate(data)

    def get_api(self, api_key: APIRef) -> APIInfo:
        """Retrieve details for a specific API.

        Args:
            api_key: Unique identifier of the API.
        """
        api_key = _resolve_key(api_key)
        data = self.request("GET", f"{self._api_root(api_key)}/")
        return APIInfo.model_validate(data)

    def update_api(self, api_key: APIRef, payload: Mapping[str, Any]) -> APIInfo:
        """Update an API configuration.

        Args:
            api_key: Unique identifier of the API.
            payload: Fields to update.
        """
        api_key = _resolve_key(api_key)
        data = self.request("PUT", f"{self._api_root(api_key)}/", json_body=payload)
        return APIInfo.model_validate(data)

    def delete_api(self, api_key: APIRef) -> None:
        """Delete an API.

        Args:
            api_key: Unique identifier of the API to delete.
        """
        api_key = _resolve_key(api_key)
        self.request("DELETE", f"{self._api_root(api_key)}/", parse_json=False)

    # ------------------------------------------------------------------ #
    # API ↔ Collection association (canonical)
    # ------------------------------------------------------------------ #

    def list_api_collections(
        self, api_key: APIRef, *, params: Mapping[str, Any] | None = None
    ) -> APICollectionList:
        """List collections exposed through an API.

        Args:
            api_key: Unique identifier of the API.
            params: Optional query parameters for filtering/pagination.
        """
        api_key = _resolve_key(api_key)
        data = self.request(
            "GET", f"{self._api_collections_root(api_key)}/", params=params
        )
        return APICollectionList.model_validate(data)

    def add_api_collection(
        self,
        api_key: APIRef,
        collection_key: CollectionRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APICollectionSummary:
        """Add a collection to an API.

        Args:
            api_key: Unique identifier of the API.
            collection_key: Unique identifier of the collection to add.
            allowed_methods: HTTP methods allowed (e.g., ``["GET", "POST"]``).
            description_get_one: Optional short description for the get-one route.
            description_get_many: Optional short description for the list route.
            description_search: Optional short description for the search route.
            description_schema: Optional short description for the schema route.
            unscoped_levels: Ancestor-nesting levels at which to expose
                cross-parent (flat) read addresses for a strict-reference
                collection, e.g. ``[0]`` for a fully-flat address.
            unscoped_ancestors: UUIDs of the ancestor connections the flat
                addresses apply to. The API requires this to be sent together
                with ``unscoped_levels`` — a level set with an empty ancestor
                chain is rejected server-side; this is not enforced here.

        Note:
            The POST body uses the wire field name ``folder`` for compatibility.
        """
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        payload: dict[str, Any] = {"folder": collection_key}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = self.request(
            "POST", f"{self._api_collections_root(api_key)}/", json_body=payload
        )
        return APICollectionSummary.model_validate(data)

    def get_api_collection(
        self, api_key: APIRef, collection_key: CollectionRef
    ) -> APICollectionSummary:
        """Retrieve details for a collection within an API."""
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "GET", f"{self._api_collections_root(api_key)}/{collection_key}/"
        )
        return APICollectionSummary.model_validate(data)

    def update_api_collection(
        self,
        api_key: APIRef,
        collection_key: CollectionRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APICollectionSummary:
        """Update a collection's configuration within an API.

        Args:
            unscoped_levels: Ancestor-nesting levels at which to expose
                cross-parent (flat) read addresses for a strict-reference
                collection, e.g. ``[0]`` for a fully-flat address.
            unscoped_ancestors: UUIDs of the ancestor connections the flat
                addresses apply to. The API requires this to be sent together
                with ``unscoped_levels`` — a level set with an empty ancestor
                chain is rejected server-side; this is not enforced here.
        """
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        payload: dict[str, Any] = {}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = self.request(
            "PUT",
            f"{self._api_collections_root(api_key)}/{collection_key}/",
            json_body=payload,
        )
        return APICollectionSummary.model_validate(data)

    def remove_api_collection(
        self, api_key: APIRef, collection_key: CollectionRef
    ) -> None:
        """Remove a collection from an API."""
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        self.request(
            "DELETE",
            f"{self._api_collections_root(api_key)}/{collection_key}/",
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # API ↔ Folder association (deprecated; hit legacy /folders/ alias)
    # ------------------------------------------------------------------ #

    def list_api_folders(
        self, api_key: APIRef, *, params: Mapping[str, Any] | None = None
    ) -> APIFolderList:
        """Deprecated alias for :meth:`list_api_collections`."""
        warn_deprecated_method("list_api_folders", "list_api_collections")
        api_key = _resolve_key(api_key)
        data = self.request("GET", f"{self._api_folders_root(api_key)}/", params=params)
        return APIFolderList.model_validate(data)

    def add_api_folder(
        self,
        api_key: APIRef,
        folder_key: FolderRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APIFolderSummary:
        """Deprecated alias for :meth:`add_api_collection`."""
        warn_deprecated_method("add_api_folder", "add_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        payload: dict[str, Any] = {"folder": folder_key}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = self.request(
            "POST", f"{self._api_folders_root(api_key)}/", json_body=payload
        )
        return APIFolderSummary.model_validate(data)

    def get_api_folder(
        self, api_key: APIRef, folder_key: FolderRef
    ) -> APIFolderSummary:
        """Deprecated alias for :meth:`get_api_collection`."""
        warn_deprecated_method("get_api_folder", "get_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        data = self.request("GET", f"{self._api_folders_root(api_key)}/{folder_key}/")
        return APIFolderSummary.model_validate(data)

    def update_api_folder(
        self,
        api_key: APIRef,
        folder_key: FolderRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APIFolderSummary:
        """Deprecated alias for :meth:`update_api_collection`."""
        warn_deprecated_method("update_api_folder", "update_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        payload: dict[str, Any] = {}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = self.request(
            "PUT", f"{self._api_folders_root(api_key)}/{folder_key}/", json_body=payload
        )
        return APIFolderSummary.model_validate(data)

    def remove_api_folder(self, api_key: APIRef, folder_key: FolderRef) -> None:
        """Deprecated alias for :meth:`remove_api_collection`."""
        warn_deprecated_method("remove_api_folder", "remove_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        self.request(
            "DELETE",
            f"{self._api_folders_root(api_key)}/{folder_key}/",
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Management role operations
    # ------------------------------------------------------------------ #

    def get_my_permissions(self) -> MyPermissions:
        """Read what the authenticated caller may do in this environment.

        Works for a user token and for a Management API key of this environment. A
        caller with no grants at all is a ``403``; a key of another environment is a
        ``404 environment_not_found``.
        """
        data = self.request("GET", f"{self._my_permissions_root()}/")
        return MyPermissions.model_validate(data)

    def list_management_roles(
        self, *, params: Mapping[str, Any] | None = None
    ) -> ManagementRoleList:
        """List all Management API roles in the environment.

        Args:
            params: Optional query parameters for filtering/pagination.
        """
        data = self.request("GET", f"{self._management_roles_root()}/", params=params)
        return ManagementRoleList.model_validate(data)

    def create_management_role(
        self, payload: Mapping[str, Any]
    ) -> ManagementRoleSummary:
        """Create a new Management API role.

        Args:
            payload: Role configuration including name and permissions.
        """
        data = self.request(
            "POST", f"{self._management_roles_root()}/", json_body=payload
        )
        return ManagementRoleSummary.model_validate(data)

    def get_management_role(self, role_key: ManagementRoleRef) -> ManagementRoleSummary:
        """Retrieve details for a specific Management API role.

        Args:
            role_key: Unique identifier of the role.
        """
        role_key = _resolve_key(role_key)
        data = self.request("GET", f"{self._management_role_root(role_key)}/")
        return ManagementRoleSummary.model_validate(data)

    def update_management_role(
        self, role_key: ManagementRoleRef, payload: Mapping[str, Any]
    ) -> ManagementRoleSummary:
        """Update a Management API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Fields to update.
        """
        role_key = _resolve_key(role_key)
        data = self.request(
            "PUT", f"{self._management_role_root(role_key)}/", json_body=payload
        )
        return ManagementRoleSummary.model_validate(data)

    def delete_management_role(self, role_key: ManagementRoleRef) -> None:
        """Delete a Management API role.

        Args:
            role_key: Unique identifier of the role to delete.
        """
        role_key = _resolve_key(role_key)
        self.request(
            "DELETE", f"{self._management_role_root(role_key)}/", parse_json=False
        )

    def list_management_role_permissions(
        self, role_key: ManagementRoleRef
    ) -> list[RolePermission]:
        """List all permissions assigned to a Management API role.

        Args:
            role_key: Unique identifier of the role.
        """
        role_key = _resolve_key(role_key)
        payload = self.request("GET", f"{self._role_permissions_root(role_key)}/")
        return [
            RolePermission.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    def upsert_management_role_permission(
        self,
        role_key: ManagementRoleRef,
        payload: Mapping[str, Any],
    ) -> RolePermission:
        """Create or update a permission for a Management API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Permission configuration.
        """
        role_key = _resolve_key(role_key)
        data = self.request(
            "POST", f"{self._role_permissions_root(role_key)}/", json_body=payload
        )
        return RolePermission.model_validate(data)

    def delete_management_role_permission(
        self, role_key: ManagementRoleRef, content_type: str
    ) -> None:
        """Delete a permission from a Management API role.

        Args:
            role_key: Unique identifier of the role.
            content_type: Content type of the permission to delete.
        """
        role_key = _resolve_key(role_key)
        params = {"content_type": content_type}
        self.request(
            "DELETE",
            f"{self._role_permissions_root(role_key)}/",
            params=params,
            parse_json=False,
        )

    def replace_management_role_permissions(
        self,
        role_key: ManagementRoleRef,
        permissions: list[Mapping[str, Any]],
    ) -> list[RolePermission]:
        """Replace all permissions for a Management API role.

        Args:
            role_key: Unique identifier of the role.
            permissions: List of permission configurations to set.
        """
        role_key = _resolve_key(role_key)
        data = (
            self.request(
                "POST",
                f"{self._role_permissions_batch(role_key)}/",
                json_body=permissions,
            )
            or []
        )
        return [RolePermission.model_validate(item) for item in data]

    def list_management_permission_objects(
        self, role_key: ManagementRoleRef, *, content_type: str
    ) -> list[RolePermissionObject]:
        """List permission objects for a Management API role.

        Args:
            role_key: Unique identifier of the role.
            content_type: Content type to filter by.
        """
        role_key = _resolve_key(role_key)
        params = {"content_type": content_type}
        payload = self.request(
            "GET", f"{self._role_permission_objects_root(role_key)}/", params=params
        )
        return [
            RolePermissionObject.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    def add_management_permission_object(
        self,
        role_key: ManagementRoleRef,
        payload: Mapping[str, Any],
    ) -> RolePermissionObject:
        """Add a permission object to a Management API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Permission object configuration.
        """
        role_key = _resolve_key(role_key)
        data = self.request(
            "POST",
            f"{self._role_permission_objects_root(role_key)}/",
            json_body=payload,
        )
        return RolePermissionObject.model_validate(
            _coerce_permission_object_payload(data, payload)
        )

    def delete_management_permission_object(
        self,
        role_key: ManagementRoleRef,
        payload: Mapping[str, Any],
    ) -> None:
        """Delete a permission object from a Management API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Permission object to delete.
        """
        role_key = _resolve_key(role_key)
        self.request(
            "DELETE",
            f"{self._role_permission_objects_root(role_key)}/",
            json_body=payload,
            parse_json=False,
        )

    def list_flux_roles(
        self, *, params: Mapping[str, Any] | None = None
    ) -> FluxRoleList:
        """List all Flux API roles in the environment.

        Args:
            params: Optional query parameters for filtering/pagination.
        """
        data = self.request("GET", f"{self._flux_roles_root()}/", params=params)
        return FluxRoleList.model_validate(data)

    def create_flux_role(self, payload: Mapping[str, Any]) -> FluxRoleSummary:
        """Create a new Flux API role.

        Args:
            payload: Role configuration including name and permissions.
        """
        data = self.request("POST", f"{self._flux_roles_root()}/", json_body=payload)
        return FluxRoleSummary.model_validate(data)

    def get_flux_role(self, role_key: FluxRoleRef) -> FluxRoleSummary:
        """Retrieve details for a specific Flux API role.

        Args:
            role_key: Unique identifier of the role.
        """
        role_key = _resolve_key(role_key)
        data = self.request("GET", f"{self._flux_role_root(role_key)}/")
        return FluxRoleSummary.model_validate(data)

    def update_flux_role(
        self, role_key: FluxRoleRef, payload: Mapping[str, Any]
    ) -> FluxRoleSummary:
        """Update a Flux API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Fields to update.
        """
        role_key = _resolve_key(role_key)
        data = self.request(
            "PUT", f"{self._flux_role_root(role_key)}/", json_body=payload
        )
        return FluxRoleSummary.model_validate(data)

    def delete_flux_role(self, role_key: FluxRoleRef) -> None:
        """Delete a Flux API role.

        Args:
            role_key: Unique identifier of the role to delete.
        """
        role_key = _resolve_key(role_key)
        self.request("DELETE", f"{self._flux_role_root(role_key)}/", parse_json=False)

    def list_flux_role_permissions(self, role_key: FluxRoleRef) -> list[RolePermission]:
        """List all permissions assigned to a Flux API role.

        Args:
            role_key: Unique identifier of the role.
        """
        role_key = _resolve_key(role_key)
        payload = self.request("GET", f"{self._flux_role_permissions_root(role_key)}/")
        return [
            RolePermission.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    def upsert_flux_role_permission(
        self, role_key: FluxRoleRef, payload: Mapping[str, Any]
    ) -> RolePermission:
        """Create or update a permission for a Flux API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Permission configuration.
        """
        role_key = _resolve_key(role_key)
        data = self.request(
            "POST", f"{self._flux_role_permissions_root(role_key)}/", json_body=payload
        )
        return RolePermission.model_validate(data)

    def delete_flux_role_permission(
        self, role_key: FluxRoleRef, content_type: str
    ) -> None:
        """Delete a permission from a Flux API role.

        Args:
            role_key: Unique identifier of the role.
            content_type: Content type of the permission to delete.
        """
        role_key = _resolve_key(role_key)
        self.request(
            "DELETE",
            f"{self._flux_role_permissions_root(role_key)}/",
            params={"content_type": content_type},
            parse_json=False,
        )

    def replace_flux_role_permissions(
        self,
        role_key: FluxRoleRef,
        permissions: list[Mapping[str, Any]],
    ) -> list[RolePermission]:
        """Replace all permissions for a Flux API role.

        Args:
            role_key: Unique identifier of the role.
            permissions: List of permission configurations to set.
        """
        role_key = _resolve_key(role_key)
        payload = (
            self.request(
                "POST",
                f"{self._flux_role_permissions_batch(role_key)}/",
                json_body=permissions,
            )
            or []
        )
        return [RolePermission.model_validate(item) for item in payload]

    def list_flux_permission_objects(
        self, role_key: FluxRoleRef, *, content_type: str
    ) -> list[RolePermissionObject]:
        """List permission objects for a Flux API role.

        Args:
            role_key: Unique identifier of the role.
            content_type: Content type to filter by.
        """
        role_key = _resolve_key(role_key)
        payload = self.request(
            "GET",
            f"{self._flux_role_permission_objects_root(role_key)}/",
            params={"content_type": content_type},
        )
        return [
            RolePermissionObject.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    def add_flux_permission_object(
        self, role_key: FluxRoleRef, payload: Mapping[str, Any]
    ) -> RolePermissionObject:
        """Add a permission object to a Flux API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Permission object configuration.
        """
        role_key = _resolve_key(role_key)
        data = self.request(
            "POST",
            f"{self._flux_role_permission_objects_root(role_key)}/",
            json_body=payload,
        )
        return RolePermissionObject.model_validate(
            _coerce_permission_object_payload(data, payload)
        )

    def delete_flux_permission_object(
        self, role_key: FluxRoleRef, payload: Mapping[str, Any]
    ) -> None:
        """Delete a permission object from a Flux API role.

        Args:
            role_key: Unique identifier of the role.
            payload: Permission object to delete.
        """
        role_key = _resolve_key(role_key)
        self.request(
            "DELETE",
            f"{self._flux_role_permission_objects_root(role_key)}/",
            json_body=payload,
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Collection operations (canonical going forward)
    # ------------------------------------------------------------------ #

    def list_collections(
        self, *, params: Mapping[str, Any] | None = None
    ) -> CollectionList:
        """List all collections in the environment.

        Args:
            params: Optional query parameters for filtering/pagination.
        """
        data = self.request("GET", f"{self._collections_tree_root()}/", params=params)
        return CollectionList.model_validate(data)

    def get_collection(self, collection_key: CollectionRef) -> CollectionSummary:
        """Retrieve details for a specific collection by key.

        Args:
            collection_key: Unique identifier of the collection.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "GET", f"{self._collections_tree_item()}/", params={"key": collection_key}
        )
        return CollectionSummary.model_validate(data)

    def get_collection_by_path(self, path: str) -> CollectionSummary:
        """Retrieve details for a collection by its hierarchical path.

        Args:
            path: Hierarchical path to the collection (e.g., "parent/child").
        """
        data = self.request(
            "GET", f"{self._collections_tree_item()}/", params={"path": path}
        )
        return CollectionSummary.model_validate(data)

    def list_collection_tree(
        self,
        *,
        key: str | None = None,
        mode: str | None = None,
    ) -> CollectionList:
        """List collections as a hierarchical tree.

        Args:
            key: Optional root collection key to start from.
            mode: Tree traversal mode.
        """
        params: dict[str, Any] = {}
        if key:
            params["key"] = key
        if mode:
            params["mode"] = mode
        data = self.request(
            "GET", f"{self._collections_tree_root()}/", params=params or None
        )
        return CollectionList.model_validate(data)

    def create_collection(self, payload: Mapping[str, Any]) -> CollectionSummary:
        """Create a new collection.

        Args:
            payload: Collection configuration including name, alias, folder_type, and
                content_type. JSON wire field names (``folder_type``, etc.) are
                preserved for backwards compatibility.
        """
        data = self.request(
            "POST", f"{self._collections_tree_root()}/", json_body=payload
        )
        return CollectionSummary.model_validate(data)

    def update_collection(
        self, collection_key: CollectionRef, payload: Mapping[str, Any]
    ) -> CollectionSummary:
        """Update a collection's configuration.

        Args:
            collection_key: Unique identifier of the collection.
            payload: Fields to update.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "PUT",
            f"{self._collections_tree_item()}/",
            params={"key": collection_key},
            json_body=payload,
        )
        return CollectionSummary.model_validate(data)

    def patch_collection(
        self, collection_key: CollectionRef, payload: Mapping[str, Any]
    ) -> CollectionSummary:
        """Write the given fields of a collection and leave the rest alone.

        ``update_collection`` replaces the whole record; this does not. An omitted
        ``parent`` keeps the collection where it is, and ``{"parent": None}`` moves
        it to the root.

        Args:
            collection_key: Unique identifier of the collection.
            payload: Only the fields to change.

        Returns:
            The whole collection as stored.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "PATCH",
            f"{self._collections_tree_item()}/",
            params={"key": collection_key},
            json_body=payload,
        )
        return CollectionSummary.model_validate(data)

    def delete_collection(self, collection_key: CollectionRef) -> None:
        """Delete a collection.

        Args:
            collection_key: Unique identifier of the collection to delete.
        """
        collection_key = _resolve_key(collection_key)
        self.request(
            "DELETE",
            f"{self._collections_tree_item()}/",
            params={"key": collection_key},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Folder operations (deprecated — hit the legacy /folders/ URL alias on
    # the server; method body unchanged from pre-rename for wire-compat. The
    # only behavioural change is a one-shot DeprecationWarning. Will be
    # removed in 1.0; new code should use the Collection methods above.)
    # ------------------------------------------------------------------ #

    def list_folders(self, *, params: Mapping[str, Any] | None = None) -> FolderList:
        """Deprecated alias for :meth:`list_collections`. Hits /folders/ URL."""
        warn_deprecated_method("list_folders", "list_collections")
        data = self.request("GET", f"{self._folders_tree_root()}/", params=params)
        return FolderList.model_validate(data)

    def get_folder(self, folder_key: FolderRef) -> FolderSummary:
        """Deprecated alias for :meth:`get_collection`. Hits /folders/ URL."""
        warn_deprecated_method("get_folder", "get_collection")
        folder_key = _resolve_key(folder_key)
        data = self.request(
            "GET", f"{self._folders_tree_item()}/", params={"key": folder_key}
        )
        return FolderSummary.model_validate(data)

    def get_folder_by_path(self, path: str) -> FolderSummary:
        """Deprecated alias for :meth:`get_collection_by_path`. Hits /folders/ URL."""
        warn_deprecated_method("get_folder_by_path", "get_collection_by_path")
        data = self.request(
            "GET", f"{self._folders_tree_item()}/", params={"path": path}
        )
        return FolderSummary.model_validate(data)

    def list_folder_tree(
        self,
        *,
        key: str | None = None,
        mode: str | None = None,
    ) -> FolderList:
        """Deprecated alias for :meth:`list_collection_tree`. Hits /folders/ URL."""
        warn_deprecated_method("list_folder_tree", "list_collection_tree")
        params: dict[str, Any] = {}
        if key:
            params["key"] = key
        if mode:
            params["mode"] = mode
        data = self.request(
            "GET", f"{self._folders_tree_root()}/", params=params or None
        )
        return FolderList.model_validate(data)

    def create_folder(self, payload: Mapping[str, Any]) -> FolderSummary:
        """Deprecated alias for :meth:`create_collection`. Hits /folders/ URL."""
        warn_deprecated_method("create_folder", "create_collection")
        data = self.request("POST", f"{self._folders_tree_root()}/", json_body=payload)
        return FolderSummary.model_validate(data)

    def update_folder(
        self, folder_key: FolderRef, payload: Mapping[str, Any]
    ) -> FolderSummary:
        """Deprecated alias for :meth:`update_collection`. Hits /folders/ URL."""
        warn_deprecated_method("update_folder", "update_collection")
        folder_key = _resolve_key(folder_key)
        data = self.request(
            "PUT",
            f"{self._folders_tree_item()}/",
            params={"key": folder_key},
            json_body=payload,
        )
        return FolderSummary.model_validate(data)

    def delete_folder(self, folder_key: FolderRef) -> None:
        """Deprecated alias for :meth:`delete_collection`. Hits /folders/ URL."""
        warn_deprecated_method("delete_folder", "delete_collection")
        folder_key = _resolve_key(folder_key)
        self.request(
            "DELETE",
            f"{self._folders_tree_item()}/",
            params={"key": folder_key},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Project operations
    # ------------------------------------------------------------------ #

    def list_projects(
        self, org_key: OrgRef, *, params: Mapping[str, Any] | None = None
    ) -> ProjectList:
        """List all projects in an organization.

        Args:
            org_key: Unique identifier of the organization.
            params: Optional query parameters for filtering/pagination.
        """
        org_key = _resolve_key(org_key)
        data = self.request("GET", f"{self._projects_base(org_key)}/", params=params)
        return ProjectList.model_validate(data)

    def get_project(self, org_key: OrgRef, project_key: ProjectRef) -> ProjectSummary:
        """Retrieve details for a specific project.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        data = self.request("GET", f"{self._project_root(org_key, project_key)}/")
        return ProjectSummary.model_validate(data)

    def create_project(
        self, org_key: OrgRef, payload: Mapping[str, Any]
    ) -> ProjectSummary:
        """Create a new project in an organization.

        Args:
            org_key: Unique identifier of the organization.
            payload: Project configuration including name and settings.
        """
        org_key = _resolve_key(org_key)
        data = self.request(
            "POST", f"{self._projects_base(org_key)}/", json_body=payload
        )
        return ProjectSummary.model_validate(data)

    def update_project(
        self, org_key: OrgRef, project_key: ProjectRef, payload: Mapping[str, Any]
    ) -> ProjectSummary:
        """Update a project's configuration.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            payload: Fields to update.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        data = self.request(
            "PUT", f"{self._project_root(org_key, project_key)}/", json_body=payload
        )
        return ProjectSummary.model_validate(data)

    def delete_project(self, org_key: OrgRef, project_key: ProjectRef) -> None:
        """Delete a project.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project to delete.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        self.request(
            "DELETE", f"{self._project_root(org_key, project_key)}/", parse_json=False
        )

    # ------------------------------------------------------------------ #
    # Environment operations
    # ------------------------------------------------------------------ #

    def list_environments(
        self, org_key: OrgRef, project_key: ProjectRef
    ) -> EnvironmentList:
        """List all environments in a project.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        payload = self.request(
            "GET", f"{self._environments_base(org_key, project_key)}/"
        )
        return self._coerce_environment_list(payload)

    def get_environment(
        self, org_key: OrgRef, project_key: ProjectRef, env_key: EnvironmentRef
    ) -> EnvironmentSummary:
        """Retrieve details for a specific environment.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            env_key: Unique identifier of the environment.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        data = self.request(
            "GET", f"{self._environment_root(org_key, project_key, env_key)}/"
        )
        return EnvironmentSummary.model_validate(data)

    def create_environment(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        payload: Mapping[str, Any],
    ) -> EnvironmentSummary:
        """Create a new environment in a project.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            payload: Environment configuration including name and region.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        data = self.request(
            "POST",
            f"{self._environments_base(org_key, project_key)}/",
            json_body=payload,
        )
        return EnvironmentSummary.model_validate(data)

    def update_environment(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        env_key: EnvironmentRef,
        payload: Mapping[str, Any],
    ) -> EnvironmentSummary:
        """Update an environment's configuration.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            env_key: Unique identifier of the environment.
            payload: Fields to update.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        data = self.request(
            "PUT",
            f"{self._environment_root(org_key, project_key, env_key)}/",
            json_body=payload,
        )
        return EnvironmentSummary.model_validate(data)

    def delete_environment(
        self, org_key: OrgRef, project_key: ProjectRef, env_key: EnvironmentRef
    ) -> None:
        """Delete an environment.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            env_key: Unique identifier of the environment to delete.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        self.request(
            "DELETE",
            f"{self._environment_root(org_key, project_key, env_key)}/",
            parse_json=False,
        )

    def toggle_environment(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        env_key: EnvironmentRef,
        *,
        is_enabled: bool,
    ) -> None:
        """Enable or disable an environment.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            env_key: Unique identifier of the environment.
            is_enabled: Whether the environment should be enabled.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        self.request(
            "POST",
            f"{self._environment_root(org_key, project_key, env_key)}/toggle/",
            json_body={"is_enabled": is_enabled},
            parse_json=False,
        )

    def update_environment_protection(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        env_key: EnvironmentRef,
        *,
        protection_level: str,
        protection_reason: str | None = None,
    ) -> EnvironmentSummary:
        """Set protection level for an environment.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            env_key: Unique identifier of the environment.
            protection_level: Protection level (e.g., "none", "read_only", "locked").
            protection_reason: Optional reason for the protection.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        payload: dict[str, Any] = {"protection_level": protection_level}
        if protection_reason is not None:
            payload["protection_reason"] = protection_reason
        data = self.request(
            "PATCH",
            f"{self._environment_root(org_key, project_key, env_key)}/protection/",
            json_body=payload,
        )
        return EnvironmentSummary.model_validate(data)

    def clear_environment_protection(
        self, org_key: OrgRef, project_key: ProjectRef, env_key: EnvironmentRef
    ) -> EnvironmentSummary:
        """Remove protection from an environment.

        Args:
            org_key: Unique identifier of the organization.
            project_key: Unique identifier of the project.
            env_key: Unique identifier of the environment.
        """
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        return self.update_environment_protection(
            org_key,
            project_key,
            env_key,
            protection_level="none",
        )

    # ------------------------------------------------------------------ #
    # Locale operations
    # ------------------------------------------------------------------ #

    def list_locales(self) -> LocaleList:
        """List all locales configured in the environment."""
        payload = self.request("GET", f"{self._locales_root()}/") or []
        return [LocaleSummary.model_validate(item) for item in payload]

    def create_locale(self, payload: Mapping[str, Any]) -> LocaleSummary:
        """Create a new locale.

        Args:
            payload: Locale configuration including code and name.
        """
        data = self.request("POST", f"{self._locales_root()}/", json_body=payload)
        return LocaleSummary.model_validate(data)

    def get_locale(self, code: str) -> LocaleSummary:
        """Retrieve details for a specific locale.

        Args:
            code: Locale code (e.g., "en-US", "de-DE").
        """
        data = self.request("GET", f"{self._locale_root(code)}/")
        return LocaleSummary.model_validate(data)

    def update_locale(self, code: str, payload: Mapping[str, Any]) -> LocaleSummary:
        """Update a locale's configuration.

        Args:
            code: Locale code.
            payload: Fields to update.
        """
        data = self.request("PUT", f"{self._locale_root(code)}/", json_body=payload)
        return LocaleSummary.model_validate(data)

    def delete_locale(self, code: str) -> None:
        """Delete a locale.

        Args:
            code: Locale code to delete.
        """
        self.request("DELETE", f"{self._locale_root(code)}/", parse_json=False)

    # ------------------------------------------------------------------ #
    # Component operations
    # ------------------------------------------------------------------ #

    def list_components(
        self, *, params: Mapping[str, Any] | None = None
    ) -> ComponentList:
        """List all reusable components in the environment.

        Args:
            params: Optional query parameters for filtering/pagination.
        """
        data = self.request("GET", f"{self._components_root()}/", params=params)
        return ComponentList.model_validate(data)

    def get_component(self, component_key: ComponentRef) -> ComponentSummary:
        """Retrieve details for a specific component.

        Args:
            component_key: Unique identifier of the component.
        """
        component_key = _resolve_key(component_key)
        data = self.request("GET", f"{self._component_root(component_key)}/")
        return ComponentSummary.model_validate(data)

    def create_component(self, payload: Mapping[str, Any]) -> ComponentSummary:
        """Create a new reusable component.

        Args:
            payload: Component configuration including name and content_type.
        """
        data = self.request("POST", f"{self._components_root()}/", json_body=payload)
        return ComponentSummary.model_validate(data)

    def update_component(
        self, component_key: ComponentRef, payload: Mapping[str, Any]
    ) -> ComponentSummary:
        """Update a component's configuration.

        Args:
            component_key: Unique identifier of the component.
            payload: Fields to update.
        """
        component_key = _resolve_key(component_key)
        data = self.request(
            "PUT", f"{self._component_root(component_key)}/", json_body=payload
        )
        return ComponentSummary.model_validate(data)

    def patch_component(
        self, component_key: ComponentRef, payload: Mapping[str, Any]
    ) -> ComponentSummary:
        """Write the given fields of a component and leave the rest alone.

        Args:
            component_key: Unique identifier of the component.
            payload: Only the fields to change.

        Returns:
            The whole component as stored.
        """
        component_key = _resolve_key(component_key)
        data = self.request(
            "PATCH", f"{self._component_root(component_key)}/", json_body=payload
        )
        return ComponentSummary.model_validate(data)

    def delete_component(self, component_key: ComponentRef) -> None:
        """Delete a component.

        Args:
            component_key: Unique identifier of the component to delete.
        """
        component_key = _resolve_key(component_key)
        self.request(
            "DELETE", f"{self._component_root(component_key)}/", parse_json=False
        )

    def list_component_versions(
        self,
        component_key: ComponentRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> SchemaVersionList:
        """List all schema versions for a component.

        Args:
            component_key: Unique identifier of the component.
            params: Optional query parameters for filtering/pagination.
        """
        component_key = _resolve_key(component_key)
        data = self.request(
            "GET", f"{self._component_versions_base(component_key)}/", params=params
        )
        return SchemaVersionList.model_validate(data)

    def create_component_version(
        self,
        component_key: ComponentRef,
        payload: Mapping[str, Any],
        *,
        copy_from: SchemaVersionRef | None = None,
    ) -> SchemaVersionSummary:
        """Create a new schema version for a component.

        Args:
            component_key: Unique identifier of the component.
            payload: Version configuration including name.
            copy_from: Optional version key to copy schema from.
        """
        component_key = _resolve_key(component_key)
        copy_from = _resolve_key(copy_from) if copy_from is not None else None
        params = {"copy_from": copy_from} if copy_from else None
        data = self.request(
            "POST",
            f"{self._component_versions_base(component_key)}/",
            params=params,
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    def get_component_version(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        *,
        include_schema: bool | None = None,
    ) -> SchemaVersionSummary:
        """Retrieve details for a specific component version.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version.
            include_schema: Whether to include the full schema definition.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        params = (
            {"include_schema": str(include_schema).lower()}
            if include_schema is not None
            else None
        )
        data = self.request(
            "GET",
            f"{self._component_versions_base(component_key)}/{version_key}/",
            params=params,
        )
        return SchemaVersionSummary.model_validate(data)

    def publish_component_version(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
    ) -> SchemaVersionSummary:
        """Publish a component version, making it available for use.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version to publish.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "POST",
            f"{self._component_versions_base(component_key)}/{version_key}/publish/",
            json_body=None,
        )
        return SchemaVersionSummary.model_validate(data)

    def update_component_version(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> SchemaVersionSummary:
        """Update a component version's configuration.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version.
            payload: Fields to update.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "PUT",
            f"{self._component_versions_base(component_key)}/{version_key}/",
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    def delete_component_version(
        self, component_key: ComponentRef, version_key: SchemaVersionRef
    ) -> None:
        """Delete a component version.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version to delete.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        self.request(
            "DELETE",
            f"{self._component_versions_base(component_key)}/{version_key}/",
            parse_json=False,
        )

    def list_component_fields(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FieldList:
        """List all fields in a component version's schema.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version.
            params: Optional query parameters for filtering.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "GET",
            f"{self._component_schema_tree(component_key, version_key)}/",
            params=params,
        )
        return FieldList.model_validate(data)

    def create_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        """Add a new field to a component version's schema.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version.
            payload: Field configuration including name and type.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "POST",
            f"{self._component_schema_tree(component_key, version_key)}/",
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    def get_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> FieldSummary:
        """Retrieve details for a specific field in a component schema.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version.
            field_path: Path to the field (e.g., "title" or "metadata.author").
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "GET",
            f"{self._component_schema_tree(component_key, version_key)}/field/",
            params={"path": field_path},
        )
        return FieldSummary.model_validate(data)

    def update_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        field_path: str,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        """Update a field in a component schema.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version.
            field_path: Path to the field.
            payload: Fields to update.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "PUT",
            f"{self._component_schema_tree(component_key, version_key)}/field/",
            params={"path": field_path},
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    def delete_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> None:
        """Delete a field from a component schema.

        Args:
            component_key: Unique identifier of the component.
            version_key: Unique identifier of the version.
            field_path: Path to the field to delete.
        """
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        self.request(
            "DELETE",
            f"{self._component_schema_tree(component_key, version_key)}/field/",
            params={"path": field_path},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Collection schema version operations (canonical)
    # ------------------------------------------------------------------ #

    def list_collection_versions(
        self,
        collection_key: CollectionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> SchemaVersionList:
        """List all schema versions for a collection."""
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "GET", f"{self._collection_versions_base(collection_key)}/", params=params
        )
        return SchemaVersionList.model_validate(data)

    def create_collection_version(
        self,
        collection_key: CollectionRef,
        payload: Mapping[str, Any],
        *,
        copy_from: SchemaVersionRef | None = None,
    ) -> SchemaVersionSummary:
        """Create a new schema version for a collection.

        Args:
            collection_key: Unique identifier of the collection.
            payload: Version configuration including name.
            copy_from: Optional version key to copy schema from.
        """
        collection_key = _resolve_key(collection_key)
        copy_from = _resolve_key(copy_from) if copy_from is not None else None
        params = {"copy_from": copy_from} if copy_from else None
        data = self.request(
            "POST",
            f"{self._collection_versions_base(collection_key)}/",
            params=params,
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    def get_collection_version(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        *,
        include_schema: bool | None = None,
    ) -> SchemaVersionSummary:
        """Retrieve details for a specific collection schema version."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        params = (
            {"include_schema": str(include_schema).lower()}
            if include_schema is not None
            else None
        )
        data = self.request(
            "GET",
            f"{self._collection_versions_base(collection_key)}/{version_key}/",
            params=params,
        )
        return SchemaVersionSummary.model_validate(data)

    def update_collection_version(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> SchemaVersionSummary:
        """Update a collection schema version's configuration."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "PUT",
            f"{self._collection_versions_base(collection_key)}/{version_key}/",
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    def delete_collection_version(
        self, collection_key: CollectionRef, version_key: SchemaVersionRef
    ) -> None:
        """Delete a collection schema version."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        self.request(
            "DELETE",
            f"{self._collection_versions_base(collection_key)}/{version_key}/",
            parse_json=False,
        )

    def publish_collection_version(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
    ) -> SchemaVersionSummary:
        """Publish a collection schema version, making it active."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "POST",
            f"{self._collection_versions_base(collection_key)}/{version_key}/publish/",
        )
        return SchemaVersionSummary.model_validate(data)

    def sync_collection_component(
        self,
        collection_key: CollectionRef,
        *,
        field_paths: Sequence[str] | None = None,
        to_versions: Mapping[str, str] | None = None,
    ) -> SyncComponentResponse:
        """Advance pinned nested fields on a Collection to a target Component version.

        Creates a new published Collection schema version with the
        affected ``meta.component_version`` pins advanced. ``auto_update=True``
        fields and fields already at the target version are reported in
        ``skipped`` rather than advanced.

        Parameters
        ----------
        collection_key:
            The Collection to sync.
        field_paths:
            Optional list of nested field paths to advance. When omitted,
            every pinned (``auto_update=False``) nested field on the
            Collection's current version is considered.
        to_versions:
            Optional per-path override mapping field path → target
            Component Version UID. Paths not in this mapping advance to
            the referenced Component's ``current_version``. When both
            ``field_paths`` and ``to_versions`` are supplied, every key in
            ``to_versions`` must also appear in ``field_paths``.

        Returns
        -------
        SyncComponentResponse
            Summary of synced and skipped paths, plus the new
            ``schema_version`` UID (``None`` if no paths were advanced).

        Raises
        ------
        ValueError
            Locally raised before any HTTP request when both ``field_paths``
            and ``to_versions`` are supplied AND ``to_versions`` contains a
            key that is not in ``field_paths``. Mirrors the server-side
            validator so the misuse surfaces at the call-site.
        FoxnoseAPIError
            On 409 ``component_sync_conflict`` when the target version
            would break existing resources, on 422 ``too_many_versions``
            when the Collection's schema quota is exhausted, on 404 when
            the Collection or a specified target version is missing, or
            on 422 ``validation_error`` when the request body is invalid.
        """
        collection_key = _resolve_key(collection_key)
        # Client-side invariant (mirrors server validator): every key in
        # to_versions must also appear in field_paths when both are supplied.
        # Catch the misuse locally instead of round-tripping a 422.
        if field_paths is not None and to_versions:
            extras = set(to_versions.keys()) - set(field_paths)
            if extras:
                raise ValueError(
                    "to_versions includes paths not present in field_paths: "
                    f"{sorted(extras)}"
                )
        body: dict[str, Any] = {}
        if field_paths is not None:
            body["field_paths"] = list(field_paths)
        if to_versions is not None:
            body["to_versions"] = dict(to_versions)
        data = self.request(
            "POST",
            f"{self._collection_sync_component(collection_key)}/",
            json_body=body,
        )
        return SyncComponentResponse.model_validate(data)

    # ------------------------------------------------------------------ #
    # Folder schema version operations (deprecated)
    # ------------------------------------------------------------------ #

    def list_folder_versions(
        self,
        folder_key: FolderRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> SchemaVersionList:
        """Deprecated alias for :meth:`list_collection_versions`."""
        warn_deprecated_method("list_folder_versions", "list_collection_versions")
        folder_key = _resolve_key(folder_key)
        data = self.request(
            "GET", f"{self._folder_versions_base(folder_key)}/", params=params
        )
        return SchemaVersionList.model_validate(data)

    def create_folder_version(
        self,
        folder_key: FolderRef,
        payload: Mapping[str, Any],
        *,
        copy_from: SchemaVersionRef | None = None,
    ) -> SchemaVersionSummary:
        """Deprecated alias for :meth:`create_collection_version`."""
        warn_deprecated_method("create_folder_version", "create_collection_version")
        folder_key = _resolve_key(folder_key)
        copy_from = _resolve_key(copy_from) if copy_from is not None else None
        params = {"copy_from": copy_from} if copy_from else None
        data = self.request(
            "POST",
            f"{self._folder_versions_base(folder_key)}/",
            params=params,
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    def get_folder_version(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        *,
        include_schema: bool | None = None,
    ) -> SchemaVersionSummary:
        """Deprecated alias for :meth:`get_collection_version`."""
        warn_deprecated_method("get_folder_version", "get_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        params = (
            {"include_schema": str(include_schema).lower()}
            if include_schema is not None
            else None
        )
        data = self.request(
            "GET",
            f"{self._folder_versions_base(folder_key)}/{version_key}/",
            params=params,
        )
        return SchemaVersionSummary.model_validate(data)

    def update_folder_version(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> SchemaVersionSummary:
        """Deprecated alias for :meth:`update_collection_version`."""
        warn_deprecated_method("update_folder_version", "update_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "PUT",
            f"{self._folder_versions_base(folder_key)}/{version_key}/",
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    def delete_folder_version(
        self, folder_key: FolderRef, version_key: SchemaVersionRef
    ) -> None:
        """Deprecated alias for :meth:`delete_collection_version`."""
        warn_deprecated_method("delete_folder_version", "delete_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        self.request(
            "DELETE",
            f"{self._folder_versions_base(folder_key)}/{version_key}/",
            parse_json=False,
        )

    def publish_folder_version(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
    ) -> SchemaVersionSummary:
        """Deprecated alias for :meth:`publish_collection_version`."""
        warn_deprecated_method("publish_folder_version", "publish_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "POST",
            f"{self._folder_versions_base(folder_key)}/{version_key}/publish/",
        )
        return SchemaVersionSummary.model_validate(data)

    # ------------------------------------------------------------------ #
    # Collection schema field operations (canonical)
    # ------------------------------------------------------------------ #

    def list_collection_fields(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FieldList:
        """List all fields in a collection schema version."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "GET",
            f"{self._collection_schema_tree(collection_key, version_key)}/",
            params=params,
        )
        return FieldList.model_validate(data)

    def create_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        """Add a new field to a collection schema version."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "POST",
            f"{self._collection_schema_tree(collection_key, version_key)}/",
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    def get_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> FieldSummary:
        """Retrieve details for a specific field in a collection schema."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "GET",
            f"{self._collection_schema_tree(collection_key, version_key)}/field/",
            params={"path": field_path},
        )
        return FieldSummary.model_validate(data)

    def update_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        field_path: str,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        """Update a field in a collection schema."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "PUT",
            f"{self._collection_schema_tree(collection_key, version_key)}/field/",
            params={"path": field_path},
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    def delete_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> None:
        """Delete a field from a collection schema."""
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        self.request(
            "DELETE",
            f"{self._collection_schema_tree(collection_key, version_key)}/field/",
            params={"path": field_path},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Folder schema field operations (deprecated)
    # ------------------------------------------------------------------ #

    def list_folder_fields(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FieldList:
        """Deprecated alias for :meth:`list_collection_fields`."""
        warn_deprecated_method("list_folder_fields", "list_collection_fields")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "GET",
            f"{self._folder_schema_tree(folder_key, version_key)}/",
            params=params,
        )
        return FieldList.model_validate(data)

    def create_folder_field(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        """Deprecated alias for :meth:`create_collection_field`."""
        warn_deprecated_method("create_folder_field", "create_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "POST",
            f"{self._folder_schema_tree(folder_key, version_key)}/",
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    def get_folder_field(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> FieldSummary:
        """Deprecated alias for :meth:`get_collection_field`."""
        warn_deprecated_method("get_folder_field", "get_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "GET",
            f"{self._folder_schema_tree(folder_key, version_key)}/field/",
            params={"path": field_path},
        )
        return FieldSummary.model_validate(data)

    def update_folder_field(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        field_path: str,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        """Deprecated alias for :meth:`update_collection_field`."""
        warn_deprecated_method("update_folder_field", "update_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = self.request(
            "PUT",
            f"{self._folder_schema_tree(folder_key, version_key)}/field/",
            params={"path": field_path},
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    def delete_folder_field(
        self, folder_key: FolderRef, version_key: SchemaVersionRef, field_path: str
    ) -> None:
        """Deprecated alias for :meth:`delete_collection_field`."""
        warn_deprecated_method("delete_folder_field", "delete_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        self.request(
            "DELETE",
            f"{self._folder_schema_tree(folder_key, version_key)}/field/",
            params={"path": field_path},
            parse_json=False,
        )

    def list_resources(
        self,
        folder_key: FolderRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> ResourceList:
        """List resources inside a specific folder using limit/offset pagination."""
        folder_key = _resolve_key(folder_key)
        path = f"{self._resource_base(folder_key)}/"
        data = self.request("GET", path, params=params)
        return ResourceList.model_validate(data)

    def get_resource(
        self, folder_key: FolderRef, resource_key: ResourceRef
    ) -> ResourceSummary:
        """Retrieve metadata for a specific resource."""
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        path = f"{self._resource_base(folder_key)}/{resource_key}/"
        data = self.request("GET", path)
        return ResourceSummary.model_validate(data)

    def create_resource(
        self,
        folder_key: FolderRef,
        payload: Mapping[str, Any],
        *,
        external_id: str | None = None,
    ) -> ResourceSummary:
        """
        Create a new resource.

        Args:
            folder_key: Target folder key.
            payload: JSON payload that matches the folder schema.
            external_id: Optional external identifier for the resource.
        """
        folder_key = _resolve_key(folder_key)

        body: dict[str, Any] = dict(payload)
        if external_id is not None:
            body["external_id"] = external_id
        data = self.request(
            "POST",
            f"{self._resource_base(folder_key)}/",
            json_body=body,
        )
        return ResourceSummary.model_validate(data)

    def upsert_resource(
        self,
        folder_key: FolderRef,
        payload: Mapping[str, Any],
        *,
        external_id: str,
    ) -> ResourceSummary:
        """
        Create or update a resource by external_id.

        If no resource with the given external_id exists in the folder,
        creates a new resource with its first revision (201 Created).
        If a resource is found, creates a new revision for it (200 OK).

        Args:
            folder_key: Target folder key.
            payload: JSON payload matching the folder schema.
            external_id: External identifier for the resource (required).
        """
        folder_key = _resolve_key(folder_key)
        params: dict[str, str] = {"external_id": external_id}
        data = self.request(
            "PUT",
            f"{self._resource_base(folder_key)}/",
            params=params,
            json_body=payload,
        )
        return ResourceSummary.model_validate(data)

    def batch_upsert_resources(
        self,
        folder_key: FolderRef,
        items: Sequence[BatchUpsertItem],
        *,
        max_concurrency: int = 5,
        fail_fast: bool = False,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> BatchUpsertResult:
        """
        Upsert multiple resources concurrently using threads.

        Each item is processed via :meth:`upsert_resource`. Results are
        collected into a :class:`BatchUpsertResult` containing succeeded
        and failed lists.

        Args:
            folder_key: Target folder key (shared across all items).
            items: Sequence of :class:`BatchUpsertItem` to upsert.
            max_concurrency: Maximum number of parallel workers (default 5).
            fail_fast: If ``True``, stop on first error and raise it.
                If ``False`` (default), collect all results.
            on_progress: Optional callback invoked as
                ``(completed_count, total_count)`` after each item finishes.
        """
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        folder_key = _resolve_key(folder_key)
        total = len(items)
        if total == 0:
            return BatchUpsertResult()

        succeeded: list[ResourceSummary] = []
        failed: list[BatchItemError] = []
        completed = 0

        with concurrent.futures.ThreadPoolExecutor(
            max_workers=max_concurrency,
        ) as executor:
            future_to_item: dict[
                concurrent.futures.Future[ResourceSummary],
                tuple[int, BatchUpsertItem],
            ] = {
                executor.submit(
                    self.upsert_resource,
                    folder_key,
                    item.payload,
                    external_id=item.external_id,
                ): (idx, item)
                for idx, item in enumerate(items)
            }

            for future in concurrent.futures.as_completed(future_to_item):
                idx, item = future_to_item[future]
                try:
                    result = future.result()
                    succeeded.append(result)
                except Exception as exc:
                    if fail_fast:
                        # Cancel remaining futures and propagate.
                        for f in future_to_item:
                            f.cancel()
                        raise
                    failed.append(
                        BatchItemError(
                            index=idx,
                            external_id=item.external_id,
                            exception=exc,
                        )
                    )
                finally:
                    completed += 1
                    if on_progress is not None:
                        try:
                            on_progress(completed, total)
                        except Exception:
                            pass

        return BatchUpsertResult(succeeded=succeeded, failed=failed)

    def update_resource(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        payload: Mapping[str, Any],
    ) -> ResourceSummary:
        """Update a resource by creating a new revision payload."""
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        path = f"{self._resource_base(folder_key)}/{resource_key}/"
        self.request("PUT", path, json_body=payload, parse_json=False)
        return self.get_resource(folder_key, resource_key)

    def delete_resource(self, folder_key: FolderRef, resource_key: ResourceRef) -> None:
        """Delete a resource."""
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        path = f"{self._resource_base(folder_key)}/{resource_key}/"
        self.request("DELETE", path, parse_json=False)

    def get_resource_data(
        self, folder_key: FolderRef, resource_key: ResourceRef
    ) -> Mapping[str, Any]:
        """Fetch the published JSON data for a resource."""
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        path = f"{self._resource_base(folder_key)}/{resource_key}/data/"
        return self.request("GET", path)

    def list_revisions(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> RevisionList:
        """List all revisions for a resource.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            params: Optional query parameters for filtering/pagination.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        path = f"{self._revision_base(folder_key, resource_key)}/"
        data = self.request("GET", path, params=params)
        return RevisionList.model_validate(data)

    def create_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        payload: Mapping[str, Any],
    ) -> RevisionSummary:
        """Create a new revision for a resource.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            payload: Revision data matching the folder schema.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        path = f"{self._revision_base(folder_key, resource_key)}/"
        data = self.request("POST", path, json_body=payload)
        return RevisionSummary.model_validate(data)

    def get_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> RevisionSummary:
        """Retrieve details for a specific revision.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            revision_key: Unique identifier of the revision.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        path = f"{self._revision_base(folder_key, resource_key)}/{revision_key}/"
        data = self.request("GET", path)
        return RevisionSummary.model_validate(data)

    def update_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
        payload: Mapping[str, Any],
    ) -> RevisionSummary:
        """Update a revision's data.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            revision_key: Unique identifier of the revision.
            payload: Updated revision data.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        path = f"{self._revision_base(folder_key, resource_key)}/{revision_key}/"
        data = self.request("PUT", path, json_body=payload)
        return RevisionSummary.model_validate(data)

    def delete_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> None:
        """Delete a revision.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            revision_key: Unique identifier of the revision to delete.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        path = f"{self._revision_base(folder_key, resource_key)}/{revision_key}/"
        self.request("DELETE", path, parse_json=False)

    def publish_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
        payload: Mapping[str, Any] | None = None,
    ) -> RevisionSummary:
        """Publish a revision, making it the active version of the resource.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            revision_key: Unique identifier of the revision to publish.
            payload: Optional publish configuration.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        path = (
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/publish/"
        )
        data = self.request("POST", path, json_body=payload)
        return RevisionSummary.model_validate(data)

    def validate_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> Mapping[str, Any]:
        """Validate a revision before publishing.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            revision_key: Unique identifier of the revision.

        Returns:
            Validation result containing any errors found.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        path = (
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/validate/"
        )
        return self.request("POST", path)

    def get_revision_data(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> Mapping[str, Any]:
        """Fetch the JSON data for a specific revision.

        Args:
            folder_key: Unique identifier of the folder.
            resource_key: Unique identifier of the resource.
            revision_key: Unique identifier of the revision.
        """
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        path = f"{self._revision_base(folder_key, resource_key)}/{revision_key}/data/"
        return self.request("GET", path)

    # ------------------------------------------------------------------ #
    # Files
    # ------------------------------------------------------------------ #

    def list_upload_links(
        self,
        collection_key: CollectionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> UploadLinkList:
        """List a files collection's upload links, newest first.

        Args:
            collection_key: Key of the files collection.
            params: Optional ``limit`` (at most 100), ``offset`` and ``state``:
                ``active``, ``ended`` or ``all`` (the default).
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "GET", f"{self._upload_links_root(collection_key)}/", params=params
        )
        return UploadLinkList.model_validate(data)

    def create_upload_link(
        self,
        collection_key: CollectionRef,
        *,
        owner: ResourceRef,
        title: str,
        instructions: str | None = None,
        max_files: int | None = None,
        allowed_kinds: Sequence[str] | None = None,
        expires_in: int | None = None,
    ) -> UploadLinkCreated:
        """Create an upload link: a hosted page where an end user adds files.

        The collection must be strict. Works with a user token or a Management API
        key of this environment. Read the link back with :meth:`get_upload_link`;
        the Flux upload status answers only for the Flux key that started an
        upload, never for a link made here.

        ``upload_url`` carries the link's token and is returned only by this call.

        Args:
            collection_key: Key of the files collection.
            owner: The parent record that owns the uploaded files. The caller must
                be able to read it.
            title: Heading of the hosted page: 1 to 80 characters, one line.
            instructions: Plain text under the heading, up to 500 characters.
            max_files: How many files the link accepts, from 1 to 10 (default 1).
            allowed_kinds: Narrows the collection's kinds for this link: any of
                ``"image"``, ``"document"``, ``"archive"``.
            expires_in: The link's lifetime in seconds, from 300 (5 minutes) to
                86400 (24 hours). Without it, the link lasts 30 minutes.
        """
        collection_key = _resolve_key(collection_key)
        body = _upload_link_body(
            owner=owner,
            title=title,
            instructions=instructions,
            max_files=max_files,
            allowed_kinds=allowed_kinds,
            expires_in=expires_in,
        )
        data = self._transport.request(
            "POST",
            f"{self._upload_links_root(collection_key)}/",
            json_body=body,
            allow_retries=False,
        )
        return UploadLinkCreated.model_validate(data)

    def get_upload_link(
        self, collection_key: CollectionRef, upload_id: str
    ) -> UploadLink:
        """Read one upload link with its sessions and the status of each file.

        Args:
            collection_key: Key of the files collection.
            upload_id: The link's ``upload_id``.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "GET", f"{self._upload_link_root(collection_key, upload_id)}/"
        )
        return UploadLink.model_validate(data)

    def revoke_upload_link(
        self, collection_key: CollectionRef, upload_id: str
    ) -> UploadLink:
        """Revoke an upload link. Revoking a revoked link returns the same state.

        Files already uploaded through the link are not affected.

        Args:
            collection_key: Key of the files collection.
            upload_id: The link's ``upload_id``.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "POST", f"{self._upload_link_root(collection_key, upload_id)}/revoke/"
        )
        return UploadLink.model_validate(data)

    def get_file_analysis(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Read a record's file: its verdict, the checks that ran and every finding.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/analysis/"
        )
        return FileRecordView.model_validate(data)

    def approve_file(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Release a file held for a reviewer.

        The answer's ``outcome`` says what happened; a publish that goes back
        through processing completes on its own. A file no reviewer holds is
        ``409 file_not_in_review``, ``file_not_ready`` or ``file_erased``.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = self._transport.request(
            "POST",
            f"{self._file_root(collection_key, resource_key)}/approve/",
            allow_retries=False,
        )
        return FileRecordView.model_validate(data)

    def reject_file(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Reject a file held for a reviewer. Repeating it returns the same state.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = self.request(
            "POST", f"{self._file_root(collection_key, resource_key)}/reject/"
        )
        return FileRecordView.model_validate(data)

    def reanalyze_file(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Analyze a file again under the collection's live policy.

        Accepted work runs in the background; a published generation keeps serving
        until the new one publishes. A ``storage_only`` collection answers
        ``409 reanalysis_requires_agent_ready``. This is paid processing: a refusal
        over the plan raises :class:`FilesQuotaExceeded`, a quota that cannot be read
        raises :class:`FilesQuotaUnavailable`, and over a budget is ``429``.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = self._transport.request(
            "POST",
            f"{self._file_root(collection_key, resource_key)}/reanalyze/",
            allow_retries=False,
        )
        return FileRecordView.model_validate(data)

    def get_file_original(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileDownload:
        """Get a short-lived link to a record's original file.

        A state that cannot be downloaded now is a ``409``: ``detail["reason"]`` of
        the raised error names it. Check ``warnings`` before opening the file.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/file/original/"
        )
        return FileDownload.model_validate(data)

    def get_file_safe_copy(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileDownload:
        """Get a short-lived link to a record's safe copy.

        It is an image-only PDF, or a PNG for an image: read ``content_type``.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/file/safe-copy/"
        )
        return FileDownload.model_validate(data)

    def get_file_page(
        self, collection_key: CollectionRef, resource_key: ResourceRef, page: int
    ) -> FileDownload:
        """Get a short-lived link to the redacted PNG of one page.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
            page: Page number.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/file/pages/{page}/"
        )
        return FileDownload.model_validate(data)

    def get_file_page_detail(
        self, collection_key: CollectionRef, resource_key: ResourceRef, page: int
    ) -> FilePageDetail:
        """Read one page: its redacted image, what was withheld, its tables and the
        text an agent receives.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
            page: Page number.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        root = self._file_root(collection_key, resource_key)
        data = self.request("GET", f"{root}/file/pages/{page}/detail/")
        return FilePageDetail.model_validate(data)

    def list_file_tombstones(
        self,
        collection_key: CollectionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FileTombstoneList:
        """List a collection's blocked and rejected files, newest first.

        Args:
            collection_key: Key of the files collection.
            params: Optional ``limit`` (at most 100) and ``offset``.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "GET", f"{self._file_tombstones_root(collection_key)}/", params=params
        )
        return FileTombstoneList.model_validate(data)

    def get_files_policy(self, collection_key: CollectionRef) -> FilesPolicy:
        """Read a collection's live files policy.

        Args:
            collection_key: Key of the files collection.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request("GET", f"{self._files_policy_root(collection_key)}/")
        return FilesPolicy.model_validate(data)

    def update_files_policy(
        self,
        collection_key: CollectionRef,
        payload: FilesPolicyBody | Mapping[str, Any],
    ) -> FilesPolicy:
        """Replace a collection's files policy with a new version.

        A full replacement: an omitted field takes its default. Sending the live
        body again creates no version.

        Args:
            collection_key: Key of the files collection.
            payload: The policy body.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "PUT",
            f"{self._files_policy_root(collection_key)}/",
            json_body=_files_policy_body(payload),
        )
        return FilesPolicy.model_validate(data)

    def list_file_review_queue(
        self,
        *,
        collection: CollectionRef | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> FileReviewQueue:
        """List the files held for a reviewer in this environment, newest first.

        Args:
            collection: Narrows the queue to one collection. One the caller cannot
                read, or that does not exist, is an empty page.
            params: Optional ``limit`` (at most 100) and ``offset``.
        """
        query = dict(params or {})
        if collection is not None:
            query["collection"] = _resolve_key(collection)
        data = self.request("GET", f"{self._files_review_root()}/", params=query)
        return FileReviewQueue.model_validate(data)

    # ------------------------------------------------------------------ #
    # Webhooks
    # ------------------------------------------------------------------ #

    def list_webhook_endpoints(
        self, *, params: Mapping[str, Any] | None = None
    ) -> WebhookEndpointList:
        """List the environment's webhook endpoints, newest first.

        Each item carries ``stats_24h``. Secrets are never included.

        Args:
            params: Optional ``status`` (``active``, ``paused`` or ``disabled``),
                ``limit`` (at most 200) and ``offset``.
        """
        data = self.request("GET", f"{self._webhooks_root()}/endpoints/", params=params)
        return WebhookEndpointList.model_validate(data)

    def create_webhook_endpoint(
        self,
        *,
        url: str,
        event_types: Sequence[str],
        description: str | None = None,
        collection_keys: Sequence[CollectionRef] | None = None,
        payload_mode: str | None = None,
        version: int | None = None,
    ) -> WebhookEndpointCreated:
        """Create a webhook endpoint.

        The answer carries the signing ``secret``; read it again later with
        :meth:`get_webhook_endpoint_secret`. An environment holds at most 20
        endpoints (``WebhookEndpointLimitExceeded``). A ``content`` endpoint also
        needs read access to the content it will deliver.

        Args:
            url: The ``https`` URL deliveries are sent to.
            event_types: Event types to receive, at least one. See
                :meth:`list_webhook_event_types`.
            description: Free text, at most 255 characters.
            collection_keys: Collections to receive events from, at most 50. Empty
                or omitted for every collection.
            payload_mode: ``references`` (the default) or ``content``.
            version: Payload version; ``1`` is the only one.
        """
        body = _webhook_endpoint_body(
            url=url,
            event_types=event_types,
            description=description,
            collection_keys=collection_keys,
            payload_mode=payload_mode,
            version=version,
        )
        data = self._transport.request(
            "POST",
            f"{self._webhooks_root()}/endpoints/",
            json_body=body,
            allow_retries=False,
        )
        return WebhookEndpointCreated.model_validate(data)

    def get_webhook_endpoint(self, endpoint_id: str) -> WebhookEndpoint:
        """Read one webhook endpoint. It carries neither the secret nor ``stats_24h``.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        data = self.request("GET", f"{self._webhook_endpoint_root(endpoint_id)}/")
        return WebhookEndpoint.model_validate(data)

    def update_webhook_endpoint(
        self,
        endpoint_id: str,
        *,
        url: str | None = None,
        event_types: Sequence[str] | None = None,
        description: str | None = None,
        collection_keys: Sequence[CollectionRef] | None = None,
        payload_mode: str | None = None,
        version: int | None = None,
        status: str | None = None,
    ) -> WebhookEndpoint:
        """Change the given fields of an endpoint and leave the rest alone.

        ``status`` accepts ``active`` or ``paused``. Setting ``active`` on a paused
        or disabled endpoint resumes it and clears its failure streak; events that
        happened meanwhile are not sent, but failed deliveries can be sent again
        with :meth:`recover_webhook_deliveries`.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        body = _webhook_endpoint_body(
            url=url,
            event_types=event_types,
            description=description,
            collection_keys=collection_keys,
            payload_mode=payload_mode,
            version=version,
            status=status,
        )
        data = self.request(
            "PATCH", f"{self._webhook_endpoint_root(endpoint_id)}/", json_body=body
        )
        return WebhookEndpoint.model_validate(data)

    def delete_webhook_endpoint(self, endpoint_id: str) -> None:
        """Delete an endpoint and its pending deliveries.

        Its finished deliveries and attempts stay in the event log for 30 days,
        with ``endpoint.deleted`` true.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        self.request(
            "DELETE", f"{self._webhook_endpoint_root(endpoint_id)}/", parse_json=False
        )

    def list_webhook_endpoint_deliveries(
        self, endpoint_id: str, *, params: Mapping[str, Any] | None = None
    ) -> WebhookEndpointDeliveryList:
        """List an endpoint's deliveries, newest first, each with the event it carries.

        Args:
            endpoint_id: The endpoint's ``id``.
            params: Optional ``limit`` (at most 200) and ``offset``.
        """
        data = self.request(
            "GET",
            f"{self._webhook_endpoint_root(endpoint_id)}/deliveries/",
            params=params,
        )
        return WebhookEndpointDeliveryList.model_validate(data)

    def get_webhook_endpoint_secret(self, endpoint_id: str) -> WebhookSecret:
        """Read the endpoint's current signing secret: the newest, during a rotation.

        Needs ``webhooks:update``. The secret is left out of ``repr()``.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        data = self.request(
            "GET", f"{self._webhook_endpoint_root(endpoint_id)}/secret/"
        )
        return WebhookSecret.model_validate(data)

    def rotate_webhook_endpoint_secret(
        self, endpoint_id: str, *, expire_previous_now: bool = False
    ) -> WebhookSecretRotation:
        """Create a new signing secret and return it.

        The previous secret stays valid for 24 hours, and deliveries carry a
        signature for each valid secret; with ``expire_previous_now`` it stops at
        once. Needs ``webhooks:update``. The secret is left out of ``repr()``.

        Args:
            endpoint_id: The endpoint's ``id``.
            expire_previous_now: Stop signing with the previous secret immediately.
        """
        data = self._transport.request(
            "POST",
            f"{self._webhook_endpoint_root(endpoint_id)}/secret/rotate/",
            json_body={"expire_previous_now": expire_previous_now},
            allow_retries=False,
        )
        return WebhookSecretRotation.model_validate(data)

    def send_webhook_test_event(
        self, endpoint_id: str, event_type: str
    ) -> WebhookTestEvent:
        """Send a sample event to this endpoint only, with ``test`` true in the envelope.

        It is sent whatever the endpoint's event types and collection filter, but
        the endpoint must be active (``WebhookEndpointNotActive``).

        Args:
            endpoint_id: The endpoint's ``id``.
            event_type: Any type of the catalogue.
        """
        data = self._transport.request(
            "POST",
            f"{self._webhook_endpoint_root(endpoint_id)}/test/",
            json_body={"event_type": event_type},
            allow_retries=False,
        )
        return WebhookTestEvent.model_validate(data)

    def recover_webhook_deliveries(
        self, endpoint_id: str, *, since: datetime | str
    ) -> WebhookRecovery:
        """Send again the endpoint's failed deliveries created at or after ``since``.

        Each becomes a new pending delivery of the same event. One call queues at
        most 10,000 deliveries; when ``more`` is true, call again with the same
        ``since``.

        Args:
            endpoint_id: The endpoint's ``id``.
            since: ISO 8601 time within the last 30 days; a time without a zone is
                read as UTC.
        """
        data = self._transport.request(
            "POST",
            f"{self._webhook_endpoint_root(endpoint_id)}/recover/",
            json_body={"since": _iso_datetime(since)},
            allow_retries=False,
        )
        return WebhookRecovery.model_validate(data)

    def list_webhook_events(
        self, *, params: Mapping[str, Any] | None = None
    ) -> WebhookEventList:
        """List the events of the last 30 days, newest first, with ``delivery_counts``.

        Args:
            params: Optional ``type``, ``endpoint`` (an endpoint ``id``), ``status``
                (``pending``, ``succeeded`` or ``dead``), ``test`` (``true`` or
                ``false``), ``after``, ``before`` (ISO 8601), ``limit`` (at most
                200) and ``offset``.
        """
        data = self.request("GET", f"{self._webhooks_root()}/events/", params=params)
        return WebhookEventList.model_validate(data)

    def get_webhook_event(self, event_id: str) -> WebhookEventDetail:
        """Read one event with its envelope and all its deliveries, oldest first.

        Args:
            event_id: The event's ``id``, for example ``evt_01JCX3Q9W2B5V7RZ0D4K6M8P1T``.
        """
        data = self.request("GET", f"{self._webhook_event_root(event_id)}/")
        return WebhookEventDetail.model_validate(data)

    def list_webhook_event_attempts(
        self, event_id: str, *, params: Mapping[str, Any] | None = None
    ) -> WebhookAttemptList:
        """List every attempt to deliver the event, across endpoints, oldest first.

        Args:
            event_id: The event's ``id``.
            params: Optional ``limit`` (at most 200) and ``offset``.
        """
        data = self.request(
            "GET", f"{self._webhook_event_root(event_id)}/attempts/", params=params
        )
        return WebhookAttemptList.model_validate(data)

    def redeliver_webhook_event(
        self, event_id: str, *, endpoint_id: str | None = None
    ) -> WebhookRedeliveryResult:
        """Send the event again as a new delivery, with the same event ``id``.

        With ``endpoint_id`` the event goes to that endpoint. Without it, the event
        goes to every endpoint that had a delivery of it and is active and
        subscribed to it now; the others are listed in ``skipped``.

        Args:
            event_id: The event's ``id``.
            endpoint_id: Redeliver to this endpoint only.
        """
        body = {"endpoint_id": endpoint_id} if endpoint_id is not None else {}
        data = self._transport.request(
            "POST",
            f"{self._webhook_event_root(event_id)}/redeliver/",
            json_body=body,
            allow_retries=False,
        )
        return WebhookRedeliveryResult.model_validate(data)

    def list_webhook_event_types(self) -> WebhookEventTypeList:
        """List the event-type catalogue with the JSON Schema of each payload mode."""
        data = self.request("GET", f"{self._webhooks_root()}/event-types/")
        return WebhookEventTypeList.model_validate(data)

    # ------------------------------------------------------------------ #
    # Tenant signing keys and tenant limits
    # ------------------------------------------------------------------ #

    def list_tenant_signing_keys(
        self,
        *,
        parent_key: FluxAPIKeyRef | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> TenantSigningKeyList:
        """List the environment's tenant signing keys, revoked ones included, oldest first.

        Keys the caller cannot read are left out.

        Args:
            parent_key: Only keys with this parent Flux API key.
            params: Optional ``limit`` and ``offset``.
        """
        query = dict(params or {})
        if parent_key is not None:
            query["parent_key"] = _resolve_key(parent_key)
        data = self.request(
            "GET", f"{self._tenant_signing_keys_root()}/", params=query or None
        )
        return TenantSigningKeyList.model_validate(data)

    def create_tenant_signing_key(
        self,
        *,
        parent_key: FluxAPIKeyRef,
        anchor_collections: Sequence[CollectionRef],
        apis: Mapping[str, Sequence[str]],
        public_key: str | None = None,
        generate: bool = False,
        collections: Sequence[CollectionRef] | None = None,
        shared_read: Sequence[CollectionRef] | None = None,
        max_ttl_seconds: int | None = None,
        max_anchors: int | None = None,
        limits: Mapping[str, Any] | None = None,
        description: str | None = None,
    ) -> TenantSigningKeyCreated:
        """Register a tenant signing key, or have FoxNose generate the key pair.

        Pass exactly one of ``public_key`` and ``generate=True``. With ``generate`` the
        answer carries ``private_key`` once; it is not stored. To keep the private key
        on your side only, make the pair with
        :func:`~foxnose_sdk.tenant_tokens.generate_tenant_signing_key` and pass its
        ``public_key``.

        Args:
            parent_key: The parent Flux API key. A token never has more access than
                this key's role.
            anchor_collections: Owner collections (keys, not aliases), 1 to 100.
            apis: Actions per Flux API prefix, such as ``{"support": ["read"]}``.
            public_key: A P-256 public key, base64 SPKI DER or a base64 compressed point.
            generate: Generate the key pair.
            collections: Collections a token can reach under its anchors. Default: the
                anchor collections and every strict-reference collection below them.
            shared_read: Collections without an owner that tokens read whole.
            max_ttl_seconds: Longest token lifetime, 60 to 86400 (900 by default).
            max_anchors: Most anchors per token, 1 to 10 (1 by default).
            limits: ``{"rpm_per_subject": n, "uploads_per_subject_per_hour": n}``.
            description: A label, at most 255 characters.

        Raises:
            ValueError: Neither or both of ``public_key`` and ``generate``.
        """
        body = _signing_key_body(
            parent_key=parent_key,
            anchor_collections=anchor_collections,
            apis=apis,
            public_key=public_key,
            generate=generate,
            collections=collections,
            shared_read=shared_read,
            max_ttl_seconds=max_ttl_seconds,
            max_anchors=max_anchors,
            limits=limits,
            description=description,
        )
        data = self._transport.request(
            "POST",
            f"{self._tenant_signing_keys_root()}/",
            json_body=body,
            allow_retries=False,
        )
        return TenantSigningKeyCreated.model_validate(data)

    def get_tenant_signing_key(self, kid: str) -> TenantSigningKey:
        """Read one tenant signing key.

        Args:
            kid: The signing key id, ``tsk_…``.
        """
        data = self.request("GET", f"{self._tenant_signing_key_root(kid)}/")
        return TenantSigningKey.model_validate(data)

    def update_tenant_signing_key(
        self,
        kid: str,
        *,
        description: str = _UNSET,
        limits: Mapping[str, Any] | None = _UNSET,
        not_before: datetime | str = _UNSET,
    ) -> TenantSigningKey:
        """Change a signing key's label, per-key limits or cutoff for older tokens.

        Pass at least one argument.

        Args:
            description: A label, at most 255 characters.
            limits: Per-key limits, or ``None`` to clear them.
            not_before: ``"now"`` (60 seconds from now), or a time at least 60 seconds
                ahead as a timezone-aware ``datetime`` or an ISO 8601 string with an
                offset. Tokens with ``iat`` before it are refused. It only moves forward.
        """
        body = _signing_key_patch_body(
            description=description, limits=limits, not_before=not_before
        )
        data = self.request(
            "PATCH", f"{self._tenant_signing_key_root(kid)}/", json_body=body
        )
        return TenantSigningKey.model_validate(data)

    def delete_tenant_signing_key(self, kid: str) -> None:
        """Revoke a signing key. Repeating the call also succeeds.

        Flux may accept the key's tokens for up to about 60 seconds more.

        Args:
            kid: The signing key id.
        """
        self.request(
            "DELETE", f"{self._tenant_signing_key_root(kid)}/", parse_json=False
        )

    def add_tenant_token_revocation(
        self,
        kid: str,
        *,
        jti: str | None = None,
        sub: str | None = None,
        before: datetime | str | None = None,
    ) -> TenantTokenRevocation:
        """Refuse one token (``jti``) or one end user's tokens (``sub``).

        Pass exactly one of ``jti`` and ``sub``. Neither value is stored, only its hash.

        Args:
            kid: The signing key id.
            jti: The token's ``jti``.
            sub: The end user's ``sub``. Their tokens with ``iat`` at or before
                ``before`` are refused.
            before: With ``sub`` only: a time at least 60 seconds ahead, as a
                timezone-aware ``datetime`` or an ISO 8601 string with an offset
                (60 seconds from now by default).
        """
        body = _revocation_body(jti=jti, sub=sub, before=before)
        data = self._transport.request(
            "POST",
            f"{self._tenant_signing_key_root(kid)}/revocations/",
            json_body=body,
            allow_retries=False,
        )
        return TenantTokenRevocation.model_validate(data)

    def get_tenant_limits(self) -> TenantLimits:
        """Read the environment's tenant-token rate limits."""
        data = self.request("GET", f"{self._tenant_limits_root()}/")
        return TenantLimits.model_validate(data)

    def update_tenant_limits(
        self,
        *,
        rpm_per_subject: int | None = None,
        rpm_per_anchor: int | None = None,
        uploads_per_subject_per_hour: int | None = None,
    ) -> TenantLimits:
        """Replace the environment's tenant-token rate limits.

        All three are sent: one left as ``None`` returns to its default.

        Args:
            rpm_per_subject: Requests per minute for one end user.
            rpm_per_anchor: Requests per minute for one owner record.
            uploads_per_subject_per_hour: Upload starts per hour for one end user.
        """
        body = _limit_values(
            {
                "rpm_per_subject": rpm_per_subject,
                "rpm_per_anchor": rpm_per_anchor,
                "uploads_per_subject_per_hour": uploads_per_subject_per_hour,
            },
            "limits",
        )
        data = self.request("PUT", f"{self._tenant_limits_root()}/", json_body=body)
        return TenantLimits.model_validate(data)

    # ------------------------------------------------------------------ #
    # Guardrails
    # ------------------------------------------------------------------ #

    def get_guardrails_policy(self, collection_key: CollectionRef) -> GuardrailsPolicy:
        """Read a collection's guardrails policy.

        A collection without a policy answers mode ``off`` with ``version`` ``None``.

        Args:
            collection_key: Key of the collection.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request("GET", f"{self._guardrails_policy_root(collection_key)}/")
        return GuardrailsPolicy.model_validate(data)

    def update_guardrails_policy(
        self,
        collection_key: CollectionRef,
        payload: GuardrailsPolicyBody | Mapping[str, Any],
    ) -> GuardrailsPolicy:
        """Replace a collection's guardrails policy with a new version.

        Only the fields that are set are sent; a ``mode`` left out keeps the
        collection's mode. Sending the live body again creates no version.

        Args:
            collection_key: Key of the collection.
            payload: The policy body.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request(
            "PUT",
            f"{self._guardrails_policy_root(collection_key)}/",
            json_body=_guardrails_policy_body(payload),
        )
        return GuardrailsPolicy.model_validate(data)

    def list_held_revisions(
        self,
        collection_key: CollectionRef,
        *,
        status: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> HeldRevisionList:
        """List a collection's retained held revisions, newest first.

        Args:
            collection_key: Key of the collection.
            status: ``needs_review``, ``screening``, ``blocked``, ``rejected`` or
                ``superseded``.
            params: Optional ``limit`` (at most 200) and ``offset``.
        """
        collection_key = _resolve_key(collection_key)
        query = dict(params or {})
        if status is not None:
            query["status"] = status
        data = self.request(
            "GET",
            f"{self._guardrails_held_root(collection_key)}/",
            params=query or None,
        )
        return HeldRevisionList.model_validate(data)

    def release_held_revision(
        self,
        collection_key: CollectionRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> HeldRevisionDecision:
        """Publish a held revision. It is re-evaluated under the live policy first.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
            revision_key: Key of the held revision.
        """
        root = self._revision_guardrails_root(
            _resolve_key(collection_key),
            _resolve_key(resource_key),
            _resolve_key(revision_key),
        )
        data = self._transport.request("POST", f"{root}/release/", allow_retries=False)
        return HeldRevisionDecision.model_validate(data)

    def reject_held_revision(
        self,
        collection_key: CollectionRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
        *,
        reason: str | None = None,
    ) -> HeldRevisionDecision:
        """Reject a held revision; it is never published.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
            revision_key: Key of the held revision.
            reason: Why, at most 500 characters.
        """
        root = self._revision_guardrails_root(
            _resolve_key(collection_key),
            _resolve_key(resource_key),
            _resolve_key(revision_key),
        )
        data = self._transport.request(
            "POST",
            f"{root}/reject/",
            json_body=_reject_body(reason),
            allow_retries=False,
        )
        return HeldRevisionDecision.model_validate(data)

    def reject_held_revisions(
        self,
        collection_key: CollectionRef,
        items: Sequence[HeldRevisionRef],
        *,
        reason: str | None = None,
    ) -> GuardrailsBatchResult:
        """Reject up to 50 held revisions. Each item succeeds or fails on its own.

        Args:
            collection_key: Key of the collection.
            items: ``(resource_key, revision_key)`` pairs, or mappings with those keys.
            reason: Why, at most 500 characters.
        """
        collection_key = _resolve_key(collection_key)
        body: dict[str, Any] = {"items": _held_items(items)}
        if reason is not None:
            body["reason"] = reason
        data = self._transport.request(
            "POST",
            f"{self._guardrails_held_root(collection_key)}/reject/",
            json_body=body,
            allow_retries=False,
        )
        return GuardrailsBatchResult.model_validate(data)

    def rescreen_held_revisions(
        self,
        collection_key: CollectionRef,
        items: Sequence[HeldRevisionRef],
    ) -> GuardrailsBatchResult:
        """Screen up to 50 held revisions again; each is published only if ``clean``.

        Args:
            collection_key: Key of the collection.
            items: ``(resource_key, revision_key)`` pairs, or mappings with those keys.
        """
        collection_key = _resolve_key(collection_key)
        data = self._transport.request(
            "POST",
            f"{self._guardrails_held_root(collection_key)}/rescreen/",
            json_body={"items": _held_items(items)},
            allow_retries=False,
        )
        return GuardrailsBatchResult.model_validate(data)

    def get_guardrails_usage(self, collection_key: CollectionRef) -> GuardrailsUsage:
        """Read a collection's review backlog and this hour's screening budget.

        Args:
            collection_key: Key of the collection.
        """
        collection_key = _resolve_key(collection_key)
        data = self.request("GET", f"{self._guardrails_usage_root(collection_key)}/")
        return GuardrailsUsage.model_validate(data)

    def list_guardrails_review_queue(
        self,
        *,
        kind: str | None = None,
        collection: CollectionRef | None = None,
        status: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> GuardrailsReviewQueue:
        """List what the environment holds for a person to review, newest first.

        Args:
            kind: ``held`` (the default) or ``needs_review``.
            collection: Narrows the list to one collection.
            status: With ``kind="held"`` only: a status of :meth:`list_held_revisions`.
            params: Optional ``limit`` (at most 100) and ``offset``.
        """
        query = dict(params or {})
        if kind is not None:
            query["kind"] = kind
        if collection is not None:
            query["collection"] = _resolve_key(collection)
        if status is not None:
            query["status"] = status
        data = self.request(
            "GET",
            f"/v1/{self.environment_key}/guardrails/review/",
            params=query or None,
        )
        return GuardrailsReviewQueue.model_validate(data)

    def get_revision_guardrails(
        self,
        collection_key: CollectionRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> RevisionGuardrails:
        """Read the team view of a revision: provenance, findings and review state.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
            revision_key: Key of the revision.
        """
        root = self._revision_guardrails_root(
            _resolve_key(collection_key),
            _resolve_key(resource_key),
            _resolve_key(revision_key),
        )
        data = self.request("GET", f"{root}/")
        return RevisionGuardrails.model_validate(data)

    def mark_resource_reviewed(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> MarkReviewedResult:
        """Vouch for a record's published content.

        Creates and publishes a revision with the same data, whose origin is the
        caller, so fields written by untrusted writers are not tainted in it.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
        """
        root = self._resource_guardrails_root(
            _resolve_key(collection_key), _resolve_key(resource_key)
        )
        data = self._transport.request(
            "POST", f"{root}/mark-reviewed/", allow_retries=False
        )
        return MarkReviewedResult.model_validate(data)

    def get_guardrails_catalog(self) -> GuardrailsCatalog:
        """Read the wording the API uses for findings, states and writers."""
        data = self.request("GET", f"/v1/{self.environment_key}/guardrails/catalog/")
        return GuardrailsCatalog.model_validate(data)

    def close(self) -> None:
        """Close the HTTP transport and release resources."""
        self._transport.close()


class AsyncManagementClient(_ManagementPathsMixin):
    """Async variant of :class:`ManagementClient`."""

    def __init__(
        self,
        *,
        base_url: str = "https://api.foxnose.net",
        environment_key: str,
        auth: AuthStrategy,
        timeout: float = 30.0,
        retry_config: RetryConfig | None = None,
        default_headers: Mapping[str, str] | None = None,
    ) -> None:
        if not environment_key:
            raise ValueError("environment_key must be provided")
        self.environment_key = environment_key
        config = FoxnoseConfig(
            base_url=base_url,
            timeout=timeout,
            default_headers=default_headers,
        )
        self._transport = HttpTransport(
            config=config, auth=_management_auth(auth), retry_config=retry_config
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any | None = None,
        headers: Mapping[str, str] | None = None,
        parse_json: bool = True,
    ) -> Any:
        return await self._transport.arequest(
            method,
            path,
            params=params,
            json_body=json_body,
            headers=headers,
            parse_json=parse_json,
        )

    # ------------------------------------------------------------------ #
    # Organization operations
    # ------------------------------------------------------------------ #

    async def list_organizations(self) -> OrganizationList:
        payload = await self.request("GET", "/organizations/") or []
        if not isinstance(payload, list):
            payload = [payload]
        return [OrganizationSummary.model_validate(item) for item in payload]

    async def get_organization(self, org_key: OrgRef) -> OrganizationSummary:
        org_key = _resolve_key(org_key)
        data = await self.request("GET", f"{self._org_root(org_key)}/")
        return OrganizationSummary.model_validate(data)

    async def update_organization(
        self, org_key: OrgRef, payload: Mapping[str, Any]
    ) -> OrganizationSummary:
        org_key = _resolve_key(org_key)
        data = await self.request(
            "PUT", f"{self._org_root(org_key)}/", json_body=payload
        )
        return OrganizationSummary.model_validate(data)

    async def patch_organization(
        self, org_key: OrgRef, payload: Mapping[str, Any]
    ) -> OrganizationSummary:
        """Write the given fields of an organization and leave the rest alone.

        Args:
            org_key: Unique identifier of the organization.
            payload: Only the fields to change.

        Returns:
            The whole organization as stored.
        """
        org_key = _resolve_key(org_key)
        data = await self.request(
            "PATCH", f"{self._org_root(org_key)}/", json_body=payload
        )
        return OrganizationSummary.model_validate(data)

    async def list_regions(self) -> list[RegionInfo]:
        payload = await self.request("GET", "/regions/") or []
        if not isinstance(payload, list):
            payload = [payload]
        return [RegionInfo.model_validate(item) for item in payload]

    async def get_available_plans(self) -> OrganizationPlanStatus:
        data = await self.request("GET", "/plans/")
        return OrganizationPlanStatus.model_validate(data)

    async def get_organization_plan(self, org_key: OrgRef) -> OrganizationPlanStatus:
        org_key = _resolve_key(org_key)
        data = await self.request("GET", f"{self._org_root(org_key)}/plan/")
        return OrganizationPlanStatus.model_validate(data)

    async def set_organization_plan(
        self, org_key: OrgRef, plan_code: str
    ) -> OrganizationPlanStatus:
        org_key = _resolve_key(org_key)
        data = await self.request(
            "POST", f"{self._org_root(org_key)}/plan/{plan_code}/"
        )
        return OrganizationPlanStatus.model_validate(data)

    async def get_organization_usage(self, org_key: OrgRef) -> OrganizationUsage:
        org_key = _resolve_key(org_key)
        data = await self.request("GET", f"{self._org_root(org_key)}/usage/")
        return OrganizationUsage.model_validate(data)

    # ------------------------------------------------------------------ #
    # Management API key operations
    # ------------------------------------------------------------------ #

    async def list_management_api_keys(
        self, *, params: Mapping[str, Any] | None = None
    ) -> ManagementAPIKeyList:
        data = await self.request(
            "GET", f"{self._management_api_keys_root()}/", params=params
        )
        return ManagementAPIKeyList.model_validate(data)

    async def create_management_api_key(
        self, payload: Mapping[str, Any]
    ) -> ManagementAPIKeySummary:
        data = await self.request(
            "POST", f"{self._management_api_keys_root()}/", json_body=payload
        )
        return ManagementAPIKeySummary.model_validate(data)

    async def get_management_api_key(
        self, key: ManagementAPIKeyRef
    ) -> ManagementAPIKeySummary:
        key = _resolve_key(key)
        data = await self.request("GET", f"{self._management_api_key_root(key)}/")
        return ManagementAPIKeySummary.model_validate(data)

    async def update_management_api_key(
        self, key: ManagementAPIKeyRef, payload: Mapping[str, Any]
    ) -> ManagementAPIKeySummary:
        key = _resolve_key(key)
        data = await self.request(
            "PUT", f"{self._management_api_key_root(key)}/", json_body=payload
        )
        return ManagementAPIKeySummary.model_validate(data)

    async def delete_management_api_key(self, key: ManagementAPIKeyRef) -> None:
        key = _resolve_key(key)
        await self.request(
            "DELETE", f"{self._management_api_key_root(key)}/", parse_json=False
        )

    async def list_flux_api_keys(
        self, *, params: Mapping[str, Any] | None = None
    ) -> FluxAPIKeyList:
        data = await self.request(
            "GET", f"{self._flux_api_keys_root()}/", params=params
        )
        return FluxAPIKeyList.model_validate(data)

    async def create_flux_api_key(
        self, payload: Mapping[str, Any]
    ) -> FluxAPIKeySummary:
        data = await self.request(
            "POST", f"{self._flux_api_keys_root()}/", json_body=payload
        )
        return FluxAPIKeySummary.model_validate(data)

    async def get_flux_api_key(self, key: FluxAPIKeyRef) -> FluxAPIKeySummary:
        key = _resolve_key(key)
        data = await self.request("GET", f"{self._flux_api_key_root(key)}/")
        return FluxAPIKeySummary.model_validate(data)

    async def update_flux_api_key(
        self, key: FluxAPIKeyRef, payload: Mapping[str, Any]
    ) -> FluxAPIKeySummary:
        key = _resolve_key(key)
        data = await self.request(
            "PUT", f"{self._flux_api_key_root(key)}/", json_body=payload
        )
        return FluxAPIKeySummary.model_validate(data)

    async def delete_flux_api_key(self, key: FluxAPIKeyRef) -> None:
        key = _resolve_key(key)
        await self.request(
            "DELETE", f"{self._flux_api_key_root(key)}/", parse_json=False
        )

    async def issue_flux_api_key_bearer_token(
        self, key: FluxAPIKeyRef
    ) -> FluxAPIKeyBearerToken:
        key = _resolve_key(key)
        data = await self.request(
            "POST", f"{self._flux_api_key_bearer_token_root(key)}/"
        )
        return FluxAPIKeyBearerToken.model_validate(data)

    async def revoke_flux_api_key_bearer_token(self, key: FluxAPIKeyRef) -> None:
        key = _resolve_key(key)
        await self.request(
            "DELETE",
            f"{self._flux_api_key_bearer_token_root(key)}/",
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # API management operations (async)
    # ------------------------------------------------------------------ #

    async def list_apis(self, *, params: Mapping[str, Any] | None = None) -> APIList:
        data = await self.request("GET", f"{self._apis_root()}/", params=params)
        return APIList.model_validate(data)

    async def create_api(self, payload: Mapping[str, Any]) -> APIInfo:
        data = await self.request("POST", f"{self._apis_root()}/", json_body=payload)
        return APIInfo.model_validate(data)

    async def get_api(self, api_key: APIRef) -> APIInfo:
        api_key = _resolve_key(api_key)
        data = await self.request("GET", f"{self._api_root(api_key)}/")
        return APIInfo.model_validate(data)

    async def update_api(self, api_key: APIRef, payload: Mapping[str, Any]) -> APIInfo:
        api_key = _resolve_key(api_key)
        data = await self.request(
            "PUT", f"{self._api_root(api_key)}/", json_body=payload
        )
        return APIInfo.model_validate(data)

    async def delete_api(self, api_key: APIRef) -> None:
        api_key = _resolve_key(api_key)
        await self.request("DELETE", f"{self._api_root(api_key)}/", parse_json=False)

    # ------------------------------------------------------------------ #
    # API ↔ Collection association (canonical)
    # ------------------------------------------------------------------ #

    async def list_api_collections(
        self, api_key: APIRef, *, params: Mapping[str, Any] | None = None
    ) -> APICollectionList:
        api_key = _resolve_key(api_key)
        data = await self.request(
            "GET", f"{self._api_collections_root(api_key)}/", params=params
        )
        return APICollectionList.model_validate(data)

    async def add_api_collection(
        self,
        api_key: APIRef,
        collection_key: CollectionRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APICollectionSummary:
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        payload: dict[str, Any] = {"folder": collection_key}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = await self.request(
            "POST", f"{self._api_collections_root(api_key)}/", json_body=payload
        )
        return APICollectionSummary.model_validate(data)

    async def get_api_collection(
        self, api_key: APIRef, collection_key: CollectionRef
    ) -> APICollectionSummary:
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET", f"{self._api_collections_root(api_key)}/{collection_key}/"
        )
        return APICollectionSummary.model_validate(data)

    async def update_api_collection(
        self,
        api_key: APIRef,
        collection_key: CollectionRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APICollectionSummary:
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        payload: dict[str, Any] = {}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = await self.request(
            "PUT",
            f"{self._api_collections_root(api_key)}/{collection_key}/",
            json_body=payload,
        )
        return APICollectionSummary.model_validate(data)

    async def remove_api_collection(
        self, api_key: APIRef, collection_key: CollectionRef
    ) -> None:
        api_key = _resolve_key(api_key)
        collection_key = _resolve_key(collection_key)
        await self.request(
            "DELETE",
            f"{self._api_collections_root(api_key)}/{collection_key}/",
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # API ↔ Folder association (deprecated)
    # ------------------------------------------------------------------ #

    async def list_api_folders(
        self, api_key: APIRef, *, params: Mapping[str, Any] | None = None
    ) -> APIFolderList:
        warn_deprecated_method("list_api_folders", "list_api_collections")
        api_key = _resolve_key(api_key)
        data = await self.request(
            "GET", f"{self._api_folders_root(api_key)}/", params=params
        )
        return APIFolderList.model_validate(data)

    async def add_api_folder(
        self,
        api_key: APIRef,
        folder_key: FolderRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APIFolderSummary:
        warn_deprecated_method("add_api_folder", "add_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        payload: dict[str, Any] = {"folder": folder_key}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = await self.request(
            "POST", f"{self._api_folders_root(api_key)}/", json_body=payload
        )
        return APIFolderSummary.model_validate(data)

    async def get_api_folder(
        self, api_key: APIRef, folder_key: FolderRef
    ) -> APIFolderSummary:
        warn_deprecated_method("get_api_folder", "get_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        data = await self.request(
            "GET", f"{self._api_folders_root(api_key)}/{folder_key}/"
        )
        return APIFolderSummary.model_validate(data)

    async def update_api_folder(
        self,
        api_key: APIRef,
        folder_key: FolderRef,
        *,
        allowed_methods: list[str] | None = None,
        description_get_one: str | None = None,
        description_get_many: str | None = None,
        description_search: str | None = None,
        description_schema: str | None = None,
        unscoped_levels: list[int] | None = None,
        unscoped_ancestors: list[str] | None = None,
    ) -> APIFolderSummary:
        warn_deprecated_method("update_api_folder", "update_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        payload: dict[str, Any] = {}
        if allowed_methods is not None:
            payload["allowed_methods"] = allowed_methods
        if description_get_one is not None:
            payload["description_get_one"] = description_get_one
        if description_get_many is not None:
            payload["description_get_many"] = description_get_many
        if description_search is not None:
            payload["description_search"] = description_search
        if description_schema is not None:
            payload["description_schema"] = description_schema
        if unscoped_levels is not None:
            payload["unscoped_levels"] = unscoped_levels
        if unscoped_ancestors is not None:
            payload["unscoped_ancestors"] = unscoped_ancestors
        data = await self.request(
            "PUT", f"{self._api_folders_root(api_key)}/{folder_key}/", json_body=payload
        )
        return APIFolderSummary.model_validate(data)

    async def remove_api_folder(self, api_key: APIRef, folder_key: FolderRef) -> None:
        warn_deprecated_method("remove_api_folder", "remove_api_collection")
        api_key = _resolve_key(api_key)
        folder_key = _resolve_key(folder_key)
        await self.request(
            "DELETE",
            f"{self._api_folders_root(api_key)}/{folder_key}/",
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Management role operations
    # ------------------------------------------------------------------ #

    async def get_my_permissions(self) -> MyPermissions:
        """Read what the authenticated caller may do in this environment.

        Works for a user token and for a Management API key of this environment. A
        caller with no grants at all is a ``403``; a key of another environment is a
        ``404 environment_not_found``.
        """
        data = await self.request("GET", f"{self._my_permissions_root()}/")
        return MyPermissions.model_validate(data)

    async def list_management_roles(
        self, *, params: Mapping[str, Any] | None = None
    ) -> ManagementRoleList:
        data = await self.request(
            "GET", f"{self._management_roles_root()}/", params=params
        )
        return ManagementRoleList.model_validate(data)

    async def create_management_role(
        self, payload: Mapping[str, Any]
    ) -> ManagementRoleSummary:
        data = await self.request(
            "POST", f"{self._management_roles_root()}/", json_body=payload
        )
        return ManagementRoleSummary.model_validate(data)

    async def get_management_role(
        self, role_key: ManagementRoleRef
    ) -> ManagementRoleSummary:
        role_key = _resolve_key(role_key)
        data = await self.request("GET", f"{self._management_role_root(role_key)}/")
        return ManagementRoleSummary.model_validate(data)

    async def update_management_role(
        self, role_key: ManagementRoleRef, payload: Mapping[str, Any]
    ) -> ManagementRoleSummary:
        role_key = _resolve_key(role_key)
        data = await self.request(
            "PUT", f"{self._management_role_root(role_key)}/", json_body=payload
        )
        return ManagementRoleSummary.model_validate(data)

    async def delete_management_role(self, role_key: ManagementRoleRef) -> None:
        role_key = _resolve_key(role_key)
        await self.request(
            "DELETE", f"{self._management_role_root(role_key)}/", parse_json=False
        )

    async def list_management_role_permissions(
        self, role_key: ManagementRoleRef
    ) -> list[RolePermission]:
        role_key = _resolve_key(role_key)
        payload = await self.request("GET", f"{self._role_permissions_root(role_key)}/")
        return [
            RolePermission.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    async def upsert_management_role_permission(
        self,
        role_key: ManagementRoleRef,
        payload: Mapping[str, Any],
    ) -> RolePermission:
        role_key = _resolve_key(role_key)
        data = await self.request(
            "POST", f"{self._role_permissions_root(role_key)}/", json_body=payload
        )
        return RolePermission.model_validate(data)

    async def delete_management_role_permission(
        self, role_key: ManagementRoleRef, content_type: str
    ) -> None:
        role_key = _resolve_key(role_key)
        await self.request(
            "DELETE",
            f"{self._role_permissions_root(role_key)}/",
            params={"content_type": content_type},
            parse_json=False,
        )

    async def replace_management_role_permissions(
        self,
        role_key: ManagementRoleRef,
        permissions: list[Mapping[str, Any]],
    ) -> list[RolePermission]:
        role_key = _resolve_key(role_key)
        data = (
            await self.request(
                "POST",
                f"{self._role_permissions_batch(role_key)}/",
                json_body=permissions,
            )
            or []
        )
        return [RolePermission.model_validate(item) for item in data]

    async def list_management_permission_objects(
        self, role_key: ManagementRoleRef, *, content_type: str
    ) -> list[RolePermissionObject]:
        role_key = _resolve_key(role_key)
        payload = await self.request(
            "GET",
            f"{self._role_permission_objects_root(role_key)}/",
            params={"content_type": content_type},
        )
        return [
            RolePermissionObject.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    async def add_management_permission_object(
        self,
        role_key: ManagementRoleRef,
        payload: Mapping[str, Any],
    ) -> RolePermissionObject:
        role_key = _resolve_key(role_key)
        data = await self.request(
            "POST",
            f"{self._role_permission_objects_root(role_key)}/",
            json_body=payload,
        )
        return RolePermissionObject.model_validate(
            _coerce_permission_object_payload(data, payload)
        )

    async def delete_management_permission_object(
        self,
        role_key: ManagementRoleRef,
        payload: Mapping[str, Any],
    ) -> None:
        role_key = _resolve_key(role_key)
        await self.request(
            "DELETE",
            f"{self._role_permission_objects_root(role_key)}/",
            json_body=payload,
            parse_json=False,
        )

    async def list_flux_roles(
        self, *, params: Mapping[str, Any] | None = None
    ) -> FluxRoleList:
        data = await self.request("GET", f"{self._flux_roles_root()}/", params=params)
        return FluxRoleList.model_validate(data)

    async def create_flux_role(self, payload: Mapping[str, Any]) -> FluxRoleSummary:
        data = await self.request(
            "POST", f"{self._flux_roles_root()}/", json_body=payload
        )
        return FluxRoleSummary.model_validate(data)

    async def get_flux_role(self, role_key: FluxRoleRef) -> FluxRoleSummary:
        role_key = _resolve_key(role_key)
        data = await self.request("GET", f"{self._flux_role_root(role_key)}/")
        return FluxRoleSummary.model_validate(data)

    async def update_flux_role(
        self, role_key: FluxRoleRef, payload: Mapping[str, Any]
    ) -> FluxRoleSummary:
        role_key = _resolve_key(role_key)
        data = await self.request(
            "PUT", f"{self._flux_role_root(role_key)}/", json_body=payload
        )
        return FluxRoleSummary.model_validate(data)

    async def delete_flux_role(self, role_key: FluxRoleRef) -> None:
        role_key = _resolve_key(role_key)
        await self.request(
            "DELETE", f"{self._flux_role_root(role_key)}/", parse_json=False
        )

    async def list_flux_role_permissions(
        self, role_key: FluxRoleRef
    ) -> list[RolePermission]:
        role_key = _resolve_key(role_key)
        payload = await self.request(
            "GET", f"{self._flux_role_permissions_root(role_key)}/"
        )
        return [
            RolePermission.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    async def upsert_flux_role_permission(
        self, role_key: FluxRoleRef, payload: Mapping[str, Any]
    ) -> RolePermission:
        role_key = _resolve_key(role_key)
        data = await self.request(
            "POST", f"{self._flux_role_permissions_root(role_key)}/", json_body=payload
        )
        return RolePermission.model_validate(data)

    async def delete_flux_role_permission(
        self, role_key: FluxRoleRef, content_type: str
    ) -> None:
        role_key = _resolve_key(role_key)
        await self.request(
            "DELETE",
            f"{self._flux_role_permissions_root(role_key)}/",
            params={"content_type": content_type},
            parse_json=False,
        )

    async def replace_flux_role_permissions(
        self,
        role_key: FluxRoleRef,
        permissions: list[Mapping[str, Any]],
    ) -> list[RolePermission]:
        role_key = _resolve_key(role_key)
        payload = (
            await self.request(
                "POST",
                f"{self._flux_role_permissions_batch(role_key)}/",
                json_body=permissions,
            )
            or []
        )
        return [RolePermission.model_validate(item) for item in payload]

    async def list_flux_permission_objects(
        self, role_key: FluxRoleRef, *, content_type: str
    ) -> list[RolePermissionObject]:
        role_key = _resolve_key(role_key)
        payload = await self.request(
            "GET",
            f"{self._flux_role_permission_objects_root(role_key)}/",
            params={"content_type": content_type},
        )
        return [
            RolePermissionObject.model_validate(item)
            for item in _coerce_list_payload(payload)
        ]

    async def add_flux_permission_object(
        self,
        role_key: FluxRoleRef,
        payload: Mapping[str, Any],
    ) -> RolePermissionObject:
        role_key = _resolve_key(role_key)
        data = await self.request(
            "POST",
            f"{self._flux_role_permission_objects_root(role_key)}/",
            json_body=payload,
        )
        return RolePermissionObject.model_validate(
            _coerce_permission_object_payload(data, payload)
        )

    async def delete_flux_permission_object(
        self,
        role_key: FluxRoleRef,
        payload: Mapping[str, Any],
    ) -> None:
        role_key = _resolve_key(role_key)
        await self.request(
            "DELETE",
            f"{self._flux_role_permission_objects_root(role_key)}/",
            json_body=payload,
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Collection operations (canonical)
    # ------------------------------------------------------------------ #

    async def list_collections(
        self, *, params: Mapping[str, Any] | None = None
    ) -> CollectionList:
        data = await self.request(
            "GET", f"{self._collections_tree_root()}/", params=params
        )
        return CollectionList.model_validate(data)

    async def get_collection(self, collection_key: CollectionRef) -> CollectionSummary:
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET", f"{self._collections_tree_item()}/", params={"key": collection_key}
        )
        return CollectionSummary.model_validate(data)

    async def get_collection_by_path(self, path: str) -> CollectionSummary:
        data = await self.request(
            "GET", f"{self._collections_tree_item()}/", params={"path": path}
        )
        return CollectionSummary.model_validate(data)

    async def list_collection_tree(
        self,
        *,
        key: str | None = None,
        mode: str | None = None,
    ) -> CollectionList:
        params: dict[str, Any] = {}
        if key:
            params["key"] = key
        if mode:
            params["mode"] = mode
        data = await self.request(
            "GET", f"{self._collections_tree_root()}/", params=params or None
        )
        return CollectionList.model_validate(data)

    async def create_collection(self, payload: Mapping[str, Any]) -> CollectionSummary:
        data = await self.request(
            "POST", f"{self._collections_tree_root()}/", json_body=payload
        )
        return CollectionSummary.model_validate(data)

    async def update_collection(
        self, collection_key: CollectionRef, payload: Mapping[str, Any]
    ) -> CollectionSummary:
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "PUT",
            f"{self._collections_tree_item()}/",
            params={"key": collection_key},
            json_body=payload,
        )
        return CollectionSummary.model_validate(data)

    async def patch_collection(
        self, collection_key: CollectionRef, payload: Mapping[str, Any]
    ) -> CollectionSummary:
        """Write the given fields of a collection and leave the rest alone.

        ``update_collection`` replaces the whole record; this does not. An omitted
        ``parent`` keeps the collection where it is, and ``{"parent": None}`` moves
        it to the root.

        Args:
            collection_key: Unique identifier of the collection.
            payload: Only the fields to change.

        Returns:
            The whole collection as stored.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "PATCH",
            f"{self._collections_tree_item()}/",
            params={"key": collection_key},
            json_body=payload,
        )
        return CollectionSummary.model_validate(data)

    async def delete_collection(self, collection_key: CollectionRef) -> None:
        collection_key = _resolve_key(collection_key)
        await self.request(
            "DELETE",
            f"{self._collections_tree_item()}/",
            params={"key": collection_key},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Folder operations (deprecated)
    # ------------------------------------------------------------------ #

    async def list_folders(
        self, *, params: Mapping[str, Any] | None = None
    ) -> FolderList:
        warn_deprecated_method("list_folders", "list_collections")
        data = await self.request("GET", f"{self._folders_tree_root()}/", params=params)
        return FolderList.model_validate(data)

    async def get_folder(self, folder_key: FolderRef) -> FolderSummary:
        warn_deprecated_method("get_folder", "get_collection")
        folder_key = _resolve_key(folder_key)
        data = await self.request(
            "GET", f"{self._folders_tree_item()}/", params={"key": folder_key}
        )
        return FolderSummary.model_validate(data)

    async def get_folder_by_path(self, path: str) -> FolderSummary:
        warn_deprecated_method("get_folder_by_path", "get_collection_by_path")
        data = await self.request(
            "GET",
            f"{self._folders_tree_item()}/",
            params={"path": path},
        )
        return FolderSummary.model_validate(data)

    async def list_folder_tree(
        self,
        *,
        key: str | None = None,
        mode: str | None = None,
    ) -> FolderList:
        warn_deprecated_method("list_folder_tree", "list_collection_tree")
        params: dict[str, Any] = {}
        if key:
            params["key"] = key
        if mode:
            params["mode"] = mode
        data = await self.request(
            "GET", f"{self._folders_tree_root()}/", params=params or None
        )
        return FolderList.model_validate(data)

    async def create_folder(self, payload: Mapping[str, Any]) -> FolderSummary:
        warn_deprecated_method("create_folder", "create_collection")
        data = await self.request(
            "POST", f"{self._folders_tree_root()}/", json_body=payload
        )
        return FolderSummary.model_validate(data)

    async def update_folder(
        self, folder_key: FolderRef, payload: Mapping[str, Any]
    ) -> FolderSummary:
        warn_deprecated_method("update_folder", "update_collection")
        folder_key = _resolve_key(folder_key)
        data = await self.request(
            "PUT",
            f"{self._folders_tree_item()}/",
            params={"key": folder_key},
            json_body=payload,
        )
        return FolderSummary.model_validate(data)

    async def delete_folder(self, folder_key: FolderRef) -> None:
        warn_deprecated_method("delete_folder", "delete_collection")
        folder_key = _resolve_key(folder_key)
        await self.request(
            "DELETE",
            f"{self._folders_tree_item()}/",
            params={"key": folder_key},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Component operations
    # ------------------------------------------------------------------ #

    async def list_components(
        self, *, params: Mapping[str, Any] | None = None
    ) -> ComponentList:
        data = await self.request("GET", f"{self._components_root()}/", params=params)
        return ComponentList.model_validate(data)

    async def get_component(self, component_key: ComponentRef) -> ComponentSummary:
        component_key = _resolve_key(component_key)
        data = await self.request("GET", f"{self._component_root(component_key)}/")
        return ComponentSummary.model_validate(data)

    async def create_component(self, payload: Mapping[str, Any]) -> ComponentSummary:
        data = await self.request(
            "POST", f"{self._components_root()}/", json_body=payload
        )
        return ComponentSummary.model_validate(data)

    async def update_component(
        self, component_key: ComponentRef, payload: Mapping[str, Any]
    ) -> ComponentSummary:
        component_key = _resolve_key(component_key)
        data = await self.request(
            "PUT",
            f"{self._component_root(component_key)}/",
            json_body=payload,
        )
        return ComponentSummary.model_validate(data)

    async def patch_component(
        self, component_key: ComponentRef, payload: Mapping[str, Any]
    ) -> ComponentSummary:
        """Write the given fields of a component and leave the rest alone.

        Args:
            component_key: Unique identifier of the component.
            payload: Only the fields to change.

        Returns:
            The whole component as stored.
        """
        component_key = _resolve_key(component_key)
        data = await self.request(
            "PATCH", f"{self._component_root(component_key)}/", json_body=payload
        )
        return ComponentSummary.model_validate(data)

    async def delete_component(self, component_key: ComponentRef) -> None:
        component_key = _resolve_key(component_key)
        await self.request(
            "DELETE", f"{self._component_root(component_key)}/", parse_json=False
        )

    async def list_component_versions(
        self,
        component_key: ComponentRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> SchemaVersionList:
        component_key = _resolve_key(component_key)
        data = await self.request(
            "GET", f"{self._component_versions_base(component_key)}/", params=params
        )
        return SchemaVersionList.model_validate(data)

    async def create_component_version(
        self,
        component_key: ComponentRef,
        payload: Mapping[str, Any],
        *,
        copy_from: SchemaVersionRef | None = None,
    ) -> SchemaVersionSummary:
        component_key = _resolve_key(component_key)
        copy_from = _resolve_key(copy_from) if copy_from is not None else None
        params = {"copy_from": copy_from} if copy_from else None
        data = await self.request(
            "POST",
            f"{self._component_versions_base(component_key)}/",
            params=params,
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    async def get_component_version(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        *,
        include_schema: bool | None = None,
    ) -> SchemaVersionSummary:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        params = (
            {"include_schema": str(include_schema).lower()}
            if include_schema is not None
            else None
        )
        data = await self.request(
            "GET",
            f"{self._component_versions_base(component_key)}/{version_key}/",
            params=params,
        )
        return SchemaVersionSummary.model_validate(data)

    async def publish_component_version(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
    ) -> SchemaVersionSummary:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "POST",
            f"{self._component_versions_base(component_key)}/{version_key}/publish/",
        )
        return SchemaVersionSummary.model_validate(data)

    async def update_component_version(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> SchemaVersionSummary:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "PUT",
            f"{self._component_versions_base(component_key)}/{version_key}/",
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    async def delete_component_version(
        self, component_key: ComponentRef, version_key: SchemaVersionRef
    ) -> None:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        await self.request(
            "DELETE",
            f"{self._component_versions_base(component_key)}/{version_key}/",
            parse_json=False,
        )

    async def list_component_fields(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FieldList:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "GET",
            f"{self._component_schema_tree(component_key, version_key)}/",
            params=params,
        )
        return FieldList.model_validate(data)

    async def create_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "POST",
            f"{self._component_schema_tree(component_key, version_key)}/",
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    async def get_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> FieldSummary:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "GET",
            f"{self._component_schema_tree(component_key, version_key)}/field/",
            params={"path": field_path},
        )
        return FieldSummary.model_validate(data)

    async def update_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        field_path: str,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "PUT",
            f"{self._component_schema_tree(component_key, version_key)}/field/",
            params={"path": field_path},
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    async def delete_component_field(
        self,
        component_key: ComponentRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> None:
        component_key = _resolve_key(component_key)
        version_key = _resolve_key(version_key)
        await self.request(
            "DELETE",
            f"{self._component_schema_tree(component_key, version_key)}/field/",
            params={"path": field_path},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Collection schema version operations (canonical)
    # ------------------------------------------------------------------ #

    async def list_collection_versions(
        self,
        collection_key: CollectionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> SchemaVersionList:
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET",
            f"{self._collection_versions_base(collection_key)}/",
            params=params,
        )
        return SchemaVersionList.model_validate(data)

    async def create_collection_version(
        self,
        collection_key: CollectionRef,
        payload: Mapping[str, Any],
        *,
        copy_from: SchemaVersionRef | None = None,
    ) -> SchemaVersionSummary:
        collection_key = _resolve_key(collection_key)
        copy_from = _resolve_key(copy_from) if copy_from is not None else None
        params = {"copy_from": copy_from} if copy_from else None
        data = await self.request(
            "POST",
            f"{self._collection_versions_base(collection_key)}/",
            params=params,
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    async def get_collection_version(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        *,
        include_schema: bool | None = None,
    ) -> SchemaVersionSummary:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        params = (
            {"include_schema": str(include_schema).lower()}
            if include_schema is not None
            else None
        )
        data = await self.request(
            "GET",
            f"{self._collection_versions_base(collection_key)}/{version_key}/",
            params=params,
        )
        return SchemaVersionSummary.model_validate(data)

    async def update_collection_version(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> SchemaVersionSummary:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "PUT",
            f"{self._collection_versions_base(collection_key)}/{version_key}/",
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    async def delete_collection_version(
        self, collection_key: CollectionRef, version_key: SchemaVersionRef
    ) -> None:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        await self.request(
            "DELETE",
            f"{self._collection_versions_base(collection_key)}/{version_key}/",
            parse_json=False,
        )

    async def publish_collection_version(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
    ) -> SchemaVersionSummary:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "POST",
            f"{self._collection_versions_base(collection_key)}/{version_key}/publish/",
        )
        return SchemaVersionSummary.model_validate(data)

    async def sync_collection_component(
        self,
        collection_key: CollectionRef,
        *,
        field_paths: Sequence[str] | None = None,
        to_versions: Mapping[str, str] | None = None,
    ) -> SyncComponentResponse:
        """Async sibling of :meth:`ManagementClient.sync_collection_component`."""
        collection_key = _resolve_key(collection_key)
        if field_paths is not None and to_versions:
            extras = set(to_versions.keys()) - set(field_paths)
            if extras:
                raise ValueError(
                    "to_versions includes paths not present in field_paths: "
                    f"{sorted(extras)}"
                )
        body: dict[str, Any] = {}
        if field_paths is not None:
            body["field_paths"] = list(field_paths)
        if to_versions is not None:
            body["to_versions"] = dict(to_versions)
        data = await self.request(
            "POST",
            f"{self._collection_sync_component(collection_key)}/",
            json_body=body,
        )
        return SyncComponentResponse.model_validate(data)

    # ------------------------------------------------------------------ #
    # Collection schema field operations (canonical)
    # ------------------------------------------------------------------ #

    async def list_collection_fields(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FieldList:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "GET",
            f"{self._collection_schema_tree(collection_key, version_key)}/",
            params=params,
        )
        return FieldList.model_validate(data)

    async def create_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "POST",
            f"{self._collection_schema_tree(collection_key, version_key)}/",
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    async def get_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> FieldSummary:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "GET",
            f"{self._collection_schema_tree(collection_key, version_key)}/field/",
            params={"path": field_path},
        )
        return FieldSummary.model_validate(data)

    async def update_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        field_path: str,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "PUT",
            f"{self._collection_schema_tree(collection_key, version_key)}/field/",
            params={"path": field_path},
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    async def delete_collection_field(
        self,
        collection_key: CollectionRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> None:
        collection_key = _resolve_key(collection_key)
        version_key = _resolve_key(version_key)
        await self.request(
            "DELETE",
            f"{self._collection_schema_tree(collection_key, version_key)}/field/",
            params={"path": field_path},
            parse_json=False,
        )

    # ------------------------------------------------------------------ #
    # Folder schema version operations (deprecated)
    # ------------------------------------------------------------------ #

    async def list_folder_versions(
        self,
        folder_key: FolderRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> SchemaVersionList:
        warn_deprecated_method("list_folder_versions", "list_collection_versions")
        folder_key = _resolve_key(folder_key)
        data = await self.request(
            "GET", f"{self._folder_versions_base(folder_key)}/", params=params
        )
        return SchemaVersionList.model_validate(data)

    async def create_folder_version(
        self,
        folder_key: FolderRef,
        payload: Mapping[str, Any],
        *,
        copy_from: SchemaVersionRef | None = None,
    ) -> SchemaVersionSummary:
        warn_deprecated_method("create_folder_version", "create_collection_version")
        folder_key = _resolve_key(folder_key)
        copy_from = _resolve_key(copy_from) if copy_from is not None else None
        params = {"copy_from": copy_from} if copy_from else None
        data = await self.request(
            "POST",
            f"{self._folder_versions_base(folder_key)}/",
            params=params,
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    async def get_folder_version(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        *,
        include_schema: bool | None = None,
    ) -> SchemaVersionSummary:
        warn_deprecated_method("get_folder_version", "get_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        params = (
            {"include_schema": str(include_schema).lower()}
            if include_schema is not None
            else None
        )
        data = await self.request(
            "GET",
            f"{self._folder_versions_base(folder_key)}/{version_key}/",
            params=params,
        )
        return SchemaVersionSummary.model_validate(data)

    async def update_folder_version(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> SchemaVersionSummary:
        warn_deprecated_method("update_folder_version", "update_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "PUT",
            f"{self._folder_versions_base(folder_key)}/{version_key}/",
            json_body=payload,
        )
        return SchemaVersionSummary.model_validate(data)

    async def delete_folder_version(
        self, folder_key: FolderRef, version_key: SchemaVersionRef
    ) -> None:
        warn_deprecated_method("delete_folder_version", "delete_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        await self.request(
            "DELETE",
            f"{self._folder_versions_base(folder_key)}/{version_key}/",
            parse_json=False,
        )

    async def publish_folder_version(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
    ) -> SchemaVersionSummary:
        warn_deprecated_method("publish_folder_version", "publish_collection_version")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "POST",
            f"{self._folder_versions_base(folder_key)}/{version_key}/publish/",
        )
        return SchemaVersionSummary.model_validate(data)

    # ------------------------------------------------------------------ #
    # Folder schema field operations (deprecated)
    # ------------------------------------------------------------------ #

    async def list_folder_fields(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FieldList:
        warn_deprecated_method("list_folder_fields", "list_collection_fields")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "GET",
            f"{self._folder_schema_tree(folder_key, version_key)}/",
            params=params,
        )
        return FieldList.model_validate(data)

    async def create_folder_field(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        warn_deprecated_method("create_folder_field", "create_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "POST",
            f"{self._folder_schema_tree(folder_key, version_key)}/",
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    async def get_folder_field(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        field_path: str,
    ) -> FieldSummary:
        warn_deprecated_method("get_folder_field", "get_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "GET",
            f"{self._folder_schema_tree(folder_key, version_key)}/field/",
            params={"path": field_path},
        )
        return FieldSummary.model_validate(data)

    async def update_folder_field(
        self,
        folder_key: FolderRef,
        version_key: SchemaVersionRef,
        field_path: str,
        payload: Mapping[str, Any],
    ) -> FieldSummary:
        warn_deprecated_method("update_folder_field", "update_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        data = await self.request(
            "PUT",
            f"{self._folder_schema_tree(folder_key, version_key)}/field/",
            params={"path": field_path},
            json_body=payload,
        )
        return FieldSummary.model_validate(data)

    async def delete_folder_field(
        self, folder_key: FolderRef, version_key: SchemaVersionRef, field_path: str
    ) -> None:
        warn_deprecated_method("delete_folder_field", "delete_collection_field")
        folder_key = _resolve_key(folder_key)
        version_key = _resolve_key(version_key)
        await self.request(
            "DELETE",
            f"{self._folder_schema_tree(folder_key, version_key)}/field/",
            params={"path": field_path},
            parse_json=False,
        )

    async def list_projects(
        self, org_key: OrgRef, *, params: Mapping[str, Any] | None = None
    ) -> ProjectList:
        org_key = _resolve_key(org_key)
        data = await self.request(
            "GET", f"{self._projects_base(org_key)}/", params=params
        )
        return ProjectList.model_validate(data)

    async def get_project(
        self, org_key: OrgRef, project_key: ProjectRef
    ) -> ProjectSummary:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        data = await self.request("GET", f"{self._project_root(org_key, project_key)}/")
        return ProjectSummary.model_validate(data)

    async def create_project(
        self, org_key: OrgRef, payload: Mapping[str, Any]
    ) -> ProjectSummary:
        org_key = _resolve_key(org_key)
        data = await self.request(
            "POST", f"{self._projects_base(org_key)}/", json_body=payload
        )
        return ProjectSummary.model_validate(data)

    async def update_project(
        self, org_key: OrgRef, project_key: ProjectRef, payload: Mapping[str, Any]
    ) -> ProjectSummary:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        data = await self.request(
            "PUT", f"{self._project_root(org_key, project_key)}/", json_body=payload
        )
        return ProjectSummary.model_validate(data)

    async def delete_project(self, org_key: OrgRef, project_key: ProjectRef) -> None:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        await self.request(
            "DELETE", f"{self._project_root(org_key, project_key)}/", parse_json=False
        )

    async def list_environments(
        self, org_key: OrgRef, project_key: ProjectRef
    ) -> EnvironmentList:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        payload = await self.request(
            "GET", f"{self._environments_base(org_key, project_key)}/"
        )
        return ManagementClient._coerce_environment_list(payload)

    async def get_environment(
        self, org_key: OrgRef, project_key: ProjectRef, env_key: EnvironmentRef
    ) -> EnvironmentSummary:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        data = await self.request(
            "GET", f"{self._environment_root(org_key, project_key, env_key)}/"
        )
        return EnvironmentSummary.model_validate(data)

    async def create_environment(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        payload: Mapping[str, Any],
    ) -> EnvironmentSummary:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        data = await self.request(
            "POST",
            f"{self._environments_base(org_key, project_key)}/",
            json_body=payload,
        )
        return EnvironmentSummary.model_validate(data)

    async def update_environment(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        env_key: EnvironmentRef,
        payload: Mapping[str, Any],
    ) -> EnvironmentSummary:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        data = await self.request(
            "PUT",
            f"{self._environment_root(org_key, project_key, env_key)}/",
            json_body=payload,
        )
        return EnvironmentSummary.model_validate(data)

    async def delete_environment(
        self, org_key: OrgRef, project_key: ProjectRef, env_key: EnvironmentRef
    ) -> None:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        await self.request(
            "DELETE",
            f"{self._environment_root(org_key, project_key, env_key)}/",
            parse_json=False,
        )

    async def toggle_environment(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        env_key: EnvironmentRef,
        *,
        is_enabled: bool,
    ) -> None:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        await self.request(
            "POST",
            f"{self._environment_root(org_key, project_key, env_key)}/toggle/",
            json_body={"is_enabled": is_enabled},
            parse_json=False,
        )

    async def update_environment_protection(
        self,
        org_key: OrgRef,
        project_key: ProjectRef,
        env_key: EnvironmentRef,
        *,
        protection_level: str,
        protection_reason: str | None = None,
    ) -> EnvironmentSummary:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        payload: dict[str, Any] = {"protection_level": protection_level}
        if protection_reason is not None:
            payload["protection_reason"] = protection_reason
        data = await self.request(
            "PATCH",
            f"{self._environment_root(org_key, project_key, env_key)}/protection/",
            json_body=payload,
        )
        return EnvironmentSummary.model_validate(data)

    async def clear_environment_protection(
        self, org_key: OrgRef, project_key: ProjectRef, env_key: EnvironmentRef
    ) -> EnvironmentSummary:
        org_key = _resolve_key(org_key)
        project_key = _resolve_key(project_key)
        env_key = _resolve_key(env_key)
        return await self.update_environment_protection(
            org_key,
            project_key,
            env_key,
            protection_level="none",
        )

    # ------------------------------------------------------------------ #
    # Locale operations
    # ------------------------------------------------------------------ #

    async def list_locales(self) -> LocaleList:
        payload = await self.request("GET", f"{self._locales_root()}/") or []
        return [LocaleSummary.model_validate(item) for item in payload]

    async def create_locale(self, payload: Mapping[str, Any]) -> LocaleSummary:
        data = await self.request("POST", f"{self._locales_root()}/", json_body=payload)
        return LocaleSummary.model_validate(data)

    async def get_locale(self, code: str) -> LocaleSummary:
        data = await self.request("GET", f"{self._locale_root(code)}/")
        return LocaleSummary.model_validate(data)

    async def update_locale(
        self, code: str, payload: Mapping[str, Any]
    ) -> LocaleSummary:
        data = await self.request(
            "PUT", f"{self._locale_root(code)}/", json_body=payload
        )
        return LocaleSummary.model_validate(data)

    async def delete_locale(self, code: str) -> None:
        await self.request("DELETE", f"{self._locale_root(code)}/", parse_json=False)

    # ------------------------------------------------------------------ #
    # Resource operations
    # ------------------------------------------------------------------ #

    async def list_resources(
        self,
        folder_key: FolderRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> ResourceList:
        folder_key = _resolve_key(folder_key)
        data = await self.request(
            "GET", f"{self._resource_base(folder_key)}/", params=params
        )
        return ResourceList.model_validate(data)

    async def get_resource(
        self, folder_key: FolderRef, resource_key: ResourceRef
    ) -> ResourceSummary:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "GET", f"{self._resource_base(folder_key)}/{resource_key}/"
        )
        return ResourceSummary.model_validate(data)

    async def create_resource(
        self,
        folder_key: FolderRef,
        payload: Mapping[str, Any],
        *,
        external_id: str | None = None,
    ) -> ResourceSummary:
        folder_key = _resolve_key(folder_key)
        body: dict[str, Any] = dict(payload)
        if external_id is not None:
            body["external_id"] = external_id
        data = await self.request(
            "POST",
            f"{self._resource_base(folder_key)}/",
            json_body=body,
        )
        return ResourceSummary.model_validate(data)

    async def upsert_resource(
        self,
        folder_key: FolderRef,
        payload: Mapping[str, Any],
        *,
        external_id: str,
    ) -> ResourceSummary:
        """
        Create or update a resource by external_id.

        If no resource with the given external_id exists in the folder,
        creates a new resource with its first revision (201 Created).
        If a resource is found, creates a new revision for it (200 OK).

        Args:
            folder_key: Target folder key.
            payload: JSON payload matching the folder schema.
            external_id: External identifier for the resource (required).
        """
        folder_key = _resolve_key(folder_key)
        params: dict[str, str] = {"external_id": external_id}
        data = await self.request(
            "PUT",
            f"{self._resource_base(folder_key)}/",
            params=params,
            json_body=payload,
        )
        return ResourceSummary.model_validate(data)

    async def batch_upsert_resources(
        self,
        folder_key: FolderRef,
        items: Sequence[BatchUpsertItem],
        *,
        max_concurrency: int = 5,
        fail_fast: bool = False,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> BatchUpsertResult:
        """
        Upsert multiple resources concurrently using async tasks.

        Each item is processed via :meth:`upsert_resource`. Results are
        collected into a :class:`BatchUpsertResult` containing succeeded
        and failed lists.

        Args:
            folder_key: Target folder key (shared across all items).
            items: Sequence of :class:`BatchUpsertItem` to upsert.
            max_concurrency: Maximum number of parallel workers (default 5).
            fail_fast: If ``True``, stop on first error and raise it.
                If ``False`` (default), collect all results.
            on_progress: Optional callback invoked as
                ``(completed_count, total_count)`` after each item finishes.
        """
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        folder_key = _resolve_key(folder_key)
        total = len(items)
        if total == 0:
            return BatchUpsertResult()

        semaphore = asyncio.Semaphore(max_concurrency)
        succeeded: list[ResourceSummary] = []
        failed: list[BatchItemError] = []
        completed = 0
        first_error: Exception | None = None
        cancel_event = asyncio.Event()

        async def _process(index: int, item: BatchUpsertItem) -> None:
            nonlocal completed, first_error
            if cancel_event.is_set():
                return
            async with semaphore:
                if cancel_event.is_set():
                    return
                try:
                    result = await self.upsert_resource(
                        folder_key,
                        item.payload,
                        external_id=item.external_id,
                    )
                    succeeded.append(result)
                except Exception as exc:
                    if fail_fast:
                        if first_error is None:
                            first_error = exc
                        cancel_event.set()
                        return
                    failed.append(
                        BatchItemError(
                            index=index,
                            external_id=item.external_id,
                            exception=exc,
                        )
                    )
                finally:
                    completed += 1
                    if on_progress is not None:
                        try:
                            on_progress(completed, total)
                        except Exception:
                            pass

        tasks = [asyncio.create_task(_process(i, item)) for i, item in enumerate(items)]
        await asyncio.gather(*tasks)

        if fail_fast and first_error is not None:
            raise first_error

        return BatchUpsertResult(succeeded=succeeded, failed=failed)

    async def update_resource(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        payload: Mapping[str, Any],
    ) -> ResourceSummary:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        await self.request(
            "PUT",
            f"{self._resource_base(folder_key)}/{resource_key}/",
            json_body=payload,
            parse_json=False,
        )
        return await self.get_resource(folder_key, resource_key)

    async def delete_resource(
        self, folder_key: FolderRef, resource_key: ResourceRef
    ) -> None:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        await self.request(
            "DELETE",
            f"{self._resource_base(folder_key)}/{resource_key}/",
            parse_json=False,
        )

    async def get_resource_data(
        self, folder_key: FolderRef, resource_key: ResourceRef
    ) -> Mapping[str, Any]:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        return await self.request(
            "GET", f"{self._resource_base(folder_key)}/{resource_key}/data/"
        )

    async def list_revisions(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> RevisionList:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "GET", f"{self._revision_base(folder_key, resource_key)}/", params=params
        )
        return RevisionList.model_validate(data)

    async def create_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        payload: Mapping[str, Any],
    ) -> RevisionSummary:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "POST",
            f"{self._revision_base(folder_key, resource_key)}/",
            json_body=payload,
        )
        return RevisionSummary.model_validate(data)

    async def get_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> RevisionSummary:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        data = await self.request(
            "GET",
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/",
        )
        return RevisionSummary.model_validate(data)

    async def update_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
        payload: Mapping[str, Any],
    ) -> RevisionSummary:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        data = await self.request(
            "PUT",
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/",
            json_body=payload,
        )
        return RevisionSummary.model_validate(data)

    async def delete_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> None:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        await self.request(
            "DELETE",
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/",
            parse_json=False,
        )

    async def publish_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
        payload: Mapping[str, Any] | None = None,
    ) -> RevisionSummary:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        data = await self.request(
            "POST",
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/publish/",
            json_body=payload,
        )
        return RevisionSummary.model_validate(data)

    async def validate_revision(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> Mapping[str, Any]:
        """Validate a revision before publishing. Returns validation errors if any."""
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        path = (
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/validate/"
        )
        return await self.request("POST", path)

    async def get_revision_data(
        self,
        folder_key: FolderRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> Mapping[str, Any]:
        folder_key = _resolve_key(folder_key)
        resource_key = _resolve_key(resource_key)
        revision_key = _resolve_key(revision_key)
        return await self.request(
            "GET",
            f"{self._revision_base(folder_key, resource_key)}/{revision_key}/data/",
        )

    # ------------------------------------------------------------------ #
    # Files
    # ------------------------------------------------------------------ #

    async def list_upload_links(
        self,
        collection_key: CollectionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> UploadLinkList:
        """List a files collection's upload links, newest first.

        Args:
            collection_key: Key of the files collection.
            params: Optional ``limit`` (at most 100), ``offset`` and ``state``:
                ``active``, ``ended`` or ``all`` (the default).
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET", f"{self._upload_links_root(collection_key)}/", params=params
        )
        return UploadLinkList.model_validate(data)

    async def create_upload_link(
        self,
        collection_key: CollectionRef,
        *,
        owner: ResourceRef,
        title: str,
        instructions: str | None = None,
        max_files: int | None = None,
        allowed_kinds: Sequence[str] | None = None,
        expires_in: int | None = None,
    ) -> UploadLinkCreated:
        """Create an upload link: a hosted page where an end user adds files.

        The collection must be strict. Works with a user token or a Management API
        key of this environment. Read the link back with :meth:`get_upload_link`;
        the Flux upload status answers only for the Flux key that started an
        upload, never for a link made here.

        ``upload_url`` carries the link's token and is returned only by this call.

        Args:
            collection_key: Key of the files collection.
            owner: The parent record that owns the uploaded files. The caller must
                be able to read it.
            title: Heading of the hosted page: 1 to 80 characters, one line.
            instructions: Plain text under the heading, up to 500 characters.
            max_files: How many files the link accepts, from 1 to 10 (default 1).
            allowed_kinds: Narrows the collection's kinds for this link: any of
                ``"image"``, ``"document"``, ``"archive"``.
            expires_in: The link's lifetime in seconds, from 300 (5 minutes) to
                86400 (24 hours). Without it, the link lasts 30 minutes.
        """
        collection_key = _resolve_key(collection_key)
        body = _upload_link_body(
            owner=owner,
            title=title,
            instructions=instructions,
            max_files=max_files,
            allowed_kinds=allowed_kinds,
            expires_in=expires_in,
        )
        data = await self._transport.arequest(
            "POST",
            f"{self._upload_links_root(collection_key)}/",
            json_body=body,
            allow_retries=False,
        )
        return UploadLinkCreated.model_validate(data)

    async def get_upload_link(
        self, collection_key: CollectionRef, upload_id: str
    ) -> UploadLink:
        """Read one upload link with its sessions and the status of each file.

        Args:
            collection_key: Key of the files collection.
            upload_id: The link's ``upload_id``.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET", f"{self._upload_link_root(collection_key, upload_id)}/"
        )
        return UploadLink.model_validate(data)

    async def revoke_upload_link(
        self, collection_key: CollectionRef, upload_id: str
    ) -> UploadLink:
        """Revoke an upload link. Revoking a revoked link returns the same state.

        Files already uploaded through the link are not affected.

        Args:
            collection_key: Key of the files collection.
            upload_id: The link's ``upload_id``.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "POST", f"{self._upload_link_root(collection_key, upload_id)}/revoke/"
        )
        return UploadLink.model_validate(data)

    async def get_file_analysis(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Read a record's file: its verdict, the checks that ran and every finding.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/analysis/"
        )
        return FileRecordView.model_validate(data)

    async def approve_file(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Release a file held for a reviewer.

        The answer's ``outcome`` says what happened; a publish that goes back
        through processing completes on its own. A file no reviewer holds is
        ``409 file_not_in_review``, ``file_not_ready`` or ``file_erased``.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = await self._transport.arequest(
            "POST",
            f"{self._file_root(collection_key, resource_key)}/approve/",
            allow_retries=False,
        )
        return FileRecordView.model_validate(data)

    async def reject_file(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Reject a file held for a reviewer. Repeating it returns the same state.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "POST", f"{self._file_root(collection_key, resource_key)}/reject/"
        )
        return FileRecordView.model_validate(data)

    async def reanalyze_file(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileRecordView:
        """Analyze a file again under the collection's live policy.

        Accepted work runs in the background; a published generation keeps serving
        until the new one publishes. A ``storage_only`` collection answers
        ``409 reanalysis_requires_agent_ready``. This is paid processing: a refusal
        over the plan raises :class:`FilesQuotaExceeded`, a quota that cannot be read
        raises :class:`FilesQuotaUnavailable`, and over a budget is ``429``.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = await self._transport.arequest(
            "POST",
            f"{self._file_root(collection_key, resource_key)}/reanalyze/",
            allow_retries=False,
        )
        return FileRecordView.model_validate(data)

    async def get_file_original(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileDownload:
        """Get a short-lived link to a record's original file.

        A state that cannot be downloaded now is a ``409``: ``detail["reason"]`` of
        the raised error names it. Check ``warnings`` before opening the file.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/file/original/"
        )
        return FileDownload.model_validate(data)

    async def get_file_safe_copy(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> FileDownload:
        """Get a short-lived link to a record's safe copy.

        It is an image-only PDF, or a PNG for an image: read ``content_type``.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/file/safe-copy/"
        )
        return FileDownload.model_validate(data)

    async def get_file_page(
        self, collection_key: CollectionRef, resource_key: ResourceRef, page: int
    ) -> FileDownload:
        """Get a short-lived link to the redacted PNG of one page.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
            page: Page number.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        data = await self.request(
            "GET", f"{self._file_root(collection_key, resource_key)}/file/pages/{page}/"
        )
        return FileDownload.model_validate(data)

    async def get_file_page_detail(
        self, collection_key: CollectionRef, resource_key: ResourceRef, page: int
    ) -> FilePageDetail:
        """Read one page: its redacted image, what was withheld, its tables and the
        text an agent receives.

        Args:
            collection_key: Key of the files collection.
            resource_key: Key of the record.
            page: Page number.
        """
        collection_key = _resolve_key(collection_key)
        resource_key = _resolve_key(resource_key)
        root = self._file_root(collection_key, resource_key)
        data = await self.request("GET", f"{root}/file/pages/{page}/detail/")
        return FilePageDetail.model_validate(data)

    async def list_file_tombstones(
        self,
        collection_key: CollectionRef,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> FileTombstoneList:
        """List a collection's blocked and rejected files, newest first.

        Args:
            collection_key: Key of the files collection.
            params: Optional ``limit`` (at most 100) and ``offset``.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET", f"{self._file_tombstones_root(collection_key)}/", params=params
        )
        return FileTombstoneList.model_validate(data)

    async def get_files_policy(self, collection_key: CollectionRef) -> FilesPolicy:
        """Read a collection's live files policy.

        Args:
            collection_key: Key of the files collection.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request("GET", f"{self._files_policy_root(collection_key)}/")
        return FilesPolicy.model_validate(data)

    async def update_files_policy(
        self,
        collection_key: CollectionRef,
        payload: FilesPolicyBody | Mapping[str, Any],
    ) -> FilesPolicy:
        """Replace a collection's files policy with a new version.

        A full replacement: an omitted field takes its default. Sending the live
        body again creates no version.

        Args:
            collection_key: Key of the files collection.
            payload: The policy body.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "PUT",
            f"{self._files_policy_root(collection_key)}/",
            json_body=_files_policy_body(payload),
        )
        return FilesPolicy.model_validate(data)

    async def list_file_review_queue(
        self,
        *,
        collection: CollectionRef | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> FileReviewQueue:
        """List the files held for a reviewer in this environment, newest first.

        Args:
            collection: Narrows the queue to one collection. One the caller cannot
                read, or that does not exist, is an empty page.
            params: Optional ``limit`` (at most 100) and ``offset``.
        """
        query = dict(params or {})
        if collection is not None:
            query["collection"] = _resolve_key(collection)
        data = await self.request("GET", f"{self._files_review_root()}/", params=query)
        return FileReviewQueue.model_validate(data)

    # ------------------------------------------------------------------ #
    # Webhooks
    # ------------------------------------------------------------------ #

    async def list_webhook_endpoints(
        self, *, params: Mapping[str, Any] | None = None
    ) -> WebhookEndpointList:
        """List the environment's webhook endpoints, newest first.

        Each item carries ``stats_24h``. Secrets are never included.

        Args:
            params: Optional ``status`` (``active``, ``paused`` or ``disabled``),
                ``limit`` (at most 200) and ``offset``.
        """
        data = await self.request(
            "GET", f"{self._webhooks_root()}/endpoints/", params=params
        )
        return WebhookEndpointList.model_validate(data)

    async def create_webhook_endpoint(
        self,
        *,
        url: str,
        event_types: Sequence[str],
        description: str | None = None,
        collection_keys: Sequence[CollectionRef] | None = None,
        payload_mode: str | None = None,
        version: int | None = None,
    ) -> WebhookEndpointCreated:
        """Create a webhook endpoint.

        The answer carries the signing ``secret``; read it again later with
        `get_webhook_endpoint_secret`. An environment holds at most 20
        endpoints (``WebhookEndpointLimitExceeded``). A ``content`` endpoint also
        needs read access to the content it will deliver.

        Args:
            url: The ``https`` URL deliveries are sent to.
            event_types: Event types to receive, at least one. See
                `list_webhook_event_types`.
            description: Free text, at most 255 characters.
            collection_keys: Collections to receive events from, at most 50. Empty
                or omitted for every collection.
            payload_mode: ``references`` (the default) or ``content``.
            version: Payload version; ``1`` is the only one.
        """
        body = _webhook_endpoint_body(
            url=url,
            event_types=event_types,
            description=description,
            collection_keys=collection_keys,
            payload_mode=payload_mode,
            version=version,
        )
        data = await self._transport.arequest(
            "POST",
            f"{self._webhooks_root()}/endpoints/",
            json_body=body,
            allow_retries=False,
        )
        return WebhookEndpointCreated.model_validate(data)

    async def get_webhook_endpoint(self, endpoint_id: str) -> WebhookEndpoint:
        """Read one webhook endpoint. It carries neither the secret nor ``stats_24h``.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        data = await self.request("GET", f"{self._webhook_endpoint_root(endpoint_id)}/")
        return WebhookEndpoint.model_validate(data)

    async def update_webhook_endpoint(
        self,
        endpoint_id: str,
        *,
        url: str | None = None,
        event_types: Sequence[str] | None = None,
        description: str | None = None,
        collection_keys: Sequence[CollectionRef] | None = None,
        payload_mode: str | None = None,
        version: int | None = None,
        status: str | None = None,
    ) -> WebhookEndpoint:
        """Change the given fields of an endpoint and leave the rest alone.

        ``status`` accepts ``active`` or ``paused``. Setting ``active`` on a paused
        or disabled endpoint resumes it and clears its failure streak; events that
        happened meanwhile are not sent, but failed deliveries can be sent again
        with `recover_webhook_deliveries`.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        body = _webhook_endpoint_body(
            url=url,
            event_types=event_types,
            description=description,
            collection_keys=collection_keys,
            payload_mode=payload_mode,
            version=version,
            status=status,
        )
        data = await self.request(
            "PATCH", f"{self._webhook_endpoint_root(endpoint_id)}/", json_body=body
        )
        return WebhookEndpoint.model_validate(data)

    async def delete_webhook_endpoint(self, endpoint_id: str) -> None:
        """Delete an endpoint and its pending deliveries.

        Its finished deliveries and attempts stay in the event log for 30 days,
        with ``endpoint.deleted`` true.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        await self.request(
            "DELETE", f"{self._webhook_endpoint_root(endpoint_id)}/", parse_json=False
        )

    async def list_webhook_endpoint_deliveries(
        self, endpoint_id: str, *, params: Mapping[str, Any] | None = None
    ) -> WebhookEndpointDeliveryList:
        """List an endpoint's deliveries, newest first, each with the event it carries.

        Args:
            endpoint_id: The endpoint's ``id``.
            params: Optional ``limit`` (at most 200) and ``offset``.
        """
        data = await self.request(
            "GET",
            f"{self._webhook_endpoint_root(endpoint_id)}/deliveries/",
            params=params,
        )
        return WebhookEndpointDeliveryList.model_validate(data)

    async def get_webhook_endpoint_secret(self, endpoint_id: str) -> WebhookSecret:
        """Read the endpoint's current signing secret: the newest, during a rotation.

        Needs ``webhooks:update``. The secret is left out of ``repr()``.

        Args:
            endpoint_id: The endpoint's ``id``.
        """
        data = await self.request(
            "GET", f"{self._webhook_endpoint_root(endpoint_id)}/secret/"
        )
        return WebhookSecret.model_validate(data)

    async def rotate_webhook_endpoint_secret(
        self, endpoint_id: str, *, expire_previous_now: bool = False
    ) -> WebhookSecretRotation:
        """Create a new signing secret and return it.

        The previous secret stays valid for 24 hours, and deliveries carry a
        signature for each valid secret; with ``expire_previous_now`` it stops at
        once. Needs ``webhooks:update``. The secret is left out of ``repr()``.

        Args:
            endpoint_id: The endpoint's ``id``.
            expire_previous_now: Stop signing with the previous secret immediately.
        """
        data = await self._transport.arequest(
            "POST",
            f"{self._webhook_endpoint_root(endpoint_id)}/secret/rotate/",
            json_body={"expire_previous_now": expire_previous_now},
            allow_retries=False,
        )
        return WebhookSecretRotation.model_validate(data)

    async def send_webhook_test_event(
        self, endpoint_id: str, event_type: str
    ) -> WebhookTestEvent:
        """Send a sample event to this endpoint only, with ``test`` true in the envelope.

        It is sent whatever the endpoint's event types and collection filter, but
        the endpoint must be active (``WebhookEndpointNotActive``).

        Args:
            endpoint_id: The endpoint's ``id``.
            event_type: Any type of the catalogue.
        """
        data = await self._transport.arequest(
            "POST",
            f"{self._webhook_endpoint_root(endpoint_id)}/test/",
            json_body={"event_type": event_type},
            allow_retries=False,
        )
        return WebhookTestEvent.model_validate(data)

    async def recover_webhook_deliveries(
        self, endpoint_id: str, *, since: datetime | str
    ) -> WebhookRecovery:
        """Send again the endpoint's failed deliveries created at or after ``since``.

        Each becomes a new pending delivery of the same event. One call queues at
        most 10,000 deliveries; when ``more`` is true, call again with the same
        ``since``.

        Args:
            endpoint_id: The endpoint's ``id``.
            since: ISO 8601 time within the last 30 days; a time without a zone is
                read as UTC.
        """
        data = await self._transport.arequest(
            "POST",
            f"{self._webhook_endpoint_root(endpoint_id)}/recover/",
            json_body={"since": _iso_datetime(since)},
            allow_retries=False,
        )
        return WebhookRecovery.model_validate(data)

    async def list_webhook_events(
        self, *, params: Mapping[str, Any] | None = None
    ) -> WebhookEventList:
        """List the events of the last 30 days, newest first, with ``delivery_counts``.

        Args:
            params: Optional ``type``, ``endpoint`` (an endpoint ``id``), ``status``
                (``pending``, ``succeeded`` or ``dead``), ``test`` (``true`` or
                ``false``), ``after``, ``before`` (ISO 8601), ``limit`` (at most
                200) and ``offset``.
        """
        data = await self.request(
            "GET", f"{self._webhooks_root()}/events/", params=params
        )
        return WebhookEventList.model_validate(data)

    async def get_webhook_event(self, event_id: str) -> WebhookEventDetail:
        """Read one event with its envelope and all its deliveries, oldest first.

        Args:
            event_id: The event's ``id``, for example ``evt_01JCX3Q9W2B5V7RZ0D4K6M8P1T``.
        """
        data = await self.request("GET", f"{self._webhook_event_root(event_id)}/")
        return WebhookEventDetail.model_validate(data)

    async def list_webhook_event_attempts(
        self, event_id: str, *, params: Mapping[str, Any] | None = None
    ) -> WebhookAttemptList:
        """List every attempt to deliver the event, across endpoints, oldest first.

        Args:
            event_id: The event's ``id``.
            params: Optional ``limit`` (at most 200) and ``offset``.
        """
        data = await self.request(
            "GET", f"{self._webhook_event_root(event_id)}/attempts/", params=params
        )
        return WebhookAttemptList.model_validate(data)

    async def redeliver_webhook_event(
        self, event_id: str, *, endpoint_id: str | None = None
    ) -> WebhookRedeliveryResult:
        """Send the event again as a new delivery, with the same event ``id``.

        With ``endpoint_id`` the event goes to that endpoint. Without it, the event
        goes to every endpoint that had a delivery of it and is active and
        subscribed to it now; the others are listed in ``skipped``.

        Args:
            event_id: The event's ``id``.
            endpoint_id: Redeliver to this endpoint only.
        """
        body = {"endpoint_id": endpoint_id} if endpoint_id is not None else {}
        data = await self._transport.arequest(
            "POST",
            f"{self._webhook_event_root(event_id)}/redeliver/",
            json_body=body,
            allow_retries=False,
        )
        return WebhookRedeliveryResult.model_validate(data)

    async def list_webhook_event_types(self) -> WebhookEventTypeList:
        """List the event-type catalogue with the JSON Schema of each payload mode."""
        data = await self.request("GET", f"{self._webhooks_root()}/event-types/")
        return WebhookEventTypeList.model_validate(data)

    # ------------------------------------------------------------------ #
    # Tenant signing keys and tenant limits
    # ------------------------------------------------------------------ #

    async def list_tenant_signing_keys(
        self,
        *,
        parent_key: FluxAPIKeyRef | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> TenantSigningKeyList:
        """List the environment's tenant signing keys, revoked ones included, oldest first.

        Keys the caller cannot read are left out.

        Args:
            parent_key: Only keys with this parent Flux API key.
            params: Optional ``limit`` and ``offset``.
        """
        query = dict(params or {})
        if parent_key is not None:
            query["parent_key"] = _resolve_key(parent_key)
        data = await self.request(
            "GET", f"{self._tenant_signing_keys_root()}/", params=query or None
        )
        return TenantSigningKeyList.model_validate(data)

    async def create_tenant_signing_key(
        self,
        *,
        parent_key: FluxAPIKeyRef,
        anchor_collections: Sequence[CollectionRef],
        apis: Mapping[str, Sequence[str]],
        public_key: str | None = None,
        generate: bool = False,
        collections: Sequence[CollectionRef] | None = None,
        shared_read: Sequence[CollectionRef] | None = None,
        max_ttl_seconds: int | None = None,
        max_anchors: int | None = None,
        limits: Mapping[str, Any] | None = None,
        description: str | None = None,
    ) -> TenantSigningKeyCreated:
        """Register a tenant signing key, or have FoxNose generate the key pair.

        Pass exactly one of ``public_key`` and ``generate=True``. With ``generate`` the
        answer carries ``private_key`` once; it is not stored. To keep the private key
        on your side only, make the pair with
        :func:`~foxnose_sdk.tenant_tokens.generate_tenant_signing_key` and pass its
        ``public_key``.

        Args:
            parent_key: The parent Flux API key. A token never has more access than
                this key's role.
            anchor_collections: Owner collections (keys, not aliases), 1 to 100.
            apis: Actions per Flux API prefix, such as ``{"support": ["read"]}``.
            public_key: A P-256 public key, base64 SPKI DER or a base64 compressed point.
            generate: Generate the key pair.
            collections: Collections a token can reach under its anchors. Default: the
                anchor collections and every strict-reference collection below them.
            shared_read: Collections without an owner that tokens read whole.
            max_ttl_seconds: Longest token lifetime, 60 to 86400 (900 by default).
            max_anchors: Most anchors per token, 1 to 10 (1 by default).
            limits: ``{"rpm_per_subject": n, "uploads_per_subject_per_hour": n}``.
            description: A label, at most 255 characters.

        Raises:
            ValueError: Neither or both of ``public_key`` and ``generate``.
        """
        body = _signing_key_body(
            parent_key=parent_key,
            anchor_collections=anchor_collections,
            apis=apis,
            public_key=public_key,
            generate=generate,
            collections=collections,
            shared_read=shared_read,
            max_ttl_seconds=max_ttl_seconds,
            max_anchors=max_anchors,
            limits=limits,
            description=description,
        )
        data = await self._transport.arequest(
            "POST",
            f"{self._tenant_signing_keys_root()}/",
            json_body=body,
            allow_retries=False,
        )
        return TenantSigningKeyCreated.model_validate(data)

    async def get_tenant_signing_key(self, kid: str) -> TenantSigningKey:
        """Read one tenant signing key.

        Args:
            kid: The signing key id, ``tsk_…``.
        """
        data = await self.request("GET", f"{self._tenant_signing_key_root(kid)}/")
        return TenantSigningKey.model_validate(data)

    async def update_tenant_signing_key(
        self,
        kid: str,
        *,
        description: str = _UNSET,
        limits: Mapping[str, Any] | None = _UNSET,
        not_before: datetime | str = _UNSET,
    ) -> TenantSigningKey:
        """Change a signing key's label, per-key limits or cutoff for older tokens.

        Pass at least one argument.

        Args:
            description: A label, at most 255 characters.
            limits: Per-key limits, or ``None`` to clear them.
            not_before: ``"now"`` (60 seconds from now), or a time at least 60 seconds
                ahead as a timezone-aware ``datetime`` or an ISO 8601 string with an
                offset. Tokens with ``iat`` before it are refused. It only moves forward.
        """
        body = _signing_key_patch_body(
            description=description, limits=limits, not_before=not_before
        )
        data = await self.request(
            "PATCH", f"{self._tenant_signing_key_root(kid)}/", json_body=body
        )
        return TenantSigningKey.model_validate(data)

    async def delete_tenant_signing_key(self, kid: str) -> None:
        """Revoke a signing key. Repeating the call also succeeds.

        Flux may accept the key's tokens for up to about 60 seconds more.

        Args:
            kid: The signing key id.
        """
        await self.request(
            "DELETE", f"{self._tenant_signing_key_root(kid)}/", parse_json=False
        )

    async def add_tenant_token_revocation(
        self,
        kid: str,
        *,
        jti: str | None = None,
        sub: str | None = None,
        before: datetime | str | None = None,
    ) -> TenantTokenRevocation:
        """Refuse one token (``jti``) or one end user's tokens (``sub``).

        Pass exactly one of ``jti`` and ``sub``. Neither value is stored, only its hash.

        Args:
            kid: The signing key id.
            jti: The token's ``jti``.
            sub: The end user's ``sub``. Their tokens with ``iat`` at or before
                ``before`` are refused.
            before: With ``sub`` only: a time at least 60 seconds ahead, as a
                timezone-aware ``datetime`` or an ISO 8601 string with an offset
                (60 seconds from now by default).
        """
        body = _revocation_body(jti=jti, sub=sub, before=before)
        data = await self._transport.arequest(
            "POST",
            f"{self._tenant_signing_key_root(kid)}/revocations/",
            json_body=body,
            allow_retries=False,
        )
        return TenantTokenRevocation.model_validate(data)

    async def get_tenant_limits(self) -> TenantLimits:
        """Read the environment's tenant-token rate limits."""
        data = await self.request("GET", f"{self._tenant_limits_root()}/")
        return TenantLimits.model_validate(data)

    async def update_tenant_limits(
        self,
        *,
        rpm_per_subject: int | None = None,
        rpm_per_anchor: int | None = None,
        uploads_per_subject_per_hour: int | None = None,
    ) -> TenantLimits:
        """Replace the environment's tenant-token rate limits.

        All three are sent: one left as ``None`` returns to its default.

        Args:
            rpm_per_subject: Requests per minute for one end user.
            rpm_per_anchor: Requests per minute for one owner record.
            uploads_per_subject_per_hour: Upload starts per hour for one end user.
        """
        body = _limit_values(
            {
                "rpm_per_subject": rpm_per_subject,
                "rpm_per_anchor": rpm_per_anchor,
                "uploads_per_subject_per_hour": uploads_per_subject_per_hour,
            },
            "limits",
        )
        data = await self.request(
            "PUT", f"{self._tenant_limits_root()}/", json_body=body
        )
        return TenantLimits.model_validate(data)

    # ------------------------------------------------------------------ #
    # Guardrails
    # ------------------------------------------------------------------ #

    async def get_guardrails_policy(
        self, collection_key: CollectionRef
    ) -> GuardrailsPolicy:
        """Read a collection's guardrails policy.

        A collection without a policy answers mode ``off`` with ``version`` ``None``.

        Args:
            collection_key: Key of the collection.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET", f"{self._guardrails_policy_root(collection_key)}/"
        )
        return GuardrailsPolicy.model_validate(data)

    async def update_guardrails_policy(
        self,
        collection_key: CollectionRef,
        payload: GuardrailsPolicyBody | Mapping[str, Any],
    ) -> GuardrailsPolicy:
        """Replace a collection's guardrails policy with a new version.

        Only the fields that are set are sent; a ``mode`` left out keeps the
        collection's mode. Sending the live body again creates no version.

        Args:
            collection_key: Key of the collection.
            payload: The policy body.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "PUT",
            f"{self._guardrails_policy_root(collection_key)}/",
            json_body=_guardrails_policy_body(payload),
        )
        return GuardrailsPolicy.model_validate(data)

    async def list_held_revisions(
        self,
        collection_key: CollectionRef,
        *,
        status: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> HeldRevisionList:
        """List a collection's retained held revisions, newest first.

        Args:
            collection_key: Key of the collection.
            status: ``needs_review``, ``screening``, ``blocked``, ``rejected`` or
                ``superseded``.
            params: Optional ``limit`` (at most 200) and ``offset``.
        """
        collection_key = _resolve_key(collection_key)
        query = dict(params or {})
        if status is not None:
            query["status"] = status
        data = await self.request(
            "GET",
            f"{self._guardrails_held_root(collection_key)}/",
            params=query or None,
        )
        return HeldRevisionList.model_validate(data)

    async def release_held_revision(
        self,
        collection_key: CollectionRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> HeldRevisionDecision:
        """Publish a held revision. It is re-evaluated under the live policy first.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
            revision_key: Key of the held revision.
        """
        root = self._revision_guardrails_root(
            _resolve_key(collection_key),
            _resolve_key(resource_key),
            _resolve_key(revision_key),
        )
        data = await self._transport.arequest(
            "POST", f"{root}/release/", allow_retries=False
        )
        return HeldRevisionDecision.model_validate(data)

    async def reject_held_revision(
        self,
        collection_key: CollectionRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
        *,
        reason: str | None = None,
    ) -> HeldRevisionDecision:
        """Reject a held revision; it is never published.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
            revision_key: Key of the held revision.
            reason: Why, at most 500 characters.
        """
        root = self._revision_guardrails_root(
            _resolve_key(collection_key),
            _resolve_key(resource_key),
            _resolve_key(revision_key),
        )
        data = await self._transport.arequest(
            "POST",
            f"{root}/reject/",
            json_body=_reject_body(reason),
            allow_retries=False,
        )
        return HeldRevisionDecision.model_validate(data)

    async def reject_held_revisions(
        self,
        collection_key: CollectionRef,
        items: Sequence[HeldRevisionRef],
        *,
        reason: str | None = None,
    ) -> GuardrailsBatchResult:
        """Reject up to 50 held revisions. Each item succeeds or fails on its own.

        Args:
            collection_key: Key of the collection.
            items: ``(resource_key, revision_key)`` pairs, or mappings with those keys.
            reason: Why, at most 500 characters.
        """
        collection_key = _resolve_key(collection_key)
        body: dict[str, Any] = {"items": _held_items(items)}
        if reason is not None:
            body["reason"] = reason
        data = await self._transport.arequest(
            "POST",
            f"{self._guardrails_held_root(collection_key)}/reject/",
            json_body=body,
            allow_retries=False,
        )
        return GuardrailsBatchResult.model_validate(data)

    async def rescreen_held_revisions(
        self,
        collection_key: CollectionRef,
        items: Sequence[HeldRevisionRef],
    ) -> GuardrailsBatchResult:
        """Screen up to 50 held revisions again; each is published only if ``clean``.

        Args:
            collection_key: Key of the collection.
            items: ``(resource_key, revision_key)`` pairs, or mappings with those keys.
        """
        collection_key = _resolve_key(collection_key)
        data = await self._transport.arequest(
            "POST",
            f"{self._guardrails_held_root(collection_key)}/rescreen/",
            json_body={"items": _held_items(items)},
            allow_retries=False,
        )
        return GuardrailsBatchResult.model_validate(data)

    async def get_guardrails_usage(
        self, collection_key: CollectionRef
    ) -> GuardrailsUsage:
        """Read a collection's review backlog and this hour's screening budget.

        Args:
            collection_key: Key of the collection.
        """
        collection_key = _resolve_key(collection_key)
        data = await self.request(
            "GET", f"{self._guardrails_usage_root(collection_key)}/"
        )
        return GuardrailsUsage.model_validate(data)

    async def list_guardrails_review_queue(
        self,
        *,
        kind: str | None = None,
        collection: CollectionRef | None = None,
        status: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> GuardrailsReviewQueue:
        """List what the environment holds for a person to review, newest first.

        Args:
            kind: ``held`` (the default) or ``needs_review``.
            collection: Narrows the list to one collection.
            status: With ``kind="held"`` only: a status of :meth:`list_held_revisions`.
            params: Optional ``limit`` (at most 100) and ``offset``.
        """
        query = dict(params or {})
        if kind is not None:
            query["kind"] = kind
        if collection is not None:
            query["collection"] = _resolve_key(collection)
        if status is not None:
            query["status"] = status
        data = await self.request(
            "GET",
            f"/v1/{self.environment_key}/guardrails/review/",
            params=query or None,
        )
        return GuardrailsReviewQueue.model_validate(data)

    async def get_revision_guardrails(
        self,
        collection_key: CollectionRef,
        resource_key: ResourceRef,
        revision_key: RevisionRef,
    ) -> RevisionGuardrails:
        """Read the team view of a revision: provenance, findings and review state.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
            revision_key: Key of the revision.
        """
        root = self._revision_guardrails_root(
            _resolve_key(collection_key),
            _resolve_key(resource_key),
            _resolve_key(revision_key),
        )
        data = await self.request("GET", f"{root}/")
        return RevisionGuardrails.model_validate(data)

    async def mark_resource_reviewed(
        self, collection_key: CollectionRef, resource_key: ResourceRef
    ) -> MarkReviewedResult:
        """Vouch for a record's published content.

        Creates and publishes a revision with the same data, whose origin is the
        caller, so fields written by untrusted writers are not tainted in it.

        Args:
            collection_key: Key of the collection.
            resource_key: Key of the record.
        """
        root = self._resource_guardrails_root(
            _resolve_key(collection_key), _resolve_key(resource_key)
        )
        data = await self._transport.arequest(
            "POST", f"{root}/mark-reviewed/", allow_retries=False
        )
        return MarkReviewedResult.model_validate(data)

    async def get_guardrails_catalog(self) -> GuardrailsCatalog:
        """Read the wording the API uses for findings, states and writers."""
        data = await self.request(
            "GET", f"/v1/{self.environment_key}/guardrails/catalog/"
        )
        return GuardrailsCatalog.model_validate(data)

    async def aclose(self) -> None:
        await self._transport.aclose()
