from __future__ import annotations

import base64
import datetime as dt
import hashlib
import re
from urllib.parse import parse_qsl, unquote, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

from foxnose_sdk import (
    AsyncFluxClient,
    AsyncManagementClient,
    FluxClient,
    ManagementClient,
    RetryConfig,
)
from foxnose_sdk.auth import SecureKeyAuth
from foxnose_sdk.auth.base import RequestData
from foxnose_sdk.auth.secure import (
    canonical_path_v2,
    canonical_query_v2,
    canonical_string_v2,
)
from foxnose_sdk.errors import FoxnoseAuthError

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
GOLDEN_URL = (
    "https://api.example.com/v1/abc123/environments/def456/resources/"
    "?limit=2&status=draft&status=published&q=a+b"
)
GOLDEN_STRING = (
    "FOXSIG-V2\nGET\n/v1/abc123/environments/def456/resources/\n"
    "limit=2&q=a%20b&status=draft&status=published\n"
    f"\n\n{EMPTY_SHA256}\n2026-12-04T10:15:30Z\nq1w2e3r4t5y6u7i8o9p0aa"
)
FIXED = dt.datetime(2026, 12, 4, 10, 15, 30, 999999, tzinfo=dt.timezone.utc)


def _keys():
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return "pub-key", base64.b64encode(der).decode("ascii"), private.public_key()


def _req(method="GET", url=GOLDEN_URL, body=b"", headers=None):
    return RequestData(
        method=method, url=url, path=url, body=body, headers=headers or {}
    )


def _independent_canonical(method, url, body, ts, nonce, headers=None):
    """Second implementation of the spec, sharing no code with the SDK."""
    parts = urlsplit(url)
    unreserved = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"

    def enc(text, keep=""):
        out = []
        for byte in text.encode("utf-8"):
            ch = chr(byte)
            out.append(ch if ch in unreserved or ch in keep else f"%{byte:02X}")
        return "".join(out)

    path = enc(unquote(parts.path), keep="/") or "/"
    pairs = [
        (enc(k), enc(v)) for k, v in parse_qsl(parts.query, keep_blank_values=True)
    ]
    pairs = sorted(pairs, key=lambda p: p[0])
    query = "&".join(f"{k}={v}" for k, v in pairs)
    lowered = {k.lower(): v for k, v in (headers or {}).items()}
    return "\n".join(
        [
            "FOXSIG-V2",
            method.upper(),
            path,
            query,
            lowered.get("content-type", "").strip(" \t"),
            lowered.get("if-match", "").strip(" \t"),
            hashlib.sha256(body).hexdigest(),
            ts,
            nonce,
        ]
    )


def _verify(public, headers, canonical):
    sig = base64.b64decode(headers["Authorization"].split(":", 1)[1])
    public.verify(sig, canonical.encode("utf-8"), ec.ECDSA(hashes.SHA256()))


def test_golden_vector_canonical_string():
    assert (
        canonical_string_v2(
            "GET",
            "/v1/abc123/environments/def456/resources/",
            "limit=2&status=draft&status=published&q=a+b",
            b"",
            "2026-12-04T10:15:30Z",
            "q1w2e3r4t5y6u7i8o9p0aa",
        )
        == GOLDEN_STRING
    )


def test_golden_vector_signature_verifies():
    pub, priv, public = _keys()
    auth = SecureKeyAuth(
        pub,
        priv,
        signature_version="v2",
        clock=lambda: FIXED,
        nonce_factory=lambda: "q1w2e3r4t5y6u7i8o9p0aa",
    )
    headers = auth.build_headers(_req())
    assert headers["Authorization"].startswith(f"Secure-V2 {pub}:")
    assert headers["X-Fox-Date"] == "2026-12-04T10:15:30Z"
    assert headers["X-Fox-Nonce"] == "q1w2e3r4t5y6u7i8o9p0aa"
    assert "Date" not in headers
    _verify(public, headers, GOLDEN_STRING)


