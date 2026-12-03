"""Typed trust metadata of Flux records.

Flux reads return plain mappings. These helpers read the trust metadata they carry:

- ``_sys.trust`` on a record of a collection with guardrails in ``provenance`` or
  ``screened`` mode, when the Flux API's ``trust_delivery`` is ``metadata``;
- ``data.trust`` on a record of a files collection.

A record without trust metadata says nothing about whether it can be trusted: the
collection may have guardrails off, or the API may not deliver the metadata.
Trust metadata that is present but malformed raises :class:`MalformedTrustMetadata`;
treat that record as untrusted.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Annotated, Any, List, Literal, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    AfterValidator,
    Field,
    model_validator,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
)

__all__ = [
    "FileContentFlag",
    "FileContentTrust",
    "FileRegion",
    "MalformedTrustMetadata",
    "RecordTrust",
    "get_file_trust",
    "get_record_trust",
    "dotted_field",
    "get_untrusted_fields",
    "pointer_field",
]

RECORD_TRUST_SOURCE = "record_write"
FILE_TRUST_SOURCE = "end_user_upload"
FILE_VERDICTS = ("clean", "suspicious")
PROVENANCE_STATES = ("recorded", "unknown")
FILE_PROCESSING = ("agent_ready", "storage_only")
FLAG_SCOPES = ("line", "page", "region")
# The key of a collection's file block unless the collection names it otherwise.
DEFAULT_FILE_BLOCK_KEY = "file"

# A top-level JSON Pointer (RFC 6901): "/" then a token where "~" is only "~0" or "~1".
_TOP_LEVEL_POINTER = re.compile(r"/(?:[^/~]|~[01])*")


def _fraction(value: float) -> float:
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("not a fraction of the page")
    return value


# A box coordinate: a fraction of the page width or height, as an int or a float,
# never a bool, a string or inf/nan.
_Coordinate = Annotated[Union[StrictInt, StrictFloat], AfterValidator(_fraction)]


def _ordered(box: List[float]) -> List[float]:
    if box[0] > box[2] or box[1] > box[3]:
        raise ValueError("not an [x0, y0, x1, y1] box")
    return box


# A box: [x0, y0, x1, y1], with x0 <= x1 and y0 <= y1.
_Box = Annotated[
    List[_Coordinate], Field(min_length=4, max_length=4), AfterValidator(_ordered)
]
_Page = Annotated[StrictInt, Field(ge=1)]
_Line = Annotated[StrictInt, Field(ge=0)]


class MalformedTrustMetadata(ValueError):
    """A record carries trust metadata that cannot be read. Treat it as untrusted."""


class _TrustModel(BaseModel):
    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)


def pointer_field(pointer: str) -> str:
    """The field a top-level JSON Pointer names: ``/body`` is ``body``, ``/a~1b`` is ``a/b``.

    Raises:
        MalformedTrustMetadata: The value is not a top-level JSON Pointer.
    """
    if not isinstance(pointer, str) or not _TOP_LEVEL_POINTER.fullmatch(pointer):
        raise MalformedTrustMetadata("a tainted path is not a top-level JSON Pointer")
    return pointer[1:].replace("~1", "/").replace("~0", "~")


def dotted_field(path: str) -> str:
    """The top-level field a dotted files path names: ``file.original_filename`` is ``file``.

    Raises:
        MalformedTrustMetadata: The value is not a dotted path of non-empty segments.
    """
    if (
        not isinstance(path, str)
        or not path
        or path.startswith("/")
        or any(not part for part in path.split("."))
    ):
        raise MalformedTrustMetadata("a files tainted path is not a dotted path")
    return path.split(".", 1)[0]


class RecordTrust(_TrustModel):
    """The guardrails trust object of a record (``_sys.trust``).

    ``tainted_paths`` are JSON Pointers relative to the record's ``data``;
    ``writers`` and ``sources`` are keyed by them. ``verdict`` and ``reasons`` are set
    on a revision that was screened.
    """

    version: StrictInt
    source: StrictStr
    provenance: StrictStr
    screened: StrictBool
    verdict: StrictStr | None = None
    reasons: list[StrictStr] | None = None
    path_format: StrictStr
    tainted_paths: list[StrictStr]
    writers: dict[StrictStr, StrictStr]
    sources: dict[StrictStr, StrictStr]

    @model_validator(mode="after")
    def _consistent(self) -> RecordTrust:
        # A screened revision carries verdict and reasons together (absent, never
        # null), and ``screened`` only with them; one alone is truncated.
        sent = self.model_fields_set
        if ("verdict" in sent and self.verdict is None) or (
            "reasons" in sent and self.reasons is None
        ):
            raise ValueError("verdict and reasons are absent or set")
        if (self.verdict is None) != (self.reasons is None):
            raise ValueError("verdict and reasons come together")
        if self.screened and self.verdict is None:
            raise ValueError("a screened object has a verdict")
        # One writer per tainted path; a source only for a tainted path.
        tainted = set(self.tainted_paths)
        if set(self.writers) != tainted or not set(self.sources) <= tainted:
            raise ValueError("writers and sources are keyed by the tainted paths")
        # Writers not recorded: no path is known to be tainted (and so, by the
        # check above, no writer or source).
        if self.provenance == "unknown" and self.tainted_paths:
            raise ValueError("an object of unknown provenance lists no paths")
        return self

    @property
    def recognized(self) -> bool:
        """Whether this SDK knows the object's version, source, provenance, path
        format and verdict.

        Treat a record whose trust is not recognized as untrusted as a whole.
        """
        return (
            self.version == 1
            and self.source == RECORD_TRUST_SOURCE
            and self.path_format == "json_pointer"
            and (self.verdict is None or self.verdict in FILE_VERDICTS)
            and self.provenance in PROVENANCE_STATES
        )

    @property
    def tainted_fields(self) -> list[str]:
        """The top-level ``data`` fields that hold untrusted values, sorted."""
        return sorted({pointer_field(path) for path in self.tainted_paths})

    def _check_paths(self) -> None:
        for path in [*self.tainted_paths, *self.writers, *self.sources]:
            pointer_field(path)


class FileRegion(_TrustModel):
    """A region withheld from a page's text and painted over in its image."""

    page: _Page
    reason: StrictStr
    boxes: List[_Box]


