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

import re
from collections.abc import Mapping
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    StrictBool,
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

# A top-level JSON Pointer (RFC 6901): "/" then a token where "~" is only "~0" or "~1".
_TOP_LEVEL_POINTER = re.compile(r"/(?:[^/~]|~[01])*")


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
    provenance: StrictStr | None = None
    screened: StrictBool = False
    verdict: StrictStr | None = None
    reasons: list[StrictStr] | None = None
    path_format: StrictStr | None = None
    tainted_paths: list[StrictStr]
    writers: dict[StrictStr, StrictStr] = {}
    sources: dict[StrictStr, StrictStr] = {}

    @property
    def recognized(self) -> bool:
        """Whether this SDK knows the object's version and source.

        Treat a record whose trust is not recognized as untrusted as a whole.
        """
        return (
            self.version == 1
            and self.source == RECORD_TRUST_SOURCE
            and self.path_format == "json_pointer"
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

    page: StrictInt
    reason: StrictStr
    boxes: list[list[float]] = []


class FileContentFlag(FileRegion):
    """Delivered text that is flagged as unreliable."""

    scope: StrictStr | None = None
    lines: list[StrictInt] = []


class FileContentTrust(_TrustModel):
    """The trust object of a files record (``data.trust``).

    Everything file-derived is untrusted. ``tainted_paths`` are dotted paths of the
    record (``content``, ``file.original_filename``), plus fields guardrails mark.
    """

    version: StrictInt
    source: StrictStr
    upload: StrictStr | None = None
    verdict: StrictStr
    reasons: list[StrictStr] = []
    processing: StrictStr
    redacted: list[FileRegion] = []
    unreliable: list[FileContentFlag] = []
    tainted_paths: list[StrictStr]

    @property
    def recognized(self) -> bool:
        """Whether this SDK knows the object's version and source."""
        return self.version == 1 and self.source == FILE_TRUST_SOURCE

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


def _is_files_record(data: Mapping[str, Any]) -> bool:
    # The file block's key is the collection's own (``file`` by default), so a
    # files record is known by the block's shape, or by its ``data.trust``.
    trust = data.get("trust")
    if isinstance(trust, Mapping) and trust.get("source") == FILE_TRUST_SOURCE:
        return True
    return any(
        isinstance(value, Mapping) and "uuid" in value and "processing" in value
        for value in data.values()
    )


def get_file_trust(record: Mapping[str, Any]) -> FileContentTrust | None:
    """Read the trust object of a files record (``data.trust``).

    A files record is one whose ``data`` holds a file block (an object with
    ``uuid`` and ``processing``, under the collection's own key) or a ``data.trust``
    with source ``end_user_upload``.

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
    return _parse(FileContentTrust, data["trust"], "data.trust")


def get_untrusted_fields(record: Mapping[str, Any]) -> list[str]:
    """The record's top-level ``data`` fields that hold untrusted values, sorted.

    The union of what ``_sys.trust`` and a files record's ``data.trust`` list. When
    either is present but not recognized, every ``data`` field is returned.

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
            return sorted(all_fields | set(trust.tainted_fields))
        fields.update(trust.tainted_fields)
    return sorted(fields)
