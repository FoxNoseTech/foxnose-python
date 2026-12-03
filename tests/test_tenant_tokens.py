"""Tenant tokens: signing, the shared vectors, and TenantTokenAuth.

``fixtures/tenant_token_vectors.json`` is shared with foxnose-typescript. Every token
under ``accept`` was checked once with FoxNose's canonical token verifier.
"""

from __future__ import annotations

import base64
import json
import re
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from foxnose_sdk import (
    AsyncFluxClient,
    FluxClient,
    FoxnoseAPIError,
    TenantTokenAuth,
    generate_tenant_signing_key,
    sign_tenant_token,
)
from foxnose_sdk.auth import TenantTokenAuth as AuthExport
from foxnose_sdk.config import FoxnoseConfig, RetryConfig
from foxnose_sdk.http import HttpTransport
from foxnose_sdk.tenant_tokens import _bearer_errors, is_invalid_token_challenge

VECTORS = json.loads(
    (Path(__file__).parent / "fixtures" / "tenant_token_vectors.json").read_text(
        encoding="utf-8"
    )
)
PRIVATE = VECTORS["test_only_private_key_pkcs8_b64"]
PUBLIC = VECTORS["public_key_spki_b64"]
KID = "tsk_Q7m2xPz9aLwK"
NOW = 1_800_000_000


def _segment(value: str) -> Any:
    return json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))


def _decode(token: str) -> tuple[dict, dict, bytes, bytes]:
    assert token.startswith("fxt_")
    header, claims, signature = token[4:].split(".")
    for segment in (header, claims, signature):
        assert re.fullmatch(r"[A-Za-z0-9_-]+", segment), "unpadded base64url"
    raw_signature = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    return (
        _segment(header),
        _segment(claims),
        f"{header}.{claims}".encode("ascii"),
        raw_signature,
    )


def _verify(token: str, public_key_b64: str = PUBLIC) -> None:
    _, _, signing_input, signature = _decode(token)
    assert len(signature) == 64, "R || S, not DER"
    key = serialization.load_der_public_key(base64.b64decode(public_key_b64))
    r = int.from_bytes(signature[:32], "big")
    s = int.from_bytes(signature[32:], "big")
    key.verify(encode_dss_signature(r, s), signing_input, ec.ECDSA(hashes.SHA256()))


def _args(raw: dict) -> dict:
    args = dict(raw)
    args["anchors"] = [tuple(a) for a in args["anchors"]]
    return args


# -- vectors ------------------------------------------------------------------------


@pytest.mark.parametrize("case", VECTORS["accept"], ids=lambda c: c["name"])
def test_accepted_vector_signs_the_exact_header_and_claims(case):
    token = sign_tenant_token(PRIVATE, **_args(case["args"]))
    header, claims, _, _ = _decode(token)
    assert header == case["header"]
    assert claims == case["claims"]
    assert len(token.encode()) == case["token_bytes"]
    _verify(token)


@pytest.mark.parametrize("case", VECTORS["accept"], ids=lambda c: c["name"])
def test_vector_tokens_verify_against_the_public_key(case):
    _verify(case["token"])
    assert len(case["token"].encode()) <= 4096


@pytest.mark.parametrize("case", VECTORS["reject"], ids=lambda c: c["name"])
def test_rejected_vector_raises_value_error(case):
    with pytest.raises(ValueError) as caught:
        sign_tenant_token(PRIVATE, **_args(case["args"]))
    assert PRIVATE[:24] not in str(caught.value)


def test_a_tampered_token_does_not_verify():
    token = sign_tenant_token(PRIVATE, **_args(VECTORS["accept"][0]["args"]))
    header, claims, signature = token[4:].split(".")
    forged = json.dumps({**_segment(claims), "sub": "someone-else"}).encode()
    forged_seg = base64.urlsafe_b64encode(forged).rstrip(b"=").decode()
    with pytest.raises(InvalidSignature):
        _verify(f"fxt_{header}.{forged_seg}.{signature}")


# -- signing ------------------------------------------------------------------------

BASE = dict(
    kid=KID,
    environment_key="7c9h4pwu",
    sub="user-4821",
    anchors=[("a8Lq3vNm2xKp", "cust-4821")],
    now=NOW,
)


