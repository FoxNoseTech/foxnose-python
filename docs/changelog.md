# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.13.0] - 2026-12-09

### Added

- **`Secure-V2` request signing** for `SecureKeyAuth`. The signature covers the method, path, query string, `Content-Type` and `If-Match` headers, body hash, timestamp and a random nonce, and is sent with `X-Fox-Date` and `X-Fox-Nonce`. A new timestamp, nonce and signature are made for every attempt, retries included. `SecureKeyAuth` takes `signature_version="v1"` or `"v2"`.
- `RequestData.headers`: the headers a request is sent with, so an auth strategy can sign them.

### Changed

- `ManagementClient` and `AsyncManagementClient` sign with `Secure-V2` when they are given a `SecureKeyAuth` without an explicit `signature_version`. Pass `signature_version="v1"` to keep the earlier scheme. `FluxClient` and `AsyncFluxClient` are unchanged and sign with `v1`.
- `FluxClient` and `AsyncFluxClient` refuse a `SecureKeyAuth` with `signature_version="v2"` and raise `ValueError`: Flux accepts `v1` only.
- `SecureKeyAuth` raises `FoxnoseAuthError` when its private key is not an ECDSA P-256 key.
- A `Secure-V2` request the server would refuse raises `FoxnoseAuthError` before it is sent: a query string with a malformed percent-escape or that is not UTF-8 once decoded, an empty `If-Match` header, or a `nonce_factory` value that is not 22 to 64 characters of `A-Z`, `a-z`, `0-9`, `_` and `-`.

## [0.12.0] - 2026-12-07

### Added

- `PlanDetails.file_units_enabled` and `PlanDetails.file_units_allowance`: the file processing terms of the current billing period, on the active plan of `get_organization_plan()`. `file_units_allowance` is `None` when file units are unlimited or not enabled.

### Changed

- `FilesQuotaExceeded` raised by the Flux client now carries `axis`, `reason`, `used_units`, `included_units`, `cap_usd`, `window_resets_at` and `upgrade_url` or `raise_cap_url`, as Flux returns them. A refusal to a tenant token still carries the code only.

## [0.11.0] - 2026-12-03

### Added