class FileContentFlag(FileRegion):
    """Delivered text that is flagged as unreliable."""

    scope: Literal["line", "page", "region"] | None
    lines: List[_Line]


class FileContentTrust(_TrustModel):
    """The trust object of a files record (``data.trust``).

    Everything file-derived is untrusted. ``tainted_paths`` are dotted paths of the
    record (``content``, ``file.original_filename``), plus fields guardrails mark.
    Every field is always sent; a missing one makes the object malformed.
    """

    version: StrictInt
    source: StrictStr
    upload: StrictStr
    verdict: StrictStr
    reasons: list[StrictStr]
    processing: StrictStr
    redacted: list[FileRegion]
    unreliable: list[FileContentFlag]
    tainted_paths: list[StrictStr]

    @property
    def recognized(self) -> bool:
        """Whether this SDK knows the object's version, source, verdict and processing."""
        return (
            self.version == 1
            and self.source == FILE_TRUST_SOURCE
            and self.verdict in FILE_VERDICTS
            and self.processing in FILE_PROCESSING
        )

    @property
    def tainted_fields(self) -> list[str]:
        """The top-level ``data`` fields that hold untrusted values, sorted."""
        return sorted({dotted_field(path) for path in self.tainted_paths})

    def _check_paths(self) -> None:
        for path in self.tainted_paths:
            dotted_field(path)


def _parse(model: type[BaseModel], value: Any, where: str) -> Any:
    if not isinstance(value, Mapping):
        raise MalformedTrustMetadata(f"{where} is not an object")
    try:
        parsed = model.model_validate(dict(value))
    except ValidationError:
        raise MalformedTrustMetadata(f"{where} is malformed") from None
    parsed._check_paths()
    return parsed


def get_record_trust(record: Mapping[str, Any]) -> RecordTrust | None:
    """Read a record's guardrails trust object (``_sys.trust``).

    Returns:
        ``None`` when the record carries none.

    Raises:
        MalformedTrustMetadata: ``_sys.trust`` is present but cannot be read.
    """
    sys_block = record.get("_sys") if isinstance(record, Mapping) else None
    if not isinstance(sys_block, Mapping) or "trust" not in sys_block:
        return None
    return _parse(RecordTrust, sys_block["trust"], "_sys.trust")


