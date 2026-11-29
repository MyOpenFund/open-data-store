"""Source registry: a descriptive declaration per data source (market-data spec §13, Chantier 2 §1).

A declaration states a source's licence terms and where it comes from; it never gates anything.
Readers do not filter rows by source: one owner per install, and what that owner may do with a
source's data is theirs to judge from the declaration. The flags ``redistribution``,
``public_display`` and ``ml_training`` are nullable: ``None`` means "not stated".

Sources are declared through the "open_data_store.sources" entry-point group; each entry point is a
callable returning a list of SourceInfo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Literal

from open_data_store.contracts.base import ContractError

GROUP = "open_data_store.sources"
SOURCE_CODE_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,62}")
ORIGINS = ("adapter", "file", "operator")
TRUE_WORDS = frozenset({"true", "yes", "1"})
FALSE_WORDS = frozenset({"false", "no", "0"})


@dataclass(frozen=True)
class SourceInfo:
    code: str
    licence: str
    terms_url: str = ""
    attribution: str = ""
    redistribution: bool | None = None
    public_display: bool | None = None
    ml_training: bool | None = None
    origin: Literal["adapter", "file", "operator"] = "adapter"

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not SOURCE_CODE_PATTERN.fullmatch(self.code):
            raise ContractError(
                f"source code must match {SOURCE_CODE_PATTERN.pattern!r} (lowercase, no "
                f"surrounding spaces, at most 63 characters), got {self.code!r}"
            )
        if not isinstance(self.licence, str) or not self.licence.strip():
            raise ContractError(f"source {self.code!r}: licence must not be empty")
        if self.origin not in ORIGINS:
            raise ContractError(
                f"source {self.code!r}: origin must be one of {ORIGINS}, got {self.origin!r}"
            )


def parse_flag(value: object) -> bool | None:
    """Read a nullable licence flag: a bool, or text (``TRUE_WORDS`` / ``FALSE_WORDS``, any case);
    empty text and ``None`` mean "not stated" (None). Anything else raises ValueError."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        word = value.strip().lower()
        if not word:
            return None
        if word in TRUE_WORDS:
            return True
        if word in FALSE_WORDS:
            return False
    raise ValueError(
        f"cannot read {value!r} as a flag: use one of {sorted(TRUE_WORDS)}, "
        f"{sorted(FALSE_WORDS)} or leave it empty"
    )


def discover_sources(extra: list[SourceInfo] | None = None) -> dict[str, SourceInfo]:
    """Return {code: SourceInfo} for every installed source.

    The same code declared twice with different content is a ContractError.
    """
    found: list[SourceInfo] = []
    for ep in entry_points(group=GROUP):
        found.extend(ep.load()())
    found.extend(extra or [])
    out: dict[str, SourceInfo] = {}
    for s in found:
        if s.code in out and out[s.code] != s:
            raise ContractError(f"source {s.code!r} declared twice with different definitions")
        out[s.code] = s
    return out