def test_defaults_ttl_900_and_a_random_jti():
    first = _decode(sign_tenant_token(PRIVATE, **BASE))[1]
    second = _decode(sign_tenant_token(PRIVATE, **BASE))[1]
    assert first["exp"] - first["iat"] == 900
    assert re.fullmatch(r"[A-Za-z0-9_-]{16,64}", first["jti"])
    assert first["jti"] != second["jti"]
    assert set(first) == {"aud", "sub", "anc", "iat", "exp", "jti"}


def test_header_is_exactly_alg_typ_kid():
    header = _decode(sign_tenant_token(PRIVATE, **BASE))[0]
    assert header == {"alg": "ES256", "typ": "fxt+jwt", "kid": KID}


def test_anchor_mappings_are_accepted():
    claims = _decode(
        sign_tenant_token(
            PRIVATE,
            **{**BASE, "anchors": [{"collection": "a8Lq3vNm2xKp", "record": "c1"}]},
        )
    )[1]
    assert claims["anc"] == [{"c": "a8Lq3vNm2xKp", "r": "c1"}]


def _pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


@pytest.mark.parametrize("form", ["b64_pkcs8", "pem_str", "pem_bytes", "der", "object"])
def test_private_key_forms(form):
    key = ec.generate_private_key(ec.SECP256R1())
    der = key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    value = {
        "b64_pkcs8": base64.b64encode(der).decode(),
        "pem_str": _pem(key).decode(),
        "pem_bytes": _pem(key),
        "der": der,
        "object": key,
    }[form]
    public = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    ).decode()
    _verify(sign_tenant_token(value, **BASE), public)


def test_a_traditional_sec1_pem_key_works():
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    sign_tenant_token(pem, **BASE)


def test_a_key_of_another_curve_is_refused():
    key = ec.generate_private_key(ec.SECP384R1())
    with pytest.raises(ValueError, match="P-256"):
        sign_tenant_token(key, **BASE)


@pytest.mark.parametrize(
    "garbage",
    [
        "bm90IGEga2V5IGF0IGFsbA==",
        "TOPSECRET\U0001f511TAIL",
        "-----BEGIN PRIVATE KEY-----\nTOPSECRET\u00e9TAIL\n-----END PRIVATE KEY-----",
        b"TOPSECRET\xffTAIL",
    ],
)
def test_garbage_key_is_refused_without_quoting_it(garbage: Any):
    with pytest.raises(ValueError) as caught:
        sign_tenant_token(garbage, **BASE)
    error = caught.value
    secret = "bm90IGEga2V5" if "bm90" in str(garbage) else "TOPSECRET"
    assert secret not in str(error)
    assert secret not in repr(error)
    assert secret not in repr(error.args)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert not [v for v in vars(error).values() if secret in repr(v)]


def test_generated_pair_signs_and_hides_the_private_key():
    pair = generate_tenant_signing_key()
    _verify(sign_tenant_token(pair.private_key, **BASE), pair.public_key)
    assert pair.private_key not in repr(pair)
    assert pair.public_key in repr(pair)


# -- TenantTokenAuth ----------------------------------------------------------------


class Minter:
    """Signs tokens with a 900 s lifetime at the clock's time; counts calls."""

    def __init__(self, clock: list[float], **overrides: Any) -> None:
        self.clock = clock
        self.overrides = overrides
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        return sign_tenant_token(
            PRIVATE, **{**BASE, "now": int(self.clock[0]), **self.overrides}
        )


def _auth(clock: list[float], **kwargs: Any) -> tuple[TenantTokenAuth, Minter]:
    minter = Minter(clock)
    return TenantTokenAuth(minter, clock=lambda: clock[0], **kwargs), minter


def test_auth_is_exported_from_auth_package():
    assert AuthExport is TenantTokenAuth


def test_token_is_cached_until_refresh_before_expiry():
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    first = auth.token()
    clock[0] = NOW + 839
    assert auth.token() == first
    assert minter.calls == 1
    clock[0] = NOW + 840  # exp - 60
    assert auth.token() != first
    assert minter.calls == 2


def test_refresh_before_is_configurable():
    clock = [float(NOW)]
    auth, minter = _auth(clock, refresh_before=0)
    auth.token()
    clock[0] = NOW + 899
    auth.token()
    assert minter.calls == 1