@pytest.mark.parametrize(
    "method,url,body",
    [
        ("POST", "https://h/v1/a/b%20c/%C3%A9/?x=1&x=0&a=&b", b'{"k": "v"}'),
        ("PUT", "https://h/v1/a/some path/", b"\x00\xff"),
        ("GET", "https://h", b""),
        ("DELETE", "https://h/v1/x?name=%D1%82%D0%B5%D1%81%D1%82&n=1+2%2B3", b""),
        ("GET", "https://h/v1/a/?z=2&a=3&z=1&a=1", b""),
    ],
)
def test_signature_matches_independent_verifier(method, url, body):
    pub, priv, public = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2", clock=lambda: FIXED)
    headers = auth.build_headers(_req(method, url, body))
    canonical = _independent_canonical(
        method, url, body, headers["X-Fox-Date"], headers["X-Fox-Nonce"]
    )
    _verify(public, headers, canonical)


def test_repeated_names_keep_wire_order_and_sort_by_name():
    s = canonical_string_v2("GET", "/", "b=2&a=z&a=b&b=1", b"", "t", "n")
    assert s.split("\n")[3] == "a=z&a=b&b=2&b=1"


def test_headers_well_formed_and_nonce_unique():
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2")
    seen = set()
    for _ in range(50):
        h = auth.build_headers(_req())
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", h["X-Fox-Date"])
        assert re.fullmatch(r"[A-Za-z0-9_-]{22,64}", h["X-Fox-Nonce"])
        seen.add(h["X-Fox-Nonce"])
    assert len(seen) == 50


def test_v1_opt_in_keeps_old_format():
    pub, priv, public = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v1", clock=lambda: FIXED)
    headers = auth.build_headers(_req("POST", "https://h/api/t?foo=bar", b"{}"))
    assert headers["Authorization"].startswith(f"Secure {pub}:")
    assert headers["Date"] == "2026-12-04T10:15:30Z"
    assert "X-Fox-Nonce" not in headers
    sig = base64.b64decode(headers["Authorization"].split(":", 1)[1])
    expected = f"/api/t|{hashlib.sha256(b'{}').hexdigest()}|2026-12-04T10:15:30Z"
    public.verify(sig, expected.encode(), ec.ECDSA(hashes.SHA256()))


def test_invalid_signature_version_rejected():
    pub, priv, _ = _keys()
    with pytest.raises(ValueError):
        SecureKeyAuth(pub, priv, signature_version="v3")  # type: ignore[arg-type]


def test_default_version_is_chosen_by_client():
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv)
    assert auth.signature_version == "v1"
    mgmt = ManagementClient(environment_key="env", auth=auth)
    amgmt = AsyncManagementClient(environment_key="env", auth=auth)
    assert mgmt._transport._auth.signature_version == "v2"
    assert amgmt._transport._auth.signature_version == "v2"
    # the strategy the caller holds is not changed
    assert auth.signature_version == "v1"
    flux = FluxClient(base_url="https://f.example.com", api_prefix="api", auth=auth)
    aflux = AsyncFluxClient(
        base_url="https://f.example.com", api_prefix="api", auth=auth
    )
    assert flux._transport._auth.signature_version == "v1"
    assert aflux._transport._auth.signature_version == "v1"


def test_explicit_version_is_kept_by_management_client():
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v1")
    client = ManagementClient(environment_key="env", auth=auth)
    assert client._transport._auth.signature_version == "v1"


def _management_with_mock(handler, pub, priv, attempts=3):
    client = ManagementClient(
        base_url="https://api.example.com",
        environment_key="env",
        auth=SecureKeyAuth(pub, priv),
        retry_config=RetryConfig(attempts=attempts, backoff_factor=0),
    )
    client._transport._client = httpx.Client(
        base_url="https://api.example.com", transport=httpx.MockTransport(handler)
    )
    return client


