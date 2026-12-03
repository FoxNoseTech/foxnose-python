"""Trust metadata on Flux reads, and ``provenance`` on Flux writes.

Shapes follow the Flux API reference "Get Resource" (Guardrails trust, Files collections).
"""

from __future__ import annotations

import copy
import json

import httpx
import pytest

from foxnose_sdk import (
    FileContentTrust,
    FluxClient,
    MalformedTrustMetadata,
    RecordTrust,
    get_file_trust,
    get_record_trust,
    get_untrusted_fields,
)
from foxnose_sdk.auth import SimpleKeyAuth
from foxnose_sdk.config import FoxnoseConfig, RetryConfig
from foxnose_sdk.flux.trust import dotted_field, pointer_field
from foxnose_sdk.http import HttpTransport

TRUST = {
    "version": 1,
    "source": "record_write",
    "provenance": "recorded",
    "screened": True,
    "verdict": "suspicious",
    "reasons": ["prompt_attack"],
    "path_format": "json_pointer",
    "tainted_paths": ["/body", "/a~1b"],
    "writers": {"/body": "mcp_agent", "/a~1b": "flux_key"},
    "sources": {"/body": "support-inbox"},
}
RECORD = {
    "_sys": {"key": "refund-4821", "revision": "7b1e9c", "trust": TRUST},
    "data": {"subject": "Refund", "body": "...", "a/b": "x"},
}
FILE_TRUST = {
    "version": 1,
    "source": "end_user_upload",
    "upload": "9b1e5c3a",
    "verdict": "clean",
    "reasons": [],
    "processing": "agent_ready",
    "redacted": [
        {"page": 1, "reason": "low_legibility", "boxes": [[0.1, 0.2, 0.3, 0.4]]}
    ],
    "unreliable": [
        {
            "page": 2,
            "reason": "low_confidence",
            "scope": "line",
            "lines": [3, 4],
            "boxes": [[0.1, 0.5, 0.9, 0.6]],
        }
    ],
    "tainted_paths": ["file.original_filename", "content"],
}
FILE_RECORD = {
    "_sys": {"key": "inv-1"},
    "data": {
        "file": {
            "uuid": "9b1e5c3a",
            "kind": "document",
            "processing": "agent_ready",
            "tainted_paths": ["file.original_filename", "content"],
        },
        "content": [{"page": 1, "text": "# Invoice"}],
        "content_flags": {},
        "trust": FILE_TRUST,
        "label": "mine",
    },
}


def test_record_trust_is_typed():
    trust = get_record_trust(RECORD)
    assert isinstance(trust, RecordTrust)
    assert trust.recognized
    assert trust.verdict == "suspicious" and trust.reasons == ["prompt_attack"]
    assert trust.tainted_fields == ["a/b", "body"]
    assert trust.writers["/body"] == "mcp_agent"


def test_absent_trust_is_none():
    assert get_record_trust({"_sys": {"key": "k"}, "data": {}}) is None
    assert get_record_trust({"data": {}}) is None
    assert get_untrusted_fields({"_sys": {"key": "k"}, "data": {"x": 1}}) == []


@pytest.mark.parametrize("missing", ["verdict", "reasons"])
def test_a_verdict_without_reasons_or_reasons_without_a_verdict_is_malformed(missing):
    for record in (
        {**RECORD, "_sys": {**RECORD["_sys"], "trust": _without(TRUST, missing)}},
        _with(**{missing: None}),
    ):
        with pytest.raises(MalformedTrustMetadata):
            get_record_trust(record)


@pytest.mark.parametrize(
    "changes",
    [
        {"screened": False, "verdict": None, "reasons": None},
        {"screened": True, "verdict": None, "reasons": None},
        {"writers": {}},
        {"writers": {"/body": "mcp_agent"}},
        {"writers": {**TRUST["writers"], "/other": "mcp_agent"}},
        {"sources": {"/other": "s"}},
    ],
    ids=str,
)
def test_inconsistent_record_trust_is_malformed(changes):
    record = copy.deepcopy(RECORD)
    record["_sys"]["trust"].update(changes)
    for key in [k for k, v in changes.items() if v is None and k != "screened"]:
        if changes.get("screened"):
            del record["_sys"]["trust"][key]
    with pytest.raises(MalformedTrustMetadata):
        get_record_trust(record)


