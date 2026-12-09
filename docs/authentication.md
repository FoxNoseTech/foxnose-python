# Authentication

The FoxNose SDK supports multiple authentication methods depending on your use case.

## JWT Authentication

JWT (JSON Web Token) authentication is used for the Management API. It provides secure access with support for token refresh.

### Static Token

For simple scripts or testing, use a static access token:

```python
from foxnose_sdk.auth import JWTAuth

auth = JWTAuth.from_static_token("YOUR_ACCESS_TOKEN")
```

!!! warning "Token Expiration"
    Static tokens will expire. For long-running applications, use refresh token support.

### With Refresh Token

For applications that run for extended periods:

```python
from foxnose_sdk.auth import JWTAuth

auth = JWTAuth(
    access_token="YOUR_ACCESS_TOKEN",
    refresh_token="YOUR_REFRESH_TOKEN",
)
```

The SDK will automatically refresh the access token when it expires.

### Custom Token Provider

For advanced scenarios, implement a custom token provider:

```python
from foxnose_sdk.auth import AuthStrategy

class CustomAuth(AuthStrategy):
    def get_headers(self) -> dict[str, str]:
        token = self._fetch_token_from_vault()
        return {"Authorization": f"Bearer {token}"}

    async def aget_headers(self) -> dict[str, str]:
        token = await self._async_fetch_token()
        return {"Authorization": f"Bearer {token}"}
```

## API Key Authentication

API key authentication is used for the Flux API. It's suitable for public-facing applications.

### Simple Key (Development)

For development and testing:

```python
from foxnose_sdk.auth import SimpleKeyAuth

auth = SimpleKeyAuth(
    public_key="YOUR_PUBLIC_KEY",
    secret_key="YOUR_SECRET_KEY",
)
```

### Secure Key (Production)

For production use with cryptographic signatures:

```python
from foxnose_sdk.auth import SecureKeyAuth

auth = SecureKeyAuth(
    public_key="YOUR_PUBLIC_KEY",
    private_key="YOUR_PRIVATE_KEY",
)
```

`SecureKeyAuth` signs with ECDSA P-256 and SHA-256. It has two signature versions, chosen with `signature_version`:

| Version | Header | Covers |
|---|---|---|
| `"v2"` | `Authorization: Secure-V2 <public>:<signature>`, `X-Fox-Date`, `X-Fox-Nonce` | Method, path, query, `Content-Type`, `If-Match`, body hash, timestamp and a single-use nonce |
| `"v1"` | `Authorization: Secure <public>:<signature>`, `Date` | Path, body hash and timestamp |

When `signature_version` is not set, `ManagementClient` and `AsyncManagementClient` use `"v2"`, and `FluxClient` and `AsyncFluxClient` use `"v1"`. Flux accepts `"v1"` only, so `FluxClient` and `AsyncFluxClient` raise `ValueError` when given `signature_version="v2"`. To keep `"v1"` on the Management API, for example against a server that does not accept `Secure-V2` yet, set it explicitly:

```python
auth = SecureKeyAuth(
    public_key="YOUR_PUBLIC_KEY",
    private_key="YOUR_PRIVATE_KEY",
    signature_version="v1",
)
```

Every attempt of a request, including each automatic retry, is signed again with a new timestamp and nonce.

API keys are typically prefixed and can be safely exposed in frontend applications (with appropriate CORS configuration).

### Creating API Keys

You can create API keys programmatically:

```python
from foxnose_sdk.management import ManagementClient
from foxnose_sdk.auth import JWTAuth

client = ManagementClient(
    base_url="https://api.foxnose.net",
    environment_key="your-environment-key",
    auth=JWTAuth.from_static_token("YOUR_ACCESS_TOKEN"),
)

# Create a Flux API key
flux_key = client.create_flux_api_key({
    "description": "Frontend Key",
    "role": "reader-role-key",
})

print(f"Key created: {flux_key.key}")
# The actual secret is only shown once upon creation
```

## Using with Clients

Pass the auth strategy when creating a client:

=== "Management Client"

    ```python
    from foxnose_sdk.management import ManagementClient
    from foxnose_sdk.auth import JWTAuth

    client = ManagementClient(
        base_url="https://api.foxnose.net",
        environment_key="your-environment-key",
        auth=JWTAuth.from_static_token("YOUR_TOKEN"),
    )
    ```

=== "Flux Client"

    ```python
    from foxnose_sdk.flux import FluxClient
    from foxnose_sdk.auth import SimpleKeyAuth

    client = FluxClient(
        base_url="https://<env_key>.fxns.io",
        api_prefix="v1",
        auth=SimpleKeyAuth("YOUR_PUBLIC_KEY", "YOUR_SECRET_KEY"),
    )
    ```

## Tenant Tokens

