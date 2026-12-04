from __future__ import annotations

import base64
import datetime as dt
import hashlib
import uuid
from typing import Callable, Literal, Mapping
from urllib.parse import parse_qsl, quote, unquote, urlparse, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from ..errors import FoxnoseAuthError
from .base import AuthStrategy, RequestData, ensure_bytes


Clock = Callable[[], dt.datetime]
NonceFactory = Callable[[], str]
SignatureVersion = Literal["v1", "v2"]

_V2_PREFIX = "FOXSIG-V2"


def _new_nonce() -> str:
    return uuid.uuid4().hex


def _header_value(value: str) -> str:
    """Strip surrounding spaces and tabs; CR or LF makes the value invalid."""
    if "\r" in value or "\n" in value:
        raise FoxnoseAuthError(
            "Header values signed by Secure-V2 must not contain CR or LF"
        )
    return value.strip(" \t")


def _header(headers: Mapping[str, str], name: str) -> str:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return ""


def canonical_path_v2(url_path: str) -> str:
    """Percent-decode ``url_path`` and re-encode it; ``/`` stays, empty becomes ``/``."""
    if not url_path:
        return "/"
    return quote(unquote(url_path).encode("utf-8"), safe="/") or "/"


def canonical_query_v2(query: str) -> str:
    """Sort query parameters by encoded name (stable) and encode names and values."""
    pairs = [
        (quote(name, safe=""), quote(value, safe=""))
        for name, value in parse_qsl(query, keep_blank_values=True)
    ]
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

    @property
    def signature_version(self) -> SignatureVersion:
        """The scheme in use; ``"v1"`` while none was chosen."""
        return self._signature_version or "v1"

    def for_management(self) -> "SecureKeyAuth":
        """Return the strategy a Management client uses (``v2`` unless pinned)."""
        if self._signature_version is not None:
            return self
        clone = object.__new__(SecureKeyAuth)
        clone.__dict__.update(self.__dict__)
        clone._signature_version = "v2"
        return clone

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
        parts = urlsplit(request.url)
        canonical = canonical_string_v2(
            request.method,
            parts.path,
            parts.query,
            body,
            timestamp_str,
            nonce,
            content_type=_header(request.headers, "Content-Type"),
            if_match=_header(request.headers, "If-Match"),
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