def test_management_request_signs_the_url_and_body_sent():
    pub, priv, public = _keys()
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={})

    client = _management_with_mock(handler, pub, priv)
    client._transport.request(
        "POST",
        "/v1/env/items/",
        params={"q": "a b", "tag": ["x", "y"], "n": "é+"},
        json_body={"a": 1},
    )
    request = captured[0]
    assert request.headers["Authorization"].startswith("Secure-V2 ")
    canonical = _independent_canonical(
        "POST",
        str(request.url),
        request.content,
        request.headers["X-Fox-Date"],
        request.headers["X-Fox-Nonce"],
        headers=request.headers,
    )
    _verify(public, request.headers, canonical)


def test_each_retry_gets_new_timestamp_nonce_and_signature():
    pub, priv, public = _keys()
    captured = []
    clock = {"t": FIXED}

    def handler(request):
        captured.append(request)
        clock["t"] += dt.timedelta(seconds=1)
        status = 503 if len(captured) < 3 else 200
        return httpx.Response(status, json={})

    auth = SecureKeyAuth(pub, priv, clock=lambda: clock["t"])
    client = ManagementClient(
        base_url="https://api.example.com",
        environment_key="env",
        auth=auth,
        retry_config=RetryConfig(attempts=3, backoff_factor=0),
    )
    client._transport._client = httpx.Client(
        base_url="https://api.example.com", transport=httpx.MockTransport(handler)
    )
    client._transport.request("GET", "/v1/env/items/", params={"a": "1"})

    assert len(captured) == 3
    nonces = {r.headers["X-Fox-Nonce"] for r in captured}
    dates = {r.headers["X-Fox-Date"] for r in captured}
    sigs = {r.headers["Authorization"] for r in captured}
    assert len(nonces) == len(dates) == len(sigs) == 3
    for r in captured:
        canonical = _independent_canonical(
            "GET",
            str(r.url),
            r.content,
            r.headers["X-Fox-Date"],
            r.headers["X-Fox-Nonce"],
        )
        _verify(public, r.headers, canonical)


async def test_async_retry_resigns():
    pub, priv, _ = _keys()
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(503 if len(captured) < 2 else 200, json={})

    client = AsyncManagementClient(
        base_url="https://api.example.com",
        environment_key="env",
        auth=SecureKeyAuth(pub, priv),
        retry_config=RetryConfig(attempts=2, backoff_factor=0),
    )
    client._transport._async_client = httpx.AsyncClient(
        base_url="https://api.example.com", transport=httpx.MockTransport(handler)
    )
    await client._transport.arequest("GET", "/v1/env/items/")
    assert len(captured) == 2
    assert captured[0].headers["X-Fox-Nonce"] != captured[1].headers["X-Fox-Nonce"]


def test_content_type_and_if_match_are_signed():
    pub, priv, public = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2", clock=lambda: FIXED)
    url = "https://h/v1/a/"
    headers = {"content-type": " application/json\t", "If-Match": '"rev-3"'}
    out = auth.build_headers(_req("PUT", url, b"{}", headers))
    canonical = _independent_canonical(
        "PUT", url, b"{}", out["X-Fox-Date"], out["X-Fox-Nonce"], headers
    )
    assert canonical.split("\n")[4:6] == ["application/json", '"rev-3"']
    _verify(public, out, canonical)
    # A different Content-Type or If-Match yields a different signature input.
    other = _independent_canonical(
        "PUT", url, b"{}", out["X-Fox-Date"], out["X-Fox-Nonce"], {}
    )
    with pytest.raises(Exception):
        _verify(public, out, other)


def test_header_with_line_break_is_rejected():
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2")
    with pytest.raises(FoxnoseAuthError):
        auth.build_headers(_req("PUT", "https://h/a", b"", {"If-Match": "a\nb"}))


