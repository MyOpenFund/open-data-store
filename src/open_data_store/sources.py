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
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import entry_points
from typing import Literal

import pyarrow as pa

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


def sources_table(infos: Iterable[SourceInfo], *, known_at: datetime) -> pa.Table:
    """Declarations as a batch of the ``sources`` contract, all stamped with ``known_at``.

    valid_date is known_at's UTC date; known_at_kind is "collected"; source_doc_id is null.
    """
    from datetime import UTC

    from open_data_store.contracts.standard.sources import SOURCES

    if known_at.tzinfo is None or known_at.utcoffset() is None:
        raise ValueError("known_at must be timezone-aware")
    valid = known_at.astimezone(UTC).date()
    rows = [
        {
            "licence": i.licence,
            "terms_url": i.terms_url,
            "attribution": i.attribution,
            "redistribution": i.redistribution,
            "public_display": i.public_display,
            "ml_training": i.ml_training,
            "origin": i.origin,
            "valid_date": valid,
            "known_at": known_at,
            "known_at_kind": "collected",
            "source_code": i.code,
            "source_doc_id": None,
        }
        for i in infos
    ]
    return pa.Table.from_pylist(rows, schema=SOURCES.schema)


def infos_from_table(table: pa.Table) -> dict[str, SourceInfo]:
    """{code: SourceInfo} from ``sources`` rows; the latest known_at per code wins."""
    latest: dict[str, tuple[datetime, dict]] = {}
    for row in table.to_pylist():
        code = row["source_code"]
        if code not in latest or row["known_at"] > latest[code][0]:
            latest[code] = (row["known_at"], row)
    return {
        code: SourceInfo(
            code,
            r["licence"],
            terms_url=r["terms_url"] or "",
            attribution=r["attribution"] or "",
            redistribution=r["redistribution"],
            public_display=r["public_display"],
            ml_training=r["ml_training"],
            origin=r["origin"],
        )
        for code, (_, r) in latest.items()
    }


def published_sources(store, *, as_of: datetime | None = None) -> dict[str, SourceInfo]:
    """The declarations stored in the ``sources`` dataset, latest per code as known at ``as_of``
    (default now, UTC). Empty when the dataset is not approved or not yet published."""
    from datetime import UTC

    from open_data_store.contracts.standard.sources import SOURCES
    from open_data_store.reader.api import UnknownDataset

    if as_of is not None and (as_of.tzinfo is None or as_of.utcoffset() is None):
        raise ValueError("as_of must be a timezone-aware datetime")
    dataset = SOURCES.table_name
    try:
        if not store.is_published(dataset):
            return {}
    except UnknownDataset:
        return {}
    table = store.read_asof(dataset, as_of or datetime.now(UTC))
    return infos_from_table(table.select(SOURCES.schema.names))


def describe_sources(store=None, *, present: Iterable[str] = ()) -> dict[str, SourceInfo | None]:
    """Declarations by code: installed adapters' (``discover_sources``), overridden by the stored
    ones when a ``store`` is given. Each code in ``present`` that nobody declares maps to None."""
    out: dict[str, SourceInfo | None] = dict(discover_sources())
    if store is not None:
        out.update(published_sources(store))
    for code in present:
        out.setdefault(code, None)
    return out