def _file_blocks(data: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    # The objects of ``data`` that are a file block on their own: ``file`` (the
    # default key) with ``processing``, which a storage-only block also has (a
    # missing ``uuid`` then leaves ``upload`` unbound: malformed, not skipped), or
    # one under any key with the ``uuid`` and ``tainted_paths`` an agent-ready block
    # adds. A customer component elsewhere with only ``uuid`` and ``processing`` is
    # not a file block.
    return [
        value
        for key, value in data.items()
        if isinstance(value, Mapping)
        and "processing" in value
        and (
            key == DEFAULT_FILE_BLOCK_KEY
            or ("uuid" in value and "tainted_paths" in value)
        )
    ]


def _bound_block(data: Mapping[str, Any], upload: Any) -> Mapping[str, Any] | None:
    # The object of ``data`` with ``processing`` whose string ``uuid`` is
    # ``upload``: the block ``data.trust`` names, under any key (a storage-only
    # block under the collection's own key has no tainted_paths).
    if not isinstance(upload, str) or not upload:
        return None
    for key, value in data.items():
        if (
            key != "trust"
            and isinstance(value, Mapping)
            and "processing" in value
            and value.get("uuid") == upload
        ):
            return value
    return None


def _is_files_record(data: Mapping[str, Any]) -> bool:
    # A files record is known by a ``data.trust`` with source ``end_user_upload``,
    # by a file block, or by an object that ``data.trust.upload`` names. A
    # customer field named ``trust`` alone does not make one.
    trust = data.get("trust")
    return (
        (isinstance(trust, Mapping) and trust.get("source") == FILE_TRUST_SOURCE)
        or bool(_file_blocks(data))
        or (
            isinstance(trust, Mapping)
            and _bound_block(data, trust.get("upload")) is not None
        )
    )


def get_file_trust(record: Mapping[str, Any]) -> FileContentTrust | None:
    """Read the trust object of a files record (``data.trust``).

    A files record is one whose ``data.trust`` has source ``end_user_upload``, or
    whose ``data`` holds its file block: ``file`` with ``processing``, an object
    under another key with ``uuid``, ``processing`` and ``tainted_paths``, or an object with ``processing`` whose ``uuid`` is
    ``data.trust.upload``. ``upload`` names the uuid of the file block, which a
    files record always has, and ``processing`` is ``agent_ready`` exactly when
    the block's is.

    Returns:
        ``None`` when the record is not a files record.

    Raises:
        MalformedTrustMetadata: The record is a files record and its ``trust`` is
            missing or cannot be read.
    """
    data = record.get("data") if isinstance(record, Mapping) else None
    if not isinstance(data, Mapping) or not _is_files_record(data):
        return None
    if "trust" not in data:
        raise MalformedTrustMetadata("a files record has no data.trust")
    trust = _parse(FileContentTrust, data["trust"], "data.trust")
    block = _bound_block(data, trust.upload)
    if block is None:
        raise MalformedTrustMetadata("data.trust.upload is not a file block's uuid")
    # Flux reports agent_ready exactly when the block is agent_ready (a processing
    # this SDK does not know is left to ``recognized``).
    if trust.processing in FILE_PROCESSING and (
        (block["processing"] == "agent_ready") != (trust.processing == "agent_ready")
    ):
        raise MalformedTrustMetadata(
            "data.trust.processing disagrees with the file block"
        )
    return trust


def get_untrusted_fields(record: Mapping[str, Any]) -> list[str]:
    """The record's top-level ``data`` fields that hold untrusted values, sorted.

    The union of what ``_sys.trust`` and a files record's ``data.trust`` list. When
    either is present but not recognized, every ``data`` field is returned (and
    none of the paths it lists, which are not read).

    Raises:
        MalformedTrustMetadata: Trust metadata is present but cannot be read.
    """
    fields: set[str] = set()
    data = record.get("data") if isinstance(record, Mapping) else None
    all_fields = set(data) if isinstance(data, Mapping) else set()
    for trust in (get_record_trust(record), get_file_trust(record)):
        if trust is None:
            continue
        if not trust.recognized:
            return sorted(all_fields)
        fields.update(trust.tainted_fields)
    return sorted(fields)