def test_a_mint_for_another_end_user_is_refused_and_the_cached_token_kept():
    clock = [float(NOW)]
    tokens = [
        sign_tenant_token(PRIVATE, **{**BASE, "sub": "user-1"}),
        sign_tenant_token(PRIVATE, **{**BASE, "sub": "user-2"}),
    ]
    calls: list[str] = []

    def mint() -> str:
        calls.append(tokens[len(calls)])
        return calls[-1]

    auth = TenantTokenAuth(mint, clock=lambda: clock[0])
    first = auth.token()
    clock[0] = NOW + 899  # stale: the next call mints
    with pytest.raises(ValueError, match="another scope"):
        auth.token()
    clock[0] = NOW  # fresh again: the first token is still the cached one
    assert auth.token() == first
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("claim", "message"),
    [
        ({"apis": {"support": None}}, "apis"),
        ({"apis": None}, "apis"),
        ({"col": None}, "col"),
        ({"shr": None}, "shr"),
    ],
)
def test_a_null_narrowing_claim_in_a_minted_token_is_refused(claim, message):
    clock = [float(NOW)]
    good = sign_tenant_token(PRIVATE, **BASE)
    header, _, signature = good[4:].split(".")
    claims = {**_decode(good)[1], **claim}
    payload = (
        base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    )
    forged = f"fxt_{header}.{payload}.{signature}"

    # As the first token: refused, nothing is sent.
    sent: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200))
    first = TenantTokenAuth(lambda: forged, clock=lambda: clock[0])
    with httpx.Client(transport=transport, auth=first) as client:
        with pytest.raises(ValueError, match=message):
            client.get("https://x/")
    assert sent == []

    # As a refresh: refused, the cached token is kept.
    results = iter([good, forged])
    auth = TenantTokenAuth(lambda: next(results), clock=lambda: clock[0])
    assert auth.token() == good
    clock[0] = NOW + 899
    with pytest.raises(ValueError, match=message):
        auth.token()