def test_an_unknown_record_verdict_is_not_recognized():
    record = _with(verdict="trusted", reasons=[])
    assert not get_record_trust(record).recognized
    assert get_untrusted_fields(record) == ["a/b", "body", "subject"]


def test_provenance_mode_object_without_verdict():
    trust = {k: v for k, v in TRUST.items() if k not in ("verdict", "reasons")}
    parsed = get_record_trust(
        {"_sys": {"trust": {**trust, "screened": False}}, "data": {}}
    )
    assert parsed.verdict is None and parsed.reasons is None and parsed.recognized


def _without(mapping, key):
    return {k: v for k, v in mapping.items() if k != key}


def _with(**changes):
    record = copy.deepcopy(RECORD)
    record["_sys"]["trust"].update(changes)
    return record


@pytest.mark.parametrize(
    "record",
    [
        _with(version="1"),
        _with(version=1.0),
        _with(version=True),
        _with(screened="true"),
        _with(screened=1),
        _with(tainted_paths="/body"),
        _with(tainted_paths=[1]),
        _with(tainted_paths=["body"]),
        _with(tainted_paths=["/a/b"]),
        _with(tainted_paths=["/a~2"]),
        _with(tainted_paths=[""]),
        _with(writers={"body": "mcp_agent"}),
        _with(sources={"/x/y": "s"}),
        _with(reasons="prompt_attack"),
        _with(screened=None),
        _with(writers=None),
        _with(sources=None),
        _with(provenance=None),
        _with(path_format=None),
        *[
            {**RECORD, "_sys": {**RECORD["_sys"], "trust": _without(TRUST, key)}}
            for key in ("version", "source", "provenance", "screened")
            + ("path_format", "tainted_paths", "writers", "sources")
        ],
        {"_sys": {"trust": None}, "data": {}},
        {"_sys": {"trust": "trusted"}, "data": {}},
        {"_sys": {"trust": []}, "data": {}},
        {"_sys": {"trust": {"version": 1, "source": "record_write"}}, "data": {}},
    ],
)
def test_malformed_record_trust_raises(record):
    with pytest.raises(MalformedTrustMetadata):
        get_record_trust(record)
    with pytest.raises(MalformedTrustMetadata):
        get_untrusted_fields(record)


@pytest.mark.parametrize(
    "changes",
    [
        {"version": 2},
        {"source": "something_new"},
        {"path_format": "dotted"},
    ],
)
def test_unrecognized_record_trust_taints_every_field(changes):
    record = _with(**changes)
    assert not get_record_trust(record).recognized
    assert get_untrusted_fields(record) == ["a/b", "body", "subject"]


def test_file_trust_is_typed():
    trust = get_file_trust(FILE_RECORD)
    assert isinstance(trust, FileContentTrust)
    assert trust.recognized
    assert trust.tainted_fields == ["content", "file"]
    assert trust.redacted[0].page == 1
    assert trust.unreliable[0].lines == [3, 4]
    assert get_untrusted_fields(FILE_RECORD) == ["content", "file"]


def test_a_file_block_under_the_collections_own_key_is_a_files_record():
    trust = {**FILE_TRUST, "tainted_paths": ["scan.original_filename", "content"]}
    data = {
        "scan": {
            "uuid": "9b1e5c3a",
            "processing": "agent_ready",
            "tainted_paths": ["scan.original_filename", "content"],
        },
        "content": [{"page": 1, "text": "# Invoice"}],
        "trust": trust,
    }
    assert get_file_trust({"data": data}).tainted_fields == ["content", "scan"]
    assert get_untrusted_fields({"data": data}) == ["content", "scan"]
    # a file block without its trust object is malformed, not trusted
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": {"scan": data["scan"], "content": []}})
    # data.trust marks a files record on its own; without its file block it is
    # malformed (upload names a block that is not there)
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": {"trust": trust}})


def test_a_record_that_is_not_a_files_record_has_no_file_trust():
    assert get_file_trust(RECORD) is None
    # a customer field named "trust" outside a files collection is not read as trust
    assert get_file_trust({"data": {"trust": {"anything": 1}}}) is None
    # a customer component with uuid and processing is not a file block
    ordinary = {"data": {"asset": {"uuid": "c-1", "processing": "done"}, "body": "x"}}
    assert get_file_trust(ordinary) is None
    assert get_untrusted_fields(ordinary) == []


