from __future__ import annotations

import base64
import copy
import datetime as dt
import hashlib
import re
import secrets
from typing import Callable, Literal, Mapping
from urllib.parse import parse_qsl, quote, unquote_to_bytes, urlparse, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from ..errors import FoxnoseAuthError
from .base import AuthStrategy, RequestData, ensure_bytes


Clock = Callable[[], dt.datetime]
NonceFactory = Callable[[], str]
SignatureVersion = Literal["v1", "v2"]

_V2_PREFIX = "FOXSIG-V2"
_NONCE_RE = re.compile(r"[A-Za-z0-9_-]{22,64}")
_MALFORMED_ESCAPE_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def _new_nonce() -> str:
    """43 URL-safe characters carrying 256 random bits."""
    return secrets.token_urlsafe(32)


def _header_value(value: str) -> str:
    """Strip surrounding spaces and tabs; CR or LF makes the value invalid."""
    if "\r" in value or "\n" in value:
        raise FoxnoseAuthError(
            "Header values signed by Secure-V2 must not contain CR or LF"
        )
    return value.strip(" \t")


def _header(headers: Mapping[str, str], name: str) -> str | None:
    """The value of ``name`` (any letter case), or ``None`` when absent."""
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


def _decode_path(raw: bytes) -> str:
    """``raw`` as UTF-8, with each undecodable byte run kept as ``%XX`` escapes.

    This is how the server reads a request path, so a path that is not valid
    UTF-8 is signed the way the server verifies it.
    """
    parts = []
    while True:
        try:
            parts.append(raw.decode("utf-8"))
            return "".join(parts)
        except UnicodeDecodeError as exc:
            parts.append(raw[: exc.start].decode("utf-8"))
            parts.append("".join(f"%{byte:02X}" for byte in raw[exc.start : exc.end]))
            raw = raw[exc.end :]


def canonical_path_v2(url_path: str) -> str:
    """Percent-decode ``url_path`` and re-encode it; ``/`` stays, empty becomes ``/``.

    A ``%`` that does not start an escape is kept as a literal ``%``, and bytes
    that are not UTF-8 once decoded stay escaped, both then encoded as ``%25``.
    """
    if not url_path:
        return "/"
    decoded = _decode_path(unquote_to_bytes(url_path))
    return quote(decoded.encode("utf-8"), safe="/") or "/"


def canonical_query_v2(query: str) -> str:
    """Sort query parameters by encoded name (stable) and encode names and values.

    The server refuses a query with a malformed percent-escape, or one that is
    not UTF-8 once decoded (a decoded U+FFFD counts), so those raise here.
    """
    if _MALFORMED_ESCAPE_RE.search(query):
        raise FoxnoseAuthError(
            "The query string has a malformed percent-escape and cannot be "
            "signed with Secure-V2"
        )
    try:
        parsed = parse_qsl(query, keep_blank_values=True, errors="strict")
    except UnicodeDecodeError:
        parsed = None
    if parsed is None or any(
        "\ufffd" in name or "\ufffd" in value for name, value in parsed
    ):
        raise FoxnoseAuthError(
            "The query string is not valid UTF-8 once percent-decoded and cannot "
            "be signed with Secure-V2"
        )
    pairs = [(quote(name, safe=""), quote(value, safe="")) for name, value in parsed]
    pairs.sort(key=lambda pair: pair[0])
    return "&".join(f"{name}={value}" for name, value in pairs)


def canonical_string_v2(
    method: str,
    url_path: str,
    query: str,
    body: bytes,
    timestamp: str,
    nonce: str,
    content_type: str = "",
    if_match: str = "",
) -> str:
    """The nine-line string signed by ``Secure-V2``."""
    return "\n".join(
        (
            _V2_PREFIX,
            method.upper(),
            canonical_path_v2(url_path),
            canonical_query_v2(query),
            _header_value(content_type),
            _header_value(if_match),
            hashlib.sha256(body).hexdigest(),
            timestamp,
            nonce,
        )
    )


def _utcnow() -> dt.datetime:
    return dt.datetime.now(tz=dt.timezone.utc)