def test_concurrent_invalid_token_refusals_share_one_new_token():
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    old = auth.token()
    request = httpx.Request(
        "GET", "https://x/", headers={"Authorization": f"Bearer {old}"}
    )
    response = httpx.Response(401, headers=CHALLENGE, request=request)
    barrier = threading.Barrier(8)
    tokens: list[str] = []

    def refused() -> None:
        barrier.wait()
        assert auth.refresh_after_unauthorized(response) is True
        tokens.append(auth.token())

    threads = [threading.Thread(target=refused) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert minter.calls == 2
    assert len(set(tokens)) == 1 and tokens[0] != old


@pytest.mark.parametrize(
    "change",
    [
        {"anchors": [("a8Lq3vNm2xKp", "other")]},
        {"kid": "tsk_AAAAAAAAAAAA"},
        {"environment_key": "otherenv"},
        {"apis": {"support": ["read"]}},
        {"collections": ["a8Lq3vNm2xKp"]},
        {"shared_read": ["r4"]},
    ],
)
def test_any_scope_change_is_refused(change):
    clock = [float(NOW)]
    minted = iter([BASE, {**BASE, **change}])
    auth = TenantTokenAuth(
        lambda: sign_tenant_token(PRIVATE, **next(minted)), clock=lambda: clock[0]
    )
    auth.token()
    auth.invalidate()
    with pytest.raises(ValueError, match="another scope"):
        auth.token()


def test_reordered_claims_are_the_same_scope():
    clock = [float(NOW)]
    a1, a2 = ("a8Lq3vNm2xKp", "c1"), ("a8Lq3vNm2xKp", "c2")
    first = {
        **BASE,
        "anchors": [a1, a2],
        "apis": {"a": ["read", "update"], "b": ["read"]},
        "collections": ["x", "y"],
    }
    second = {
        **BASE,
        "anchors": [a2, a1],
        "apis": {"b": ["read"], "a": ["update", "read"]},
        "collections": ["y", "x"],
    }
    minted = iter([first, second])
    auth = TenantTokenAuth(
        lambda: sign_tenant_token(PRIVATE, **next(minted)), clock=lambda: clock[0]
    )
    auth.token()
    auth.invalidate()
    auth.token()


@pytest.mark.parametrize(
    "bad", ["", "Bearer x", "fxt_abc", "fxt_a.b.c", 42, None], ids=repr
)
def test_a_mint_that_returns_no_tenant_token_is_refused(bad):
    clock = [float(NOW)]
    good = sign_tenant_token(PRIVATE, **BASE)
    results = iter([good, bad])
    auth = TenantTokenAuth(lambda: next(results), clock=lambda: clock[0])
    assert auth.token() == good
    clock[0] = NOW + 899
    with pytest.raises(ValueError):
        auth.token()
    assert auth._current is not None and auth._current.token == good


def test_invalidate_with_an_old_token_keeps_the_newer_one():
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    old = auth.token()
    auth.invalidate()
    newer = auth.token()
    auth.invalidate(old)
    assert auth.token() == newer
    assert minter.calls == 2


def test_repr_never_shows_the_token():
    clock = [float(NOW)]
    auth, _ = _auth(clock)
    token = auth.token()
    assert token not in repr(auth)


def test_concurrent_callers_share_one_mint():
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    results: list[str] = []
    threads = [
        threading.Thread(target=lambda: results.append(auth.token())) for _ in range(16)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert minter.calls == 1
    assert len(set(results)) == 1


def test_constructor_checks():
    with pytest.raises(TypeError):
        TenantTokenAuth("not callable")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        TenantTokenAuth(lambda: "", refresh_before=-1)
    with pytest.raises(ValueError):
        TenantTokenAuth(lambda: "", refresh_before=True)  # type: ignore[arg-type]


# -- WWW-Authenticate ---------------------------------------------------------------


@pytest.mark.parametrize(
    "header, expected",
    [
        ('Bearer error="invalid_token"', True),
        ('Bearer realm="x", error="invalid_token"', True),
        ("Bearer error=invalid_token", True),
        ('BEARER Error = "invalid_token"', True),
        ('Simple realm="flux-api", Bearer error="invalid_token"', True),
        ('Simple realm="flux-api", Secure realm="flux-api"', False),
        ('Simple error="invalid_token"', False),
        ('Bearer error="insufficient_scope"', False),
        ('Negotiate abc==, Bearer realm="a,b", error="invalid_token"', True),
        ("", False),
        (None, False),
    ],
)
def test_invalid_token_challenge(header, expected):
    assert is_invalid_token_challenge(401, header) is expected


def test_only_a_401_is_a_challenge():
    assert not is_invalid_token_challenge(403, 'Bearer error="invalid_token"')


def test_escaped_quotes_in_a_parameter():
    assert _bearer_errors(
        r'Bearer error_description="a \"b\"", error="invalid_token"'
    ) == ["invalid_token"]


# -- replay after an invalid_token 401 ----------------------------------------------

CHALLENGE = {"WWW-Authenticate": 'Bearer error="invalid_token"'}


def _flux(handler, auth, *, is_async: bool, attempts: int = 1):
    cls = AsyncFluxClient if is_async else FluxClient
    client = cls(base_url="https://env.fxns.io", api_prefix="support", auth=auth)
    http_client = (httpx.AsyncClient if is_async else httpx.Client)(
        base_url="https://env.fxns.io", transport=httpx.MockTransport(handler)
    )
    client._transport = HttpTransport(
        config=FoxnoseConfig(base_url="https://env.fxns.io"),
        auth=auth,
        retry_config=RetryConfig(attempts=attempts, backoff_factor=0),
        **{"async_client" if is_async else "sync_client": http_client},
    )
    return client


async def _call(result):
    return await result if hasattr(result, "__await__") else result


both = pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])


@both
async def test_flux_client_sends_the_token_as_bearer(is_async):
    clock = [float(NOW)]
    auth, _ = _auth(clock)
    seen = []

    def handler(request):
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json={"results": []})

    await _call(_flux(handler, auth, is_async=is_async).list_resources("tickets"))
    assert seen == [f"Bearer {auth.token()}"]


@both
async def test_invalid_token_is_replayed_once_with_a_new_token(is_async):
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    seen = []

    def handler(request):
        seen.append(request.headers["Authorization"])
        if len(seen) == 1:
            return httpx.Response(401, headers=CHALLENGE, json={})
        return httpx.Response(200, json={"results": []})

    await _call(_flux(handler, auth, is_async=is_async).list_resources("tickets"))
    assert len(seen) == 2 and seen[0] != seen[1]
    assert minter.calls == 2