def test_real_transport_signs_json_content_type_and_if_match():
    pub, priv, public = _keys()
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={})

    client = _management_with_mock(handler, pub, priv)
    client._transport.request(
        "PUT", "/v1/env/items/x/", json_body={"a": 1}, headers={"If-Match": '"7"'}
    )
    request = captured[0]
    assert request.headers["Content-Type"] == "application/json"
    canonical = _independent_canonical(
        "PUT",
        str(request.url),
        request.content,
        request.headers["X-Fox-Date"],
        request.headers["X-Fox-Nonce"],
        headers=request.headers,
    )
    assert canonical.split("\n")[4:6] == ["application/json", '"7"']
    _verify(public, request.headers, canonical)


@pytest.mark.parametrize(
    "raw,expected",
    [
        # bytes that are not UTF-8 stay escaped, as the server reads them
        ("/a/%FF/", "/a/%25FF/"),
        ("/a/%ff%2", "/a/%25FF%252"),
        ("/a/%E2%82", "/a/%25E2%2582"),
        ("/a/%C3%A9%FF%E2%82%ACx/", "/a/%C3%A9%25FF%E2%82%ACx/"),
        # a % that starts no escape is a literal %
        ("/a/50%/", "/a/50%25/"),
        ("/a/%zz", "/a/%25zz"),
        # valid escapes are decoded and re-encoded
        ("/v1/a%2Fb/%7E/+p", "/v1/a/b/~/%2Bp"),
        ("/a/%F0%9F%98%80/", "/a/%F0%9F%98%80/"),
        ("", "/"),
    ],
)
def test_canonical_path_matches_server_reading(raw, expected):
    assert canonical_path_v2(raw) == expected


def test_path_that_is_not_utf8_is_signed_not_replaced():
    pub, priv, public = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2", clock=lambda: FIXED)
    headers = auth.build_headers(_req("GET", "https://h/v1/a/%FF/"))
    canonical = canonical_string_v2(
        "GET", "/v1/a/%FF/", "", b"", headers["X-Fox-Date"], headers["X-Fox-Nonce"]
    )
    assert canonical.split("\n")[2] == "/v1/a/%25FF/"
    _verify(public, headers, canonical)


@pytest.mark.parametrize(
    "query",
    ["x=%FF", "%FF=1", "x=%zz", "x=%", "x=1&y=%2", "b=%EF%BF%BD", "%EF%BF%BD=1"],
)
def test_query_the_server_refuses_is_not_signed(query):
    with pytest.raises(FoxnoseAuthError):
        canonical_query_v2(query)
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2")
    with pytest.raises(FoxnoseAuthError):
        auth.build_headers(_req("GET", f"https://h/v1/a/?{query}"))


def _der(private) -> str:
    der = private.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return base64.b64encode(der).decode("ascii")


@pytest.mark.parametrize(
    "make_key",
    [
        lambda: ec.generate_private_key(ec.SECP384R1()),
        lambda: ec.generate_private_key(ec.SECP256K1()),
        ed25519.Ed25519PrivateKey.generate,
        lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048),
    ],
)
def test_private_key_must_be_p256(make_key):
    with pytest.raises(FoxnoseAuthError, match="P-256"):
        SecureKeyAuth("pub-key", _der(make_key()))


def test_default_nonce_has_256_random_bits():
    pub, priv, _ = _keys()
    nonce = SecureKeyAuth(pub, priv, signature_version="v2").build_headers(_req())[
        "X-Fox-Nonce"
    ]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce)


@pytest.mark.parametrize(
    "nonce",
    [
        "a" * 21,
        "a" * 65,
        "a" * 21 + "=",
        "a" * 22 + "\n",
        "a" * 22 + " ",
        "a/b+" * 6,
        "",
        None,
        b"q1w2e3r4t5y6u7i8o9p0aa",
    ],
)
def test_nonce_factory_output_is_checked(nonce):
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2", nonce_factory=lambda: nonce)
    with pytest.raises(FoxnoseAuthError, match="nonce"):
        auth.build_headers(_req())


@pytest.mark.parametrize("nonce", ["a" * 22, "A-_9" * 16])
def test_nonce_factory_bounds_are_accepted(nonce):
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2", nonce_factory=lambda: nonce)
    assert auth.build_headers(_req())["X-Fox-Nonce"] == nonce


