"""Typed, non-executable file mutation contracts for DOC-21 M0."""

from __future__ import annotations
from dataclasses import dataclass
import re
import unicodedata

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_FP = re.compile(r"fp-v1:sha256:[0-9a-f]{64}\Z")


def _identifier(value: str, name: str) -> None:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"invalid {name}")


def validate_relative_path(relative_path: str) -> str:
    if not isinstance(relative_path, str):
        raise TypeError("relative_path must be str")
    if not relative_path or len(relative_path.encode("utf-8")) > 4096:
        raise ValueError("relative_path length out of range")
    if unicodedata.normalize("NFC", relative_path) != relative_path:
        raise ValueError("relative_path must be NFC")
    if (
        "\0" in relative_path
        or "\\" in relative_path
        or relative_path.startswith("/")
        or relative_path.endswith("/")
    ):
        raise ValueError("invalid relative_path")
    parts = relative_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("invalid relative_path segment")
    return relative_path


@dataclass(frozen=True)
class CreateFile:
    root_id: str
    relative_path: str
    expected_absent: bool
    draft_id: str
    mode: int

    def __post_init__(self) -> None:
        _identifier(self.root_id, "root_id")
        _identifier(self.draft_id, "draft_id")
        validate_relative_path(self.relative_path)
        if self.expected_absent is not True:
            raise ValueError("expected_absent must be true")
        if (
            isinstance(self.mode, bool)
            or not isinstance(self.mode, int)
            or not 0 <= self.mode <= 0o777
        ):
            raise ValueError("invalid mode")


@dataclass(frozen=True)
class ReplaceFile:
    root_id: str
    relative_path: str
    expected_fingerprint: str
    draft_id: str
    preserve_metadata: bool = True

    def __post_init__(self) -> None:
        _identifier(self.root_id, "root_id")
        _identifier(self.draft_id, "draft_id")
        validate_relative_path(self.relative_path)
        if not isinstance(self.expected_fingerprint, str) or not _FP.fullmatch(
            self.expected_fingerprint
        ):
            raise ValueError("invalid fingerprint")
        if self.preserve_metadata is not True:
            raise ValueError("preserve_metadata must be true")


@dataclass(frozen=True)
class DeleteFile:
    root_id: str
    relative_path: str
    expected_fingerprint: str

    def __post_init__(self) -> None:
        _identifier(self.root_id, "root_id")
        validate_relative_path(self.relative_path)
        if not isinstance(self.expected_fingerprint, str) or not _FP.fullmatch(
            self.expected_fingerprint
        ):
            raise ValueError("invalid fingerprint")