def test_a_storage_only_file_block_without_its_trust_is_malformed():
    # A storage-only block has no tainted_paths; under ``file`` it is still a
    # file block, so a missing or unreadable data.trust fails closed.
    block = {
        "uuid": "9b1e5c3a",
        "processing": "storage_only",
        "original_filename": "x.pdf",
    }
    for data in (
        {"file": block, "label": "x"},
        {"file": block, "trust": "trusted"},
        {"file": block, "trust": None},
    ):
        with pytest.raises(MalformedTrustMetadata):
            get_file_trust({"data": data})
        with pytest.raises(MalformedTrustMetadata):
            get_untrusted_fields({"data": data})
    trust = {**FILE_TRUST, "processing": "storage_only", "redacted": []}
    trust |= {"unreliable": [], "tainted_paths": ["file.original_filename"]}
    assert get_untrusted_fields({"data": {"file": block, "trust": trust}}) == ["file"]


@pytest.mark.parametrize("uuid", [123, None, "", ["9b1e5c3a"]], ids=str)
def test_a_file_block_with_a_malformed_uuid_binds_no_upload(uuid):
    data = copy.deepcopy(FILE_RECORD["data"])
    data["file"]["uuid"] = uuid
    data["trust"] = {**FILE_TRUST, "upload": "" if uuid in (None, "") else str(uuid)}
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": data})


@pytest.mark.parametrize("upload", ["", "other-upload", "9B1E5C3A"])
def test_an_upload_that_is_not_the_file_blocks_uuid_is_malformed(upload):
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": _file_data(upload=upload)})
    with pytest.raises(MalformedTrustMetadata):
        get_untrusted_fields({"data": _file_data(upload=upload)})


@pytest.mark.parametrize(
    "changes", [{"verdict": "trusted"}, {"processing": "agent_ready_typo"}]
)
def test_an_unknown_verdict_or_processing_is_not_recognized(changes):
    data = _file_data(**changes)
    assert not get_file_trust({"data": data}).recognized
    assert get_untrusted_fields({"data": data}) == sorted(data)


def test_a_file_trust_object_with_an_unknown_source_is_read_not_skipped():
    # a source this SDK does not know
    data = {
        "file": FILE_RECORD["data"]["file"],
        "trust": {**FILE_TRUST, "source": "future_source"},
        "body": "x",
    }
    trust = get_file_trust({"data": data})
    assert trust is not None and not trust.recognized
    assert get_untrusted_fields({"data": data}) == ["body", "file", "trust"]


@pytest.mark.parametrize("key", ["upload", "verdict", "tainted_paths", "redacted"])
def test_a_truncated_file_trust_object_with_an_unknown_source_is_refused(key):
    # the file block makes it a files record: an unknown source and a missing key
    # are read, and refused
    trust = _without({**FILE_TRUST, "source": "future_source"}, key)
    data = {**FILE_RECORD["data"], "trust": trust}
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": data})
    with pytest.raises(MalformedTrustMetadata):
        get_untrusted_fields({"data": data})
    for source in (None, 5, ["end_user_upload"]):
        bad = {**FILE_RECORD["data"], "trust": {**FILE_TRUST, "source": source}}
        with pytest.raises(MalformedTrustMetadata):
            get_file_trust({"data": bad})


@pytest.mark.parametrize(
    "trust",
    [
        {"tainted_paths": ["/body"]},
        {"redacted": True, "unreliable": "sometimes"},
        {"upload": "u-1", "note": "x"},
        {**FILE_TRUST, "source": "future_source"},
    ],
    ids=str,
)
def test_a_customer_trust_field_is_not_file_trust(trust):
    # without the source end_user_upload or a file block, a field named
    # "trust" is the customer's own data, whatever keys it has
    record = {"data": {"trust": trust, "body": "x"}}
    assert get_file_trust(record) is None
    assert get_untrusted_fields(record) == []
    # a customer component that does not carry upload as its uuid binds nothing
    other = {"data": {**record["data"], "asset": {"uuid": "c-1", "processing": "x"}}}
    assert get_file_trust(other) is None