@pytest.mark.parametrize("name", ["If-Match", "if-match"])
@pytest.mark.parametrize("value", ["", " ", " \t "])
def test_empty_present_if_match_is_refused(name, value):
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2")
    with pytest.raises(FoxnoseAuthError, match="If-Match"):
        auth.build_headers(_req("PUT", "https://h/v1/a/", b"{}", {name: value}))


def test_absent_if_match_signs_an_empty_line():
    pub, priv, public = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2", clock=lambda: FIXED)
    url = "https://h/v1/a/"
    out = auth.build_headers(_req("PUT", url, b"{}", {"Content-Type": "text/plain"}))
    canonical = _independent_canonical(
        "PUT",
        url,
        b"{}",
        out["X-Fox-Date"],
        out["X-Fox-Nonce"],
        {"Content-Type": "text/plain"},
    )
    assert canonical.split("\n")[4:6] == ["text/plain", ""]
    _verify(public, out, canonical)


@pytest.mark.parametrize("client_cls", [FluxClient, AsyncFluxClient])
def test_flux_clients_refuse_explicit_v2(client_cls):
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v2")
    with pytest.raises(ValueError, match="Flux does not accept Secure-V2"):
        client_cls(base_url="https://f.example.com", api_prefix="api", auth=auth)


@pytest.mark.parametrize("client_cls", [FluxClient, AsyncFluxClient])
def test_flux_clients_keep_explicit_v1(client_cls):
    pub, priv, _ = _keys()
    auth = SecureKeyAuth(pub, priv, signature_version="v1")
    client = client_cls(base_url="https://f.example.com", api_prefix="api", auth=auth)
    assert client._transport._auth is auth


def test_flux_signs_with_v1_on_the_wire():
    pub, priv, public = _keys()
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={})

    client = FluxClient(
        base_url="https://f.example.com",
        api_prefix="api",
        auth=SecureKeyAuth(pub, priv, clock=lambda: FIXED),
    )
    client._transport._client = httpx.Client(
        base_url="https://f.example.com", transport=httpx.MockTransport(handler)
    )
    client._transport.request("GET", "/api/items")
    request = captured[0]
    assert request.headers["Authorization"].startswith(f"Secure {pub}:")
    assert "X-Fox-Nonce" not in request.headers


def test_management_default_keeps_a_subclass():
    class Custom(SecureKeyAuth):
        def build_headers(self, request):
            return {**super().build_headers(request), "X-Custom": "1"}

    pub, priv, _ = _keys()
    client = ManagementClient(environment_key="env", auth=Custom(pub, priv))
    auth = client._transport._auth
    assert type(auth) is Custom
    assert auth.signature_version == "v2"
    assert auth.build_headers(_req())["X-Custom"] == "1"


def test_custom_strategy_hooks_are_not_called():
    from foxnose_sdk.auth import AuthStrategy

    class Other(AuthStrategy):
        def build_headers(self, request):
            return {}

        def for_management(self):
            raise AssertionError("not a SecureKeyAuth hook")

        def for_flux(self):
            raise AssertionError("not a SecureKeyAuth hook")

    other = Other()
    assert ManagementClient(environment_key="e", auth=other)._transport._auth is other
    flux = FluxClient(base_url="https://f.example.com", api_prefix="api", auth=other)
    assert flux._transport._auth is other


@pytest.mark.parametrize(
    "client_cls,http_cls",
    [(FluxClient, "Client"), (AsyncFluxClient, "AsyncClient")],
)
def test_flux_refuses_v2_before_opening_a_client(monkeypatch, client_cls, http_cls):
    opened = []
    monkeypatch.setattr(
        httpx, http_cls, lambda *a, **k: opened.append(1) or pytest.fail("opened")
    )
    pub, priv, _ = _keys()
    with pytest.raises(ValueError):
        client_cls(
            base_url="https://f.example.com",
            api_prefix="api",
            auth=SecureKeyAuth(pub, priv, signature_version="v2"),
        )
    assert opened == []