@both
async def test_a_second_invalid_token_is_not_replayed_again(is_async):
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(401, headers=CHALLENGE, json={})

    with pytest.raises(FoxnoseAPIError) as caught:
        await _call(
            _flux(handler, auth, is_async=is_async, attempts=3).list_resources("t")
        )
    assert caught.value.status_code == 401
    assert len(seen) == 2


@both
async def test_other_401s_are_not_replayed(is_async):
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            401, headers={"WWW-Authenticate": 'Simple realm="flux-api"'}, json={}
        )

    with pytest.raises(FoxnoseAPIError):
        await _call(_flux(handler, auth, is_async=is_async).list_resources("t"))
    assert len(seen) == 1 and minter.calls == 1


@both
async def test_a_refused_write_is_replayed_too(is_async):
    clock = [float(NOW)]
    auth, _ = _auth(clock)
    bodies = []

    def handler(request):
        bodies.append(request.content)
        if len(bodies) == 1:
            return httpx.Response(401, headers=CHALLENGE, json={})
        return httpx.Response(201, json={"resource_key": "k"})

    client = _flux(handler, auth, is_async=is_async)
    await _call(client.create_resource("t", {"a": 1}))
    assert len(bodies) == 2 and bodies[0] == bodies[1]


@both
async def test_a_stale_401_does_not_drop_a_newer_token(is_async):
    """A 401 for an old token arrives after a newer token was cached."""
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    old = auth.token()
    auth.invalidate()
    newer = auth.token()
    request = httpx.Request(
        "GET", "https://env.fxns.io/x", headers={"Authorization": f"Bearer {old}"}
    )
    response = httpx.Response(401, headers=CHALLENGE, request=request)
    assert auth.refresh_after_unauthorized(response) is True
    assert auth.token() == newer
    assert minter.calls == 2


def test_a_401_for_another_scheme_is_not_ours():
    clock = [float(NOW)]
    auth, _ = _auth(clock)
    request = httpx.Request(
        "GET", "https://x/", headers={"Authorization": "Simple a:b"}
    )
    response = httpx.Response(401, headers=CHALLENGE, request=request)
    assert auth.refresh_after_unauthorized(response) is False


# -- httpx.Auth and the plain callable ----------------------------------------------


def test_httpx_auth_flow_replays_once():
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    seen = []

    def handler(request):
        seen.append((request.headers["Authorization"], request.content))
        if len(seen) == 1:
            return httpx.Response(401, headers=CHALLENGE)
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler), auth=auth) as client:
        assert client.post("https://x/mcp", content=b'{"a":1}').status_code == 200
    assert len(seen) == 2
    assert seen[0][0] != seen[1][0] and seen[0][1] == seen[1][1] == b'{"a":1}'


async def test_httpx_async_auth_flow_replays_once():
    clock = [float(NOW)]
    auth, _ = _auth(clock)
    seen = []

    def handler(request):
        seen.append(request.headers["Authorization"])
        return httpx.Response(401 if len(seen) == 1 else 200, headers=CHALLENGE)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), auth=auth
    ) as c:
        assert (await c.get("https://x/mcp")).status_code == 200
    assert len(seen) == 2


def test_plain_callable_sets_the_header():
    clock = [float(NOW)]
    auth, _ = _auth(clock)

    class FakeRequest:
        headers: dict = {}

    request = FakeRequest()
    request.headers = {}
    assert auth(request) is request
    assert request.headers["Authorization"] == f"Bearer {auth.token()}"


@both
async def test_the_replay_happens_once_per_call_across_ordinary_retries(is_async):
    """401 → replay → 503 → ordinary retry → 401: no second replay."""
    clock = [float(NOW)]
    auth, minter = _auth(clock)
    statuses = iter([401, 503, 401, 200])
    seen = []

    def handler(request):
        seen.append(request)
        status = next(statuses)
        return httpx.Response(
            status, headers=CHALLENGE if status == 401 else {}, json={}
        )

    with pytest.raises(FoxnoseAPIError) as caught:
        await _call(
            _flux(handler, auth, is_async=is_async, attempts=3).list_resources("t")
        )
    assert caught.value.status_code == 401
    assert len(seen) == 3