def test_a_storage_only_block_under_the_collections_own_key_binds_its_upload():
    # Flux strips tainted_paths from a storage-only block, under any key
    block = {"uuid": "9b1e5c3a", "processing": "storage_only", "size": 10}
    trust = {**FILE_TRUST, "processing": "storage_only", "redacted": []}
    trust |= {"unreliable": [], "tainted_paths": ["scan.original_filename"]}
    data = {"scan": block, "trust": trust, "label": "x"}
    assert get_file_trust({"data": data}).tainted_fields == ["scan"]
    assert get_untrusted_fields({"data": data}) == ["scan"]
    # the same block under another uuid: data.trust names no block, malformed
    for uuid in ("other", 123, ""):
        moved = {**data, "scan": {**block, "uuid": uuid}}
        trust_bad = {**trust, "source": "future_source"}
        with pytest.raises(MalformedTrustMetadata):
            get_file_trust({"data": moved})
        # with an unknown source and no block it names, it is not a files record
        assert get_file_trust({"data": {**moved, "trust": trust_bad}}) is None


def test_a_bound_block_under_the_collections_own_key_marks_a_files_record():
    # an unknown source is still read when the block it names is there
    block = {"uuid": "9b1e5c3a", "processing": "storage_only"}
    trust = {**FILE_TRUST, "source": "future_source", "processing": "storage_only"}
    data = {"scan": block, "trust": trust, "label": "x"}
    assert not get_file_trust({"data": data}).recognized
    assert get_untrusted_fields({"data": data}) == ["label", "scan", "trust"]
    # an object without processing is not a file block, whatever its uuid
    bare = {"scan": {"uuid": "9b1e5c3a"}, "trust": FILE_TRUST}
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": bare})
    # data.trust does not name itself
    alone = {"trust": {**FILE_TRUST, "uuid": FILE_TRUST["upload"]}}
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": alone})


@pytest.mark.parametrize(
    "block_processing, trust_processing, consistent",
    [
        ("agent_ready", "agent_ready", True),
        ("storage_only", "storage_only", True),
        ("pending", "storage_only", True),  # Flux: anything else is storage_only
        ("agent_ready", "storage_only", False),
        ("storage_only", "agent_ready", False),
        ("pending", "agent_ready", False),
    ],
)
def test_trust_processing_must_match_the_file_block(
    block_processing, trust_processing, consistent
):
    data = copy.deepcopy(FILE_RECORD["data"])
    data["file"]["processing"] = block_processing
    data["trust"] = {**FILE_TRUST, "processing": trust_processing}
    if consistent:
        assert get_file_trust({"data": data}).processing == trust_processing
    else:
        with pytest.raises(MalformedTrustMetadata):
            get_file_trust({"data": data})
        with pytest.raises(MalformedTrustMetadata):
            get_untrusted_fields({"data": data})


@pytest.mark.parametrize("provenance", ["recored", "", "RECORDED"])
def test_an_unknown_provenance_is_not_recognized(provenance):
    record = _with(provenance=provenance)
    assert not get_record_trust(record).recognized
    assert get_untrusted_fields(record) == ["a/b", "body", "subject"]
    assert get_record_trust(_with(provenance="recorded")).recognized
    empty = _with(provenance="unknown", tainted_paths=[], writers={}, sources={})
    assert get_record_trust(empty).recognized
    assert get_untrusted_fields(empty) == []


@pytest.mark.parametrize(
    "changes",
    [
        {},  # the fixture's tainted path, writer and source
        {"writers": {}, "sources": {}},
        {"tainted_paths": [], "sources": {}},
        {"tainted_paths": [], "writers": {}, "sources": {"/body": "x"}},
    ],
    ids=str,
)
def test_unknown_provenance_with_paths_is_malformed(changes):
    # core lists no paths, writers or sources when the writers were not recorded
    record = _with(provenance="unknown", **changes)
    with pytest.raises(MalformedTrustMetadata):
        get_record_trust(record)
    with pytest.raises(MalformedTrustMetadata):
        get_untrusted_fields(record)


