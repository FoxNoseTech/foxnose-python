"""Tenant tokens: sign ``fxt_`` tokens for one end user and keep them fresh.

Your backend holds the private key of a tenant signing key and signs one token per
end user and session. FoxNose stores only the public key. A token reaches only the
records under the owner records it names (its anchors) and the shared collections its
signing key allows, and reads, creates, updates and uploads there as far as the
signing key's actions allow.

Example::

    from foxnose_sdk import FluxClient, TenantTokenAuth, sign_tenant_token

    def mint() -> str:
        return sign_tenant_token(
            PRIVATE_KEY,
            kid="tsk_Q7m2xPz9aLwK",
            environment_key="7c9h4pwu",
            sub="user-4821",
            anchors=[("a8Lq3vNm2xKp", "cust-4821")],
        )

    client = FluxClient(
        base_url="https://7c9h4pwu.fxns.io",
        api_prefix="support",
        auth=TenantTokenAuth(mint),
    )
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import secrets
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Union

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from .auth.base import RequestData

__all__ = [
    "TOKEN_PREFIX",
    "TenantSigningKeyPair",
    "TenantTokenAuth",
    "generate_tenant_signing_key",
    "sign_tenant_token",
]

TOKEN_PREFIX = "fxt_"
MAX_TOKEN_BYTES = 4096
MAX_TTL_SECONDS = 86400
MAX_ANCHORS = 10
_SUB_MAX = 128
_ANCHOR_RECORD_MAX = 64

_KID_RE = re.compile(r"tsk_[A-Za-z0-9]{12}", re.ASCII)
_JTI_RE = re.compile(r"[A-Za-z0-9_-]{16,64}", re.ASCII)
_HTTP_TOKEN = r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
_SCHEME_RE = re.compile(_HTTP_TOKEN)
_PARAM_RE = re.compile(
    rf'({_HTTP_TOKEN})[ \t]*=[ \t]*(?:"((?:[^"\\]|\\.)*)"|({_HTTP_TOKEN}))'
)

PrivateKeyInput = Union[str, bytes, ec.EllipticCurvePrivateKey]


@dataclass(frozen=True)
class TenantSigningKeyPair:
    """A P-256 key pair made locally for a tenant signing key.

    Register ``public_key`` with ``create_tenant_signing_key(public_key=...)`` and keep
    ``private_key`` on your backend: it never has to leave it.

    Attributes:
        private_key: Base64 PKCS#8 DER. Left out of ``repr()``.
        public_key: Base64 SPKI DER.
    """

    private_key: str = field(repr=False)
    public_key: str


def generate_tenant_signing_key() -> TenantSigningKeyPair:
    """Make a P-256 key pair for a tenant signing key."""
    key = ec.generate_private_key(ec.SECP256R1())
    private_der = key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return TenantSigningKeyPair(
        private_key=base64.b64encode(private_der).decode("ascii"),
        public_key=base64.b64encode(public_der).decode("ascii"),
    )


def _load_private_key(private_key: PrivateKeyInput) -> ec.EllipticCurvePrivateKey:
    if isinstance(private_key, ec.EllipticCurvePrivateKey):
        key: Any = private_key
    else:
        if not isinstance(private_key, (str, bytes)):
            raise TypeError(
                "private_key must be a string, bytes or a private key object"
            )
        key = None
        try:
            raw = (
                private_key.encode("ascii")
                if isinstance(private_key, str)
                else private_key
            )
            if raw.lstrip().startswith(b"-----BEGIN"):
                key = serialization.load_pem_private_key(raw, password=None)
            else:
                try:
                    der = base64.b64decode(raw, validate=True)
                except (binascii.Error, ValueError):
                    der = raw
                key = serialization.load_der_private_key(der, password=None)
        except (ValueError, TypeError, UnicodeError):
            pass
        if key is None:
            # Raised outside the ``except``: the error quotes nothing of the key,
            # and carries no context or cause that could (a UnicodeEncodeError
            # holds the whole string).
            raise ValueError(
                "private_key is not a P-256 private key in PEM, PKCS#8 DER "
                "or base64 PKCS#8 DER form"
            )
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
        key.curve, ec.SECP256R1
    ):
        raise ValueError("private_key must be a P-256 (secp256r1) private key")
    return key


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _json(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _is_int(value: Any) -> bool:
    return type(value) is int


def _string_list(name: str, value: Sequence[str]) -> list[str]:
    if isinstance(value, (str, bytes)) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{name} must be a sequence of strings")
    return list(value)


def _anchor_claim(anchors: Sequence[Any]) -> list[dict[str, str]]:
    if isinstance(anchors, (str, bytes)):
        raise ValueError(
            "anchors must be a sequence of (collection_key, record_key) pairs"
        )
    items = list(anchors)
    if not 1 <= len(items) <= MAX_ANCHORS:
        raise ValueError(f"anchors must hold 1 to {MAX_ANCHORS} entries")
    claim: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        if isinstance(item, Mapping):
            pair = (
                item.get("c", item.get("collection")),
                item.get("r", item.get("record")),
            )
        else:
            try:
                collection, record = item
            except (TypeError, ValueError):
                raise ValueError(
                    "each anchor must be a (collection_key, record_key) pair"
                ) from None
            pair = (collection, record)
        collection, record = pair
        if not isinstance(collection, str) or not collection:
            raise ValueError("an anchor's collection key must be a non-empty string")
        if not isinstance(record, str) or not 1 <= len(record) <= _ANCHOR_RECORD_MAX:
            raise ValueError(
                f"an anchor's record key must be a string of 1 to {_ANCHOR_RECORD_MAX} characters"
            )
        if (collection, record) in seen:
            raise ValueError("anchors must not repeat")
        seen.add((collection, record))
        claim.append({"c": collection, "r": record})
    return claim


def sign_tenant_token(
    private_key: PrivateKeyInput,
    *,
    kid: str,
    environment_key: str,
    sub: str,
    anchors: Sequence[Any],
    ttl: int = 900,
    apis: Mapping[str, Sequence[str]] | None = None,
    collections: Sequence[str] | None = None,
    shared_read: Sequence[str] | None = None,
    not_before: int | None = None,
    jti: str | None = None,
    now: int | None = None,
) -> str:
    """Sign a tenant token for one end user.

    The checks here are the ones every token must pass. The signing key's own limits
    (``max_ttl_seconds``, ``max_anchors``, its owner collections and ceilings) are
    checked by Flux, which answers a token that fails them with ``401``.

    Args:
        private_key: The signing key's private key: base64 PKCS#8 DER (what
            ``create_tenant_signing_key(generate=True)`` returns), PEM, DER bytes, or a
            ``cryptography`` P-256 private key.
        kid: The signing key id, ``tsk_`` and 12 characters.
        environment_key: Key of the environment; the token's ``aud`` is
            ``flux:<environment_key>``.
        sub: Your id for the end user, 1 to 128 printable characters.
        anchors: The owner records the token reads under, as
            ``(collection_key, record_key)`` pairs (or ``{"c", "r"}`` mappings), 1 to 10.
            Use each collection's ``key``, not its alias.
        ttl: Lifetime in seconds, 1 to 86400, and at most the key's
            ``max_ttl_seconds`` (900 by default).
        apis: Narrows the key's ``apis``, such as ``{"support": ["read"]}``.
        collections: Narrows the key's ``collections`` (claim ``col``).
        shared_read: Narrows the key's ``shared_read`` (claim ``shr``).
        not_before: Not valid before this time, in seconds since the epoch (claim ``nbf``).
        jti: A unique id for the token, 16 to 64 characters of ``A-Z a-z 0-9 - _``.
            A random one by default.
        now: Issue time in seconds since the epoch; the current time by default.

    Returns:
        The token, ``fxt_`` followed by a compact JWS. Send it as
        ``Authorization: Bearer <token>``.

    Raises:
        ValueError: An argument breaks a rule every token must follow. The message
            never contains the key.
    """
    if not isinstance(kid, str) or not _KID_RE.fullmatch(kid):
        raise ValueError("kid must be 'tsk_' followed by 12 letters or digits")
    if not isinstance(environment_key, str) or not environment_key:
        raise ValueError("environment_key must be a non-empty string")
    if (
        not isinstance(sub, str)
        or not 1 <= len(sub) <= _SUB_MAX
        or not sub.isprintable()
    ):
        raise ValueError(f"sub must be 1 to {_SUB_MAX} printable characters")
    if not _is_int(ttl) or not 1 <= ttl <= MAX_TTL_SECONDS:
        raise ValueError(f"ttl must be an integer from 1 to {MAX_TTL_SECONDS}")
    if jti is None:
        jti = secrets.token_urlsafe(24)
    if not isinstance(jti, str) or not _JTI_RE.fullmatch(jti):
        raise ValueError("jti must be 16 to 64 characters of A-Z a-z 0-9 - _")
    iat = int(time.time()) if now is None else now
    if not _is_int(iat):
        raise ValueError("now must be an integer number of seconds")
    exp = iat + ttl

    claims: dict[str, Any] = {
        "aud": f"flux:{environment_key}",
        "sub": sub,
        "anc": _anchor_claim(anchors),
        "iat": iat,
        "exp": exp,
        "jti": jti,
    }
    if not_before is not None:
        if not _is_int(not_before) or not_before >= exp:
            raise ValueError("not_before must be an integer before the token's expiry")
        claims["nbf"] = not_before
    if apis is not None:
        if not isinstance(apis, Mapping):
            raise ValueError("apis must map an API prefix to a list of actions")
        claims["apis"] = {}
        for prefix, actions in apis.items():
            if not isinstance(prefix, str):
                raise ValueError("apis must map an API prefix to a list of actions")
            claims["apis"][prefix] = _string_list("each apis entry", actions)
    if collections is not None:
        claims["col"] = _string_list("collections", collections)
    if shared_read is not None:
        claims["shr"] = _string_list("shared_read", shared_read)

    key = _load_private_key(private_key)
    header = {"alg": "ES256", "typ": "fxt+jwt", "kid": kid}
    signing_input = f"{_b64url(_json(header))}.{_b64url(_json(claims))}".encode("ascii")
    der = key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    token = f"{TOKEN_PREFIX}{signing_input.decode('ascii')}.{_b64url(signature)}"
    if len(token.encode("utf-8")) > MAX_TOKEN_BYTES:
        raise ValueError(
            f"the token is longer than {MAX_TOKEN_BYTES} bytes; use fewer or shorter claims"
        )
    return token


def _decode_segment(segment: str) -> Any:
    return json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))


@dataclass(frozen=True)
class _MintedToken:
    token: str
    expires_at: int
    scope: str


def _not_a_token(detail: str) -> ValueError:
    return ValueError(f"mint must return a tenant token (fxt_...): {detail}")


_ABSENT: Any = object()


def _sorted_strings(value: Any, name: str) -> list[str] | None:
    """A narrowing claim's values, sorted and unique; ``None`` when the claim is absent.

    A claim that is present must be a list of strings: an explicit ``null`` is refused.
    """
    if value is _ABSENT:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _not_a_token(f"{name} is not a list of strings")
    return sorted(set(value))


def _inspect_minted(token: str) -> _MintedToken:
    """Read a minted token's expiry and scope, without verifying it (it is ours).

    The scope is canonical: the same end user, anchors and narrowing claims give the
    same scope whatever their order.
    """
    if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX):
        raise _not_a_token("no fxt_ prefix")
    try:
        header_seg, payload_seg, _ = token[len(TOKEN_PREFIX) :].split(".")
        header = _decode_segment(header_seg)
        claims = _decode_segment(payload_seg)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise _not_a_token("it cannot be decoded") from None
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise _not_a_token("its header or claims are not objects")
    for name, value in (
        ("kid", header.get("kid")),
        ("aud", claims.get("aud")),
        ("sub", claims.get("sub")),
    ):
        if not isinstance(value, str):
            raise _not_a_token(f"{name} is not a string")
    exp = claims.get("exp")
    if not _is_int(exp):
        raise _not_a_token("exp is not an integer")
    anchors = claims.get("anc")
    if not isinstance(anchors, list) or not all(
        isinstance(a, dict)
        and set(a) == {"c", "r"}
        and isinstance(a["c"], str)
        and isinstance(a["r"], str)
        for a in anchors
    ):
        raise _not_a_token("anc is not a list of {c, r} strings")
    apis = claims.get("apis", _ABSENT)
    if apis is _ABSENT:
        apis = None
    else:
        if not isinstance(apis, dict):
            raise _not_a_token("apis is not an object")
        apis = {
            prefix: _sorted_strings(actions, "an apis entry")
            for prefix, actions in sorted(apis.items())
        }
    scope = json.dumps(
        {
            "kid": header["kid"],
            "aud": claims["aud"],
            "sub": claims["sub"],
            "anc": sorted({f"{a['c']}\u0000{a['r']}" for a in anchors}),
            "apis": apis,
            "col": _sorted_strings(claims.get("col", _ABSENT), "col"),
            "shr": _sorted_strings(claims.get("shr", _ABSENT), "shr"),
        },
        sort_keys=True,
    )
    return _MintedToken(token=token, expires_at=exp, scope=scope)


def _bearer_errors(www_authenticate: str) -> list[str]:
    """The ``error`` parameters of the ``Bearer`` challenges in a header."""
    errors: list[str] = []
    scheme: str | None = None
    i, n = 0, len(www_authenticate)
    while i < n:
        if www_authenticate[i] in " \t,":
            i += 1
            continue
        param = _PARAM_RE.match(www_authenticate, i)
        if param and scheme is not None:
            name = param.group(1).lower()
            value = param.group(2) if param.group(2) is not None else param.group(3)
            if scheme == "bearer" and name == "error":
                errors.append(re.sub(r"\\(.)", r"\1", value))
            i = param.end()
            continue
        word = _SCHEME_RE.match(www_authenticate, i)
        if word:
            scheme = word.group().lower()
            i = word.end()
            continue
        i += 1
    return errors


def is_invalid_token_challenge(status_code: int, www_authenticate: str | None) -> bool:
    """Whether a response refuses a Bearer token as ``invalid_token``."""
    if status_code != 401 or not www_authenticate:
        return False
    return "invalid_token" in _bearer_errors(www_authenticate)


class TenantTokenAuth(httpx.Auth):
    """Sends a tenant token and mints a new one before it expires.

    It works in three places:

    - as the ``auth`` of :class:`~foxnose_sdk.flux.FluxClient` and
      :class:`~foxnose_sdk.flux.AsyncFluxClient`;
    - as an ``httpx.Auth``, for example ``streamablehttp_client(url, auth=...)``
      of the ``mcp`` package before 2.0;
    - as a plain callable that sets the header, for HTTP clients that take one, such
      as ``create_mcp_http_client(auth=...)`` of ``mcp`` 2.x.

    A ``401`` whose ``WWW-Authenticate`` carries a ``Bearer`` challenge with
    ``error="invalid_token"`` makes it mint a new token and send the request once
    more (not in the plain-callable form). Flux checks a token before it processes
    the request, so a refused write was not applied and is sent again too.

    One instance serves one end user: every token ``mint`` returns must name the same
    signing key, environment, ``sub``, anchors and narrowing claims as the first one,
    or it is refused with ``ValueError`` and not sent. Make one instance (and one
    client) per end user, and do not let ``mint`` pick the user from global or
    request-local state. Flux also ties an MCP session to that scope; a new ``jti``
    keeps the session.

    ``mint`` runs under a lock, so threads using the same instance wait for one mint
    instead of each minting; keep it fast (local signing is), and do not let it use
    this instance.

    Args:
        mint: Returns a new token, such as a call to :func:`sign_tenant_token`.
        refresh_before: Seconds before ``exp`` at which a new token is minted.
        clock: Returns the current time in seconds; for tests.
    """

    # The body is read up front so the request can be sent a second time.
    requires_request_body = True

    def __init__(
        self,
        mint: Callable[[], str],
        *,
        refresh_before: int = 60,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not callable(mint):
            raise TypeError("mint must be a callable that returns a token")
        if not _is_int(refresh_before) or refresh_before < 0:
            raise ValueError("refresh_before must be a non-negative integer")
        self._mint = mint
        self._refresh_before = refresh_before
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._current: _MintedToken | None = None
        self._scope: str | None = None

    def __repr__(self) -> str:
        return f"TenantTokenAuth(refresh_before={self._refresh_before})"

    def token(self) -> str:
        """The current token, minted again when it is close to expiry."""
        with self._lock:
            current = self._current
            if (
                current is None
                or self._clock() >= current.expires_at - self._refresh_before
            ):
                minted = _inspect_minted(self._mint())
                if self._scope is None:
                    self._scope = minted.scope
                elif minted.scope != self._scope:
                    raise ValueError(
                        "mint returned a token for another scope (signing key, "
                        "environment, sub, anchors or narrowing claims); use one "
                        "TenantTokenAuth per end user"
                    )
                self._current = current = minted
            return current.token

    def invalidate(self, token: str | None = None) -> None:
        """Mint a new token on the next request.

        Args:
            token: Only if the cached token is still this one. A refusal of an older
                token then leaves a newer one in place.
        """
        with self._lock:
            if token is None or (self._current and self._current.token == token):
                self._current = None

    def _header(self) -> str:
        return f"Bearer {self.token()}"

    # foxnose_sdk AuthStrategy ------------------------------------------------

    def build_headers(self, request: RequestData) -> Mapping[str, str]:
        return {"Authorization": self._header()}

    def refresh_after_unauthorized(self, response: httpx.Response) -> bool:
        """Called on a ``401``: True means send the request once more.

        Only a ``Bearer`` ``invalid_token`` refusal of a tenant token counts. The
        cached token is dropped only if it is the one the request carried.
        """
        if not is_invalid_token_challenge(
            response.status_code, response.headers.get("WWW-Authenticate")
        ):
            return False
        sent = response.request.headers.get("Authorization", "")
        prefix = f"Bearer {TOKEN_PREFIX}"
        if not sent.startswith(prefix):
            return False
        self.invalidate(sent[len("Bearer ") :])
        return True

    # httpx.Auth ---------------------------------------------------------------

    def auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Authorization"] = self._header()
        response = yield request
        if self.refresh_after_unauthorized(response):
            request.headers["Authorization"] = self._header()
            yield request

    # plain callable -----------------------------------------------------------

    def __call__(self, request: Any) -> Any:
        request.headers["Authorization"] = self._header()
        return request