A tenant token lets your backend hand one end user (or the agent acting for them) access to that user's records only. Your backend signs the token with the private key of a [tenant signing key](https://foxnose.net/docs/management-api/v1/tenant-signing-keys); FoxNose stores only the public key.

### Register a signing key

Make the key pair on your side and register the public key, so the private key never leaves your backend:

```python
from foxnose_sdk import generate_tenant_signing_key

pair = generate_tenant_signing_key()
store_secret(pair.private_key)  # base64 PKCS#8 DER; repr() leaves it out

key = management.create_tenant_signing_key(
    parent_key="dw2qC5qRwxuZ",          # the parent Flux API key
    anchor_collections=["a8Lq3vNm2xKp"],  # owner collections (keys, not aliases)
    apis={"support": ["read"]},
    public_key=pair.public_key,
)
print(key.kid)  # tsk_...
```

`create_tenant_signing_key(..., generate=True)` has FoxNose generate the pair instead and returns `private_key` once; the private key then travels over the Management API connection once.

### Sign a token

```python
from foxnose_sdk import sign_tenant_token

token = sign_tenant_token(
    private_key,
    kid="tsk_Q7m2xPz9aLwK",
    environment_key="7c9h4pwu",
    sub="user-4821",                              # your id for the end user
    anchors=[("a8Lq3vNm2xKp", "cust-4821")],      # (collection key, record key)
    ttl=900,                                      # at most the key's max_ttl_seconds
)
# "fxt_..." — send as "Authorization: Bearer <token>"
```

Optional `apis`, `collections` and `shared_read` narrow what the signing key allows; `not_before` sets `nbf`. An argument that breaks a rule every token follows raises `ValueError`. The signing key's own limits are checked by Flux, which answers a token that fails them with `401`.

### Keep a token fresh

`TenantTokenAuth` sends the token, mints a new one 60 seconds before it expires, and when Flux answers `401` with `error="invalid_token"` it mints again and sends the request once more:

```python
from foxnose_sdk import FluxClient, TenantTokenAuth, sign_tenant_token

def mint_for(user_id: str, customer_key: str):
    def mint() -> str:
        return sign_tenant_token(
            private_key,
            kid="tsk_Q7m2xPz9aLwK",
            environment_key="7c9h4pwu",
            sub=user_id,
            anchors=[("a8Lq3vNm2xKp", customer_key)],
        )
    return mint

flux = FluxClient(
    base_url="https://7c9h4pwu.fxns.io",
    api_prefix="support",
    auth=TenantTokenAuth(mint_for("user-4821", "cust-4821")),
)
```

One `TenantTokenAuth` serves one end user. Every token its `mint` returns must name the same signing key, environment, `sub`, anchors and narrowing claims as the first, or it raises `ValueError` and nothing is sent. Make one instance per end user, and do not let `mint` read the user from global or request-local state.

### Use it with an MCP client

`TenantTokenAuth` is also an `httpx.Auth`, and a callable that sets the header:

=== "MCP Python SDK 1.x"

    ```python
    from mcp.client.streamable_http import streamablehttp_client

    async with streamablehttp_client(
        "https://7c9h4pwu.fxns.io/support/_mcp", auth=TenantTokenAuth(mint)
    ) as (read, write, _):
        ...
    ```

=== "MCP Python SDK 2.x"

    ```python
    import httpx2
    from mcp.client.streamable_http import streamable_http_client

    http = httpx2.AsyncClient(
        auth=TenantTokenAuth(mint), timeout=httpx2.Timeout(30, read=300)
    )
    async with http, streamable_http_client(
        "https://7c9h4pwu.fxns.io/support/_mcp", http_client=http
    ) as (read, write):
        ...
    ```

    Here the auth only sets the header: a `401` is not retried with a new token.

Flux keeps an MCP session across new tokens with the same scope.

### Revoke

```python
management.add_tenant_token_revocation(key.kid, jti="...")      # one token
management.add_tenant_token_revocation(key.kid, sub="user-4821")  # one end user's tokens
management.update_tenant_signing_key(key.kid, not_before="now")  # every older token
management.delete_tenant_signing_key(key.kid)                    # the key
```

## Environment Variables

For security, store credentials in environment variables:

```python
import os
from foxnose_sdk.auth import JWTAuth

auth = JWTAuth.from_static_token(os.environ["FOXNOSE_ACCESS_TOKEN"])
```

Or use a `.env` file with `python-dotenv`:

```python
from dotenv import load_dotenv
import os

load_dotenv()

auth = JWTAuth.from_static_token(os.environ["FOXNOSE_ACCESS_TOKEN"])
```

## Security Best Practices

1. **Never commit tokens** - Use environment variables or secret management
2. **Rotate tokens regularly** - Especially for production environments
3. **Use least privilege** - Assign only necessary permissions to API keys
4. **Monitor usage** - Check API key usage in the FoxNose dashboard
5. **Keep signing keys on your backend** - A tenant signing key's private key signs tokens for any end user under its key