@pytest.mark.parametrize("uuid", [None, 123, "", "absent"], ids=str)
@pytest.mark.parametrize("trust", ["absent", None, "x", "ok"], ids=str)
def test_a_default_file_block_without_a_uuid_is_still_a_files_record(uuid, trust):
    # ``file`` with processing marks a files record whatever its uuid, so a
    # missing or malformed uuid or trust fails closed instead of reading as plain
    block = {"processing": "storage_only", "original_filename": "x.pdf"}
    if uuid != "absent":
        block["uuid"] = uuid
    data = {"file": block, "label": "x"}
    if trust != "absent":
        data["trust"] = FILE_TRUST if trust == "ok" else trust
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": data})
    with pytest.raises(MalformedTrustMetadata):
        get_untrusted_fields({"data": data})
    # another key still needs uuid, processing and tainted_paths
    other = {"asset": block, "label": "x"}
    assert get_file_trust({"data": other}) is None


def test_unrecognized_trust_lists_only_real_fields():
    # paths an unrecognized object lists are not read: only data's own fields
    record = _with(
        version=2, tainted_paths=["/ghost"], writers={"/ghost": "x"}, sources={}
    )
    assert get_untrusted_fields(record) == ["a/b", "body", "subject"]
    data = {
        **FILE_RECORD["data"],
        "trust": {**FILE_TRUST, "version": 2, "tainted_paths": ["ghost"]},
    }
    assert get_untrusted_fields({"data": data}) == sorted(FILE_RECORD["data"])


def _file_data(**changes):
    return {**FILE_RECORD["data"], "trust": {**FILE_TRUST, **changes}}


_REGION = FILE_TRUST["redacted"][0]
_FLAG = FILE_TRUST["unreliable"][0]


@pytest.mark.parametrize(
    "data",
    [
        # every field Flux sends is required
        *[
            {**FILE_RECORD["data"], "trust": _without(FILE_TRUST, key)}
            for key in FILE_TRUST
        ],
        *[_file_data(redacted=[_without(_REGION, key)]) for key in _REGION],
        *[_file_data(unreliable=[_without(_FLAG, key)]) for key in _FLAG],
        _file_data(upload=None),
        _file_data(upload=123),
        _file_data(unreliable=[{**_FLAG, "scope": {}}]),
        _file_data(unreliable=[{**_FLAG, "lines": ["3"]}]),
        _file_data(unreliable=[{**_FLAG, "lines": [True]}]),
        _file_data(redacted=[{**_REGION, "boxes": [["0.2"]]}]),
        _file_data(redacted=[{**_REGION, "boxes": [[True]]}]),
        _file_data(redacted=[{**_REGION, "boxes": [[float("inf")]]}]),
        _file_data(redacted=[{**_REGION, "boxes": [[float("nan")]]}]),
        _file_data(redacted=[{**_REGION, "boxes": [{"secret": 1}]}]),
        # a box is [x0, y0, x1, y1], each a fraction of the page
        _file_data(redacted=[{**_REGION, "boxes": [[]]}]),
        _file_data(redacted=[{**_REGION, "boxes": [[0, 1, 0.5]]}]),
        _file_data(redacted=[{**_REGION, "boxes": [[0, 0, 1, 1, 1]]}]),
        _file_data(redacted=[{**_REGION, "boxes": [[0, 0, 1, 1.01]]}]),
        _file_data(unreliable=[{**_FLAG, "boxes": [[-0.1, 0, 1, 1]]}]),
        # pages count from 1, lines from 0
        _file_data(redacted=[{**_REGION, "page": 0}]),
        _file_data(unreliable=[{**_FLAG, "page": -1}]),
        _file_data(unreliable=[{**_FLAG, "lines": [-1]}]),
        # x0 <= x1 and y0 <= y1
        _file_data(redacted=[{**_REGION, "boxes": [[0.9, 0.1, 0.1, 0.2]]}]),
        _file_data(unreliable=[{**_FLAG, "boxes": [[0.1, 0.9, 0.2, 0.1]]}]),
        # scope is line, page or region (or null)
        _file_data(unreliable=[{**_FLAG, "scope": "not-a-scope"}]),
    ],
)
def test_a_missing_or_malformed_file_trust_field_raises(data):
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": data})


def test_box_coordinates_may_be_ints_or_floats():
    data = _file_data(redacted=[{**_REGION, "boxes": [[0, 0.5, 1, 1.0]]}])
    assert get_file_trust({"data": data}).redacted[0].boxes == [[0, 0.5, 1, 1.0]]
    # a zero-width box and a page-scope flag with a line (core writes both)
    flag = {**_FLAG, "scope": "page", "lines": [0], "boxes": [[0.5, 0, 0.5, 1]]}
    assert (
        get_file_trust({"data": _file_data(unreliable=[flag])}).unreliable[0].scope
        == "page"
    )
    data = _file_data(unreliable=[{**_FLAG, "scope": None}])
    assert get_file_trust({"data": data}).unreliable[0].scope is None