- **Tenant tokens.** `sign_tenant_token` signs an `fxt_` token for one end user with a tenant signing key's private key (ES256, 64-byte `R || S` signature, the claim set of the Flux API reference). `generate_tenant_signing_key` makes a P-256 key pair locally, so the private key never has to leave your backend. Arguments that break a rule every token must follow raise `ValueError`.
- `TenantTokenAuth(mint)` sends the token as `Bearer`, mints a new one 60 seconds before expiry, and on a `401` with `error="invalid_token"` mints again and sends the request once more. It works as the `auth` of `FluxClient` / `AsyncFluxClient`, as an `httpx.Auth` (MCP Python SDK before 2.0: `streamablehttp_client(url, auth=...)`), and as a callable that sets the header (MCP Python SDK 2.x: the `auth` of the `httpx2.AsyncClient` passed to `streamable_http_client`). One instance serves one end user: a minted token for another signing key, environment, `sub`, anchors or narrowing claims, or with a narrowing claim that is not a list of strings, is refused and not sent.
- **Tenant signing keys and limits** on both Management clients: `list_tenant_signing_keys`, `create_tenant_signing_key`, `get_tenant_signing_key`, `update_tenant_signing_key`, `delete_tenant_signing_key`, `add_tenant_token_revocation`, `get_tenant_limits`, `update_tenant_limits`. `repr()` of `TenantSigningKeyCreated` leaves out `private_key`, and a response that fails to parse, including one that is not JSON, not UTF-8 or not an object, does not carry it in the `ValidationError` (`str()`, `errors()` or `json()`). `not_before` takes `"now"`, a timezone-aware `datetime` (with an offset in whole minutes) or an ISO 8601 date and time with a UTC offset (a calendar date, `T` or a space, then the time), and a revocation's `before` the latter two; any other value, including a date, time or offset that does not exist, raises `ValueError` before sending. `max_ttl_seconds`, `max_anchors` and each limit must be an integer (or `None` for a limit); anything else raises `ValueError` before sending. A private key that cannot be read raises `ValueError` that quotes none of it.
- **Guardrails** on both Management clients: `get_guardrails_policy`, `update_guardrails_policy` (`GuardrailsPolicyBody` refuses unknown fields; only set fields are sent), `list_held_revisions`, `release_held_revision`, `reject_held_revision`, `reject_held_revisions`, `rescreen_held_revisions`, `get_guardrails_usage`, `list_guardrails_review_queue`, `get_revision_guardrails`, `mark_resource_reviewed` and `get_guardrails_catalog`, with typed models.
- `ResourceSummary.guardrails_summary` and `RevisionSummary.guardrails_summary` read the `guardrails` dict as typed models. `guardrails` itself is unchanged. The boolean and list fields of a summary (`untrusted`, `needs_review`, `held`, `untrusted_fields`, and a revision's `tainted_paths` and `reasons`) are required: a summary without one, or with `null` or a wrong type, raises `ValidationError` instead of reading as trusted.
- **Trust metadata on Flux reads:** `get_record_trust` (`_sys.trust` as `RecordTrust`), `get_file_trust` (a files record's `data.trust` as `FileContentTrust`, whatever the collection names its file block) and `get_untrusted_fields`. Every field the server sends is required: trust metadata that is missing one, or is otherwise malformed, raises `MalformedTrustMetadata`. An unrecognised version, source, provenance or verdict (or file processing) taints every field of `data`. A files record is known by a file trust object with source `end_user_upload` or by its file block (`file` with `processing`, whatever its `uuid`, another key with `uuid`, `processing` and `tainted_paths`, or an object with `processing` whose `uuid` is `data.trust.upload`); its `upload` must be the `uuid` of a file block in the record, its `processing` `agent_ready` exactly when that block's is, its boxes four ordered page fractions, and a flag's scope `line`, `page` or `region`. `_sys.trust` carries `verdict` and `reasons` together or neither (never `null`), a verdict when `screened` is true, and one writer per tainted path (sources only for tainted paths), and lists no paths when its `provenance` is `unknown`; an unknown verdict is not recognised. A file block's `uuid` binds `upload` only as a non-empty string.
- `provenance` on `FluxClient.create_resource` and `update_resource` declares untrusted fields for the collection's guardrails.
- `APIInfo.trust_delivery`.

### Fixed

- A response body that is not valid UTF-8 is returned as text, as a body that is not JSON is, instead of raising `UnicodeDecodeError`.

## [0.10.0] - 2026-11-17

### Added

- **Outbound webhooks** on `ManagementClient` and `AsyncManagementClient`, with typed responses:
  - Endpoints: `list_webhook_endpoints` (items carry `stats_24h`), `create_webhook_endpoint`, `get_webhook_endpoint`, `update_webhook_endpoint`, `delete_webhook_endpoint`, `list_webhook_endpoint_deliveries`.
  - Signing secrets: `get_webhook_endpoint_secret`, `rotate_webhook_endpoint_secret`.
  - Test and recovery: `send_webhook_test_event`, `recover_webhook_deliveries`.
  - Event log: `list_webhook_events`, `get_webhook_event`, `list_webhook_event_attempts`, `redeliver_webhook_event`, and `list_webhook_event_types` for the catalogue with JSON Schemas.
- `WebhookEndpointNotFound` (404 `webhook_endpoint_not_found`), `WebhookEventNotFound` (404 `webhook_event_not_found`), `WebhookEndpointLimitExceeded` (409 `limit_exceeded`), `WebhookEndpointNotActive` (409 `endpoint_not_active`, with `reason` and `skipped` for a redelivery) and `WebhookEndpointNotSubscribed` (409 `endpoint_not_subscribed`, with `skipped` for a redelivery), subclasses of `FoxnoseAPIError`.
- `repr()` of the secret models leaves out the signing secret, and so does a response that fails to parse. The SDK does not verify signatures: deliveries follow Standard Webhooks, so use a Standard Webhooks library.

## [0.9.0] - 2026-11-17

### Added

- **FoxNose Files** on `ManagementClient` and `AsyncManagementClient`, with typed responses:
  - Upload links: `list_upload_links`, `create_upload_link`, `get_upload_link`, `revoke_upload_link`.
  - A record's file: `get_file_analysis`, `approve_file`, `reject_file`, `reanalyze_file`.
  - Short-lived download links: `get_file_original`, `get_file_safe_copy`, `get_file_page`, and `get_file_page_detail` for one page's image, withheld regions, tables and text.
  - Collection and environment: `list_file_tombstones`, `get_files_policy`, `update_files_policy`, `list_file_review_queue`.
- **File uploads** on `FluxClient` and `AsyncFluxClient`: `create_upload_signature` and `get_upload_status`, with `UploadSignature` and `UploadStatus` models. `repr()` of an `UploadSignature` leaves out its credentials.
- `patch_organization`, `patch_collection` and `patch_component` on both Management clients write only the fields they are given.
- `get_my_permissions` on both Management clients reads what the caller may do in the environment, with `MyPermissions`, `ContentTypeAccess` and `EnvironmentAccess` models.
- `RevisionSummary.schema_version_number` and `RevisionSummary.file`.
- `ResourceSummary` carries `name_is_auto` and `file`, and on a record of a files collection `owner`, `status`, `progress`, `analysis_state`, `thumbnail_url`, `file_info`, `verdict` and `verdict_reasons`.
- `FileFinding.text_evidence` parses the text a `hidden_text` or `low_legibility_text` finding holds, with `FileTextEvidence.parts` for the text of each zone.
- `OrganizationSummary.is_verified` and `verification_method`.
- `FilesQuotaExceeded` (HTTP 402 `files_quota_exceeded`), a subclass of `FoxnoseAPIError`, with `axis`, `reason`, `used_units`, `included_units`, `cap_usd`, `window_resets_at`, `upgrade_url` and `raise_cap_url`.
- `FilesQuotaUnavailable` (HTTP 503 `files_quota_unavailable`) with `retry_after`.
- `FileDownloadOptions.origin` (`FileOrigin`): where a record's file came from.
- `ResourceSummary.guardrails` and `RevisionSummary.guardrails`: the trust summary where the API computes one.
- `repr()` of the Files models leaves out credentials, signed URLs, a file's own text and an uploader's personal data.

### Changed

- `RevisionSummary.schema_version` is `str | None`: it is `None` when the schema version is gone.

## [0.8.1] - 2026-09-09

### Fixed

- `data_validation_error` (HTTP 422) now raises `ContentValidationFailed` instead of a bare `FoxnoseAPIError`. This is the code a Flux resource write returns for a schema violation, so the most common way to hit one was not caught by `except ContentValidationFailed`, and callers had to match on `status_code == 422` instead. The `errors` list and `errors_truncated` flag are populated from the same detail payload as `content_validation_failed`, and `error_code` still reports what the server sent.

## [0.8.0] - 2026-08-10

### Added

- **`truncate_text` query parameter on Flux search.** `FluxClient.search()` /
  `AsyncFluxClient.search()` now accept a keyword-only `params` mapping,
  forwarded to the query string (the transport already supported this; it
  was not plumbed through `search()`). Combined with the existing
  passthrough on `list_resources()`, both List Resources and Search now
  support `truncate_text` — an integer ≥ 1 that caps every `text`-typed
  field in the response and is ignored when `raw=true`. The response marks
  truncated fields under `_sys.truncated` (each entry has `field`, `locale`
  — `null` for non-localized fields — and `original_length`); fields within
  the limit get no entry. There is no client-side validation: an invalid
  value (non-integer or < 1) surfaces as a server `422 validation_error`.
- **`query_params` on the four search wrappers** — `vector_search()`,
  `vector_field_search()`, `hybrid_search()`, `boosted_search()` (sync and
  async) — forwarded to the query string, so `truncate_text` (or any other
  query parameter) can be combined with the typed search helpers. Named
  `query_params` rather than `params` deliberately: `params` was already a
  meaningful key inside `**extra_body` (forwarded to the JSON body), and an
  explicit `params` keyword would have silently rerouted it to the query
  string for any existing caller passing `params={...}` as a search-body
  field. `_merge_extra` now raises if handed `truncate_text` as a body
  field, naming `query_params` as the correct place for it.
- **Cross-parent (flat) read addressing** for strict-reference collections.
  `add_api_collection` / `update_api_collection` (and the deprecated
  `add_api_folder` / `update_api_folder` aliases), sync and async, accept
  `unscoped_levels: list[int]` and `unscoped_ancestors: list[str]` to expose
  additional read-only addresses that drop (fully-flat, `level == 0`) or
  partially drop (`level >= 1`, retaining the root-most ancestor keys) the
  ancestor chain of a nested collection path. The API requires the two to be
  sent together — not enforced client-side, since the server owns that rule
  and may relax it.
  - `APIFolderSummary` (aliased `APICollectionSummary`) gains
    `unscoped_levels`, `unscoped_ancestors`, `expose_owner` (all default to
    an empty/false value if the server omits them) and `flat_route` /
    `flat_routes` (both optional *and* nullable — observed `null` on
    connections with no key-bearing ancestor). New `FlatRoute` model for
    each entry of `flat_routes`; new `FlatRouteSummary` model for the
    singular `flat_route`, which is undocumented and mirrors whichever
    route is currently enabled — no behavior is built on it.
  - `APIFolderSummary` and both new route models now set
    `model_config = ConfigDict(extra="allow")`, so unrecognized fields
    (present or future) are preserved instead of silently dropped.
  - List, Get Resource, and Schema already worked against these addresses
    (the collection path is an opaque, slash-trimmed string); this release
    only adds typed support for the connection object and for configuring
    the addresses.
  - Cross-parent writes are out of scope: `FluxClient` has no create/update
    method that takes a folder path other than the ones already documented,
    and the server rejects writes on flat paths regardless.
  - Not addressed by this release, and not planned to be worked around in
    the SDK: `flat_routes[].read_methods` reports `["get_one", "get_many"]`
    at level 0 even though the docs describe Get Resource as available only
    at `level >= 1`, and `read_methods` never includes `search` at any
    level despite the docs listing Search as available on flat addresses.
    Both are raised with the API team; `read_methods` is typed as sent.

- **Flux API key bearer tokens.** An opaque `fxk_` credential bound to a Flux
  API key, for hosted MCP connectors that accept only a token value and send it
  as `Authorization: Bearer <token>` — the Claude API's `mcp_servers` among
  them. Those clients cannot choose a scheme, so `Simple` and `Secure` are
  unreachable from them and every authentication-required Flux API was out of
  reach, taking MCP writes with it.
  - `ManagementClient.issue_flux_api_key_bearer_token(key)` (and the async
    twin) — issues or replaces the token and returns the plaintext. **Returned
    only here, and only once**: the service stores a hash, so a lost token is
    re-issued, not recovered.
  - `ManagementClient.revoke_flux_api_key_bearer_token(key)` (and the async
    twin) — revokes it. The key, its role and its `Simple`/`Secure` credentials
    are untouched, which is equally true of a re-issue: that is what makes this
    a way to cut off a connector without recreating a key.
  - `FluxAPIKeyBearerToken` model for the one-time response.
  - `FluxAPIKeySummary` gains optional `bearer_token_prefix` and
    `bearer_token_issued_at`. Optional so the model still validates against a
    server predating the feature; the prefix is the first 12 characters —
    enough to recognise a token in a config file, never enough to use one.

  Requires a server with bearer-token support; against an older one the two new
  methods return 404.

### Fixed

- The default `DEFAULT_USER_AGENT` was pinned to `foxnose-sdk/0.1.0`
  regardless of the installed version. The version now lives in a single
  `_version.py` module imported by both `foxnose_sdk/__init__.py` (so
  `foxnose_sdk.__version__` keeps working) and `config.py` (so the
  User-Agent reports the real version), avoiding the circular import that
  motivated the stale constant in the first place.

## [0.7.1] - 2026-07-24

### Added

- `APIInfo` now types three previously-undocumented fields on the Management API
  "API" object, with defaults for forward/backward compatibility with older
  servers:
  - `mcp_enabled: bool` — whether the MCP endpoint is exposed (default `True`)
  - `router_introspection_enabled: bool` — whether router introspection is
    exposed (default `True`)
  - `cors_origins: list[str]` — allowed browser origins for cross-origin reads
    (empty = off, `["*"]` = any origin); server-validated and normalized. Covers
    public read traffic only — writes still require a key.
  Setting these via `create_api` / `update_api` already worked (the payload is
  passed through); this only adds the typed fields on the response model.

## [0.7.0] - 2026-07-22

### Added

- **Flux write methods** on `FluxClient` and `AsyncFluxClient`:
  - `create_resource(folder_path, data, *, key=None)` — create and immediately publish a resource; optional `key` is an external deduplication identifier. Returns `resource_key`, `revision_key`, `write_units`, `published`.
  - `update_resource(folder_path, resource_key, data)` — full-document replace that publishes a new revision.
  - Both work with nested collection paths (e.g. `users/usr_1/memories`), require a write-capable key, and are never retried automatically.
- **Typed write exceptions** in `foxnose_sdk.errors`, all subclasses of `FoxnoseAPIError`:
  - `CollectionNotWritable` (HTTP 403 `collection_not_writable`)
  - `ExternalIdConflict` (HTTP 409 `external_id_conflict`)
  - `ContentValidationFailed` (HTTP 422 `content_validation_failed`) — attrs `errors` (each with a `json_path`) and `errors_truncated`
  - `UpstreamError` (HTTP 502 `upstream_error`) — a write whose outcome is unknown; verify with a GET before retrying
- All four are exported from the package root and caught by `except FoxnoseAPIError`.

### Changed

- `UsageBreakdown` now exposes `projects`, `resources`, and `users`.

## [0.6.0] - 2026-07-16

### Added

- **Typed billing exceptions** in `foxnose_sdk.errors`, all subclasses of `FoxnoseAPIError`:
  - `SpendCapExceeded` (HTTP 402 `spend_cap_reached`) — attrs `cap_usd`, `cycle_resets_at`, `raise_cap_url`
  - `PlanExhausted` (HTTP 402 `plan_exhausted`) — attrs `axis`, `window_resets_at`, `upgrade_url`
  - `PlanLimitExceeded` (HTTP 403 `plan_limit_exceeded`) — attrs `entity`, `limit`, `current`, `upgrade_url`
  - `RateLimitExceeded` (HTTP 429 `rate_limited`) — attr `retry_after` (from the `Retry-After` header)
- All four are exported from the package root and caught by `except FoxnoseAPIError`.
- **Components on Collections** — `NestedFieldMeta` helper for building nested-field `meta` (`component`, `component_version`, `auto_update`), and `sync_collection_component()` on `ManagementClient` / `AsyncManagementClient` to advance pinned nested fields to a target Component version. New models `SyncComponentResponse`, `SyncComponentSkippedItem`, and `ComponentSyncConflictDetail`.

### Changed

- **Renamed Folder → Collection across the Management API surface.** New `*_collection*` methods (`list_collections`, `create_collection`, `list_collection_versions`, `list_collection_fields`, etc.) and models (`CollectionSummary`, `CollectionList`, `APICollectionSummary`, `APICollectionList`) are the preferred names. The old `*_folder*` methods and `FolderSummary` / `FolderList` remain as deprecated aliases that emit a one-shot `DeprecationWarning` on first use and will be removed in 1.0.

### Removed

- Composite folder support.

### Fixed

- `RolePermission.all_objects` is now optional (`bool | None`), so permissions for non-object-based content types — which the API returns with `all_objects: null` — parse without error.
- Corrected the `roles_and_permissions` example and the docs to the real permission wire-shape (`content_type` + `actions` list, with `all_objects` only on object-based content types), the renamed content-type keys (`collection-structure` / `collection-items` in place of `folder-*`), and the real API-key create shape (`description` + a single `role`).

## [0.5.0] - 2026-03-19

### Added

- **Vector search models** in `foxnose_sdk.flux.models`:
  - `SearchMode` enum (`text`, `vector`, `vector_boosted`, `hybrid`)
  - `VectorSearch` — auto-generated embedding search configuration
  - `VectorFieldSearch` — custom pre-computed embedding search configuration
  - `VectorBoostConfig` — boost configuration for `vector_boosted` mode
  - `HybridConfig` — weight configuration for `hybrid` mode
  - `SearchRequest` — typed search payload with cross-field validation
- **Convenience methods** on `FluxClient` and `AsyncFluxClient`:
  - `vector_search()` — semantic search with auto-generated embeddings
  - `vector_field_search()` — search with custom embedding vectors
  - `hybrid_search()` — blended text + vector search
  - `boosted_search()` — keyword search boosted by vector similarity
- **Vector Search documentation** — dedicated guide covering all search modes
- All convenience methods support `offset` and `**extra_body` pass-through for additional API parameters (`where`, `sort`, etc.)

### Fixed

- `examples/flux_client.py` search example now uses correct API keys (`find_text` and `results`)

## [0.4.2] - 2026-03-10

### Fixed

- **Secure Management/Flux signing with query parameters**:
  - `SecureKeyAuth` now signs only the URL path (without query string)
  - aligns SDK signatures with server-side verification and Management auth docs
  - prevents `401 authentication_failed` / `Invalid signature` on requests with query params

## [0.4.1] - 2026-03-05

### Fixed

- **Flux role permission objects handling** in Management clients:
  - normalize permission object list responses consistently
  - keep compatibility with paginated/object payload variants
  - align role-scoped flux permission object behavior with production contract

## [0.4.0] - 2026-02-25

### Added

- **Flux introspection methods** on sync and async clients:
  - `get_router()` calls `GET /{api_prefix}/_router`
  - `get_schema(folder_path)` calls `GET /{api_prefix}/{folder_path}/_schema`
- **API folder route description support** in Management clients:
  - `add_api_folder()` and `update_api_folder()` now accept:
    - `description_get_one`
    - `description_get_many`
    - `description_search`
    - `description_schema`
- **`APIFolderSummary` model fields** for route descriptions:
  - `description_get_one`
  - `description_get_many`
  - `description_search`
  - `description_schema`

## [0.3.0] - 2026-02-10

### Added

- **`upsert_resource()`** method on `ManagementClient` and `AsyncManagementClient` — create or update a resource by `external_id` in a single call. Uses `PUT /folders/:folder/resources/?external_id=<value>`.
- **`batch_upsert_resources()`** method on `ManagementClient` and `AsyncManagementClient` — upsert multiple resources concurrently with configurable `max_concurrency`, `fail_fast` error handling mode, and optional `on_progress` callback.
- **`BatchUpsertItem`**, **`BatchItemError`**, **`BatchUpsertResult`** models for batch upsert input/output.
- **`external_id`** optional parameter on `create_resource()` — assign an external identifier when creating a resource via `POST`.
- **`external_id`** field on `ResourceSummary` model — populated in API responses for resources that have an external identifier.

## [0.2.0] - 2026-01-26

### Added

- **Model objects as identifiers** — Management client methods now accept either string keys or corresponding model objects (e.g. `FolderSummary`, `ResourceSummary`) wherever a `*_key` parameter is used. This eliminates the need to manually extract `.key` from objects returned by the API.
- `_resolve_key()` helper function for extracting string keys from model objects.
- 13 type aliases for method parameters: `FolderRef`, `ResourceRef`, `RevisionRef`, `ComponentRef`, `SchemaVersionRef`, `OrgRef`, `ProjectRef`, `EnvironmentRef`, `ManagementRoleRef`, `FluxRoleRef`, `ManagementAPIKeyRef`, `FluxAPIKeyRef`, `APIRef`.

## [0.1.0] - 2026-01-14

### Added

- Initial release of the FoxNose Python SDK
- `ManagementClient` for administrative operations
- `AsyncManagementClient` for async administrative operations
- `FluxClient` for content delivery
- `AsyncFluxClient` for async content delivery
- JWT authentication with automatic token refresh
- API key authentication for Flux API
- Comprehensive type hints and Pydantic models
- Automatic retry with exponential backoff
- Full support for all Management API endpoints:
    - Organizations
    - Projects
    - Environments
    - Folders
    - Resources
    - Revisions
    - Schema versions and fields
    - Components
    - Locales
    - Management roles and permissions
    - Flux roles and permissions
    - Management API keys
    - Flux API keys

### Documentation

- Getting started guide
- Authentication guide
- Management Client reference
- Flux Client reference
- Error handling guide
- Code examples

[Unreleased]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.4.2...v0.5.0
[0.4.2]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/FoxNoseTech/foxnose-python/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/FoxNoseTech/foxnose-python/releases/tag/v0.1.0