class SecureKeyAuth(AuthStrategy):
    """
    Signs requests with an API key pair using ECDSA P-256 over SHA-256.

    ``signature_version`` selects the scheme:

    * ``"v2"`` sends ``Authorization: Secure-V2 <public>:<signature>`` with
      ``X-Fox-Date`` and ``X-Fox-Nonce``. The signature covers the method, path,
      query, Content-Type, If-Match, body hash, timestamp and a single-use nonce.
    * ``"v1"`` sends ``Authorization: Secure <public>:<signature>`` with ``Date``.
      The signature covers ``<path>|<sha256(body)>|<timestamp>``.
    * ``None`` (default) lets the client choose: ``ManagementClient`` and
      ``AsyncManagementClient`` use ``"v2"``, ``FluxClient`` and
      ``AsyncFluxClient`` use ``"v1"``.

    Headers are built once per HTTP attempt, so a retried request gets a new
    timestamp, nonce and signature.
    """

    def __init__(
        self,
        public_key: str,
        private_key: str,
        *,
        signature_version: SignatureVersion | None = None,
        clock: Clock | None = None,
        nonce_factory: NonceFactory | None = None,
    ) -> None:
        if not public_key or not private_key:
            raise ValueError("public_key and private_key are required")
        if signature_version not in (None, "v1", "v2"):
            raise ValueError("signature_version must be 'v1', 'v2' or None")
        self._public_key = public_key
        self._clock = clock or _utcnow
        self._nonce_factory = nonce_factory or _new_nonce
        self._signature_version = signature_version
        try:
            private_bytes = base64.b64decode(private_key)
            self._private_key = serialization.load_der_private_key(
                private_bytes, password=None
            )
        except Exception as exc:  # pragma: no cover - cryptography provides details
            raise FoxnoseAuthError("Failed to load private key") from exc
        if not isinstance(
            self._private_key, ec.EllipticCurvePrivateKey
        ) or not isinstance(self._private_key.curve, ec.SECP256R1):
            raise FoxnoseAuthError("The private key must be an ECDSA P-256 key")

    @property
    def signature_version(self) -> SignatureVersion:
        """The scheme in use; ``"v1"`` while none was chosen."""
        return self._signature_version or "v1"

    def for_management(self) -> "SecureKeyAuth":
        """Return the strategy a Management client uses (``v2`` unless pinned)."""
        if self._signature_version is not None:
            return self
        clone = copy.copy(self)
        clone._signature_version = "v2"
        return clone

    def for_flux(self) -> "SecureKeyAuth":
        """Return the strategy a Flux client uses; Flux accepts ``v1`` only."""
        if self._signature_version == "v2":
            raise ValueError(
                "Flux does not accept Secure-V2: use signature_version='v1' or "
                "leave it unset for Flux clients"
            )
        return self

    def _timestamp(self) -> str:
        now = self._clock().astimezone(dt.timezone.utc).replace(microsecond=0)
        return now.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _sign(self, data: bytes) -> str:
        signature = self._private_key.sign(data, ec.ECDSA(hashes.SHA256()))
        return base64.b64encode(signature).decode("ascii")

    def build_headers(self, request: RequestData) -> Mapping[str, str]:
        if self.signature_version == "v2":
            return self._build_v2(request)
        return self._build_v1(request)

    def _build_v1(self, request: RequestData) -> Mapping[str, str]:
        body = ensure_bytes(request.body)
        timestamp_str = self._timestamp()
        parsed = urlparse(request.url)
        # Query parameters are excluded from the v1 signature payload.
        path = parsed.path or "/"
        body_hash = hashlib.sha256(body).hexdigest()
        data_to_sign = f"{path}|{body_hash}|{timestamp_str}".encode("utf-8")
        return {
            "Authorization": f"Secure {self._public_key}:{self._sign(data_to_sign)}",
            "Date": timestamp_str,
        }

    def _build_v2(self, request: RequestData) -> Mapping[str, str]:
        body = ensure_bytes(request.body)
        timestamp_str = self._timestamp()
        nonce = self._nonce_factory()
        if not isinstance(nonce, str) or not _NONCE_RE.fullmatch(nonce):
            raise FoxnoseAuthError(
                "A Secure-V2 nonce must be 22 to 64 characters of A-Z, a-z, 0-9, "
                "'_' and '-', with at least 128 random bits"
            )
        if_match = _header(request.headers, "If-Match")
        if if_match is not None and not if_match.strip(" \t"):
            raise FoxnoseAuthError(
                "An empty If-Match header is refused by the server; omit it instead"
            )
        parts = urlsplit(request.url)
        canonical = canonical_string_v2(
            request.method,
            parts.path,
            parts.query,
            body,
            timestamp_str,
            nonce,
            content_type=_header(request.headers, "Content-Type") or "",
            if_match=if_match or "",
        )
        signature_b64 = self._sign(canonical.encode("utf-8"))
        return {
            "Authorization": f"Secure-V2 {self._public_key}:{signature_b64}",
            "X-Fox-Date": timestamp_str,
            "X-Fox-Nonce": nonce,
        }


class SimpleKeyAuth(AuthStrategy):
    """Adds ``Authorization: Simple`` headers for development usage."""

    def __init__(self, public_key: str, secret_key: str) -> None:
        if not public_key or not secret_key:
            raise ValueError("public_key and secret_key are required")
        self._public_key = public_key
        self._secret_key = secret_key

    def build_headers(self, request: RequestData) -> Mapping[str, str]:  # noqa: D401
        del request
        return {"Authorization": f"Simple {self._public_key}:{self._secret_key}"}