@pytest.mark.parametrize(
    "data",
    [
        {**FILE_RECORD["data"], "trust": None},
        {k: v for k, v in FILE_RECORD["data"].items() if k != "trust"},
        {**FILE_RECORD["data"], "trust": {**FILE_TRUST, "tainted_paths": ["/content"]}},
        {
            **FILE_RECORD["data"],
            "trust": {**FILE_TRUST, "tainted_paths": ["file..name"]},
        },
        {**FILE_RECORD["data"], "trust": {**FILE_TRUST, "verdict": None}},
        {**FILE_RECORD["data"], "trust": {**FILE_TRUST, "reasons": None}},
        {**FILE_RECORD["data"], "trust": {**FILE_TRUST, "redacted": None}},
        {**FILE_RECORD["data"], "trust": {**FILE_TRUST, "unreliable": None}},
        {
            **FILE_RECORD["data"],
            "trust": {
                **FILE_TRUST,
                "redacted": [{"page": 1, "reason": "x", "boxes": None}],
                "unreliable": [{"page": 1, "reason": "x", "lines": None}],
            },
        },
        {
            **FILE_RECORD["data"],
            "trust": {**FILE_TRUST, "redacted": [{"page": "1", "reason": "x"}]},
        },
    ],
)
def test_malformed_or_missing_file_trust_raises(data):
    with pytest.raises(MalformedTrustMetadata):
        get_file_trust({"data": data})


def test_unrecognized_file_trust_taints_every_field():
    record = copy.deepcopy(FILE_RECORD)
    record["data"]["trust"]["source"] = "new_source"
    assert get_untrusted_fields(record) == sorted(record["data"])


def test_path_helpers():
    assert pointer_field("/body") == "body"
    assert pointer_field("/a~1b") == "a/b"
    assert pointer_field("/a~0b") == "a~b"
    assert pointer_field("/") == ""
    assert dotted_field("file.original_filename") == "file"
    assert dotted_field("content") == "content"
    for bad in ("body", "/a/b", "/a~", "/a~2", 3):
        with pytest.raises(MalformedTrustMetadata):
            pointer_field(bad)  # type: ignore[arg-type]
    for bad in ("", "/content", ".x", "x.", "a..b", None):
        with pytest.raises(MalformedTrustMetadata):
            dotted_field(bad)  # type: ignore[arg-type]


def test_a_malformed_trust_error_does_not_quote_the_record():
    record = _with(version="secret-ish value")
    with pytest.raises(MalformedTrustMetadata) as caught:
        get_record_trust(record)
    assert "secret-ish" not in str(caught.value)


# -- provenance on writes ----------------------------------------------------------


def _flux(handler):
    client = FluxClient(
        base_url="https://env.fxns.io",
        api_prefix="support",
        auth=SimpleKeyAuth("p", "s"),
    )
    client._transport = HttpTransport(
        config=FoxnoseConfig(base_url="https://env.fxns.io"),
        auth=SimpleKeyAuth("p", "s"),
        retry_config=RetryConfig(attempts=1, backoff_factor=0),
        sync_client=httpx.Client(
            base_url="https://env.fxns.io", transport=httpx.MockTransport(handler)
        ),
    )
    return client


def test_provenance_is_sent_next_to_data():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(201, json={"resource_key": "k"})

    client = _flux(handler)
    provenance = {"untrusted_fields": ["body"], "source": "support-inbox"}
    client.create_resource("tickets", {"body": "x"}, key="t-1", provenance=provenance)
    client.update_resource("tickets", "k", {"body": "y"}, provenance=provenance)
    client.update_resource("tickets", "k", {"body": "z"})
    assert bodies == [
        {"data": {"body": "x"}, "key": "t-1", "provenance": provenance},
        {"data": {"body": "y"}, "provenance": provenance},
        {"data": {"body": "z"}},
    ]


def test_a_missing_path_format_is_malformed():
    record = copy.deepcopy(RECORD)
    del record["_sys"]["trust"]["path_format"]
    with pytest.raises(MalformedTrustMetadata):
        get_record_trust(record)
