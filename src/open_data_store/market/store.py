"""Store binding: the market inputs the recipes need, read from a store at one date (spec §7.4).

Facts (prices, actions, snapshots, fetch log) are read as-of; identifier mappings, the index
calendar, index changes, instrument profiles and catalogue members are read latest, by design.
Each contract is read at its own major (``<name>_v<major>``). No row is filtered by source:
choosing a source is the recipes' ``source=`` / ``precedence=``. A dataset that is not published
on the store yields an empty table with its contract schema, so the binding works on a
store that holds only part of the market data. A store published under an earlier MINOR of a
contract reads with the columns appended since filled with nulls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pyarrow as pa

from open_data_store.contracts.base import Contract
from open_data_store.contracts.standard.market import (
    CATALOG_MEMBERS,
    CORPORATE_ACTIONS,
    FETCH_LOG,
    INDEX_CALENDAR,
    INDEX_CHANGES,
    INDEX_SNAPSHOTS,
    INSTRUMENT_IDENTIFIERS,
    INSTRUMENT_PROFILES,
    PRICES,
)
from open_data_store.reader.api import Store, UnknownDataset

__all__ = ["MarketInputs", "load_market_inputs"]

_PUBLISHER_COLUMNS = ("entity_id", "batch_id")


@dataclass(frozen=True)
class MarketInputs:
    prices: pa.Table
    actions: pa.Table
    snapshots: pa.Table
    identifiers: pa.Table
    fetch_log: pa.Table
    calendar: pa.Table = field(default_factory=INDEX_CALENDAR.schema.empty_table)
    changes: pa.Table = field(default_factory=INDEX_CHANGES.schema.empty_table)
    profiles: pa.Table = field(default_factory=INSTRUMENT_PROFILES.schema.empty_table)
    catalog_members: pa.Table = field(default_factory=CATALOG_MEMBERS.schema.empty_table)


def _read(
    store: Store,
    contract: Contract,
    as_of: datetime,
) -> pa.Table:
    dataset = contract.table_name
    try:
        published = store.is_published(dataset)
    except UnknownDataset:
        published = False
    if not published:
        return contract.schema.empty_table()
    table = store.read_asof(dataset, as_of)
    table = table.drop_columns([c for c in _PUBLISHER_COLUMNS if c in table.column_names])
    # a store published under an earlier MINOR lacks the nullable columns appended since: null-fill
    for col in contract.columns:
        if col.name not in table.column_names:
            if not col.nullable:
                raise ValueError(
                    f"{dataset}: required column {col.name!r} of contract {contract.name} "
                    f"{contract.version} is missing from the published table"
                )
            table = table.append_column(
                pa.field(col.name, col.type, nullable=True), pa.nulls(table.num_rows, col.type)
            )
    return table.select(contract.schema.names).cast(contract.schema)


def load_market_inputs(
    store: Store,
    *,
    as_of: datetime,
    identifiers_as_of: datetime | None = None,
) -> MarketInputs:
    """Read the market inputs of ``store`` as known at ``as_of`` (tz-aware).

    Prices, actions, snapshots and the fetch log are read as-of; identifiers, the index calendar,
    index changes, instrument profiles and catalogue members are read latest: at
    ``identifiers_as_of`` (tz-aware), default now (UTC); pass it to reproduce a read. Each
    contract is read at its own major. No row is filtered by source: choosing a source is the
    recipes' ``source=`` / ``precedence=``.
    ``entity_id`` and ``batch_id`` are dropped, so every table follows its contract schema
    (empty and non-empty tables have the same schema; a dataset approved but not
    yet published, or not approved, gives an empty table).

    Only the latest vintage knowable at ``as_of`` is kept per key, so call the recipes with the same
    ``as_of`` as this load."""
    for name, value in (("as_of", as_of), ("identifiers_as_of", identifiers_as_of)):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError(f"{name} must be a timezone-aware datetime")
    now = identifiers_as_of or datetime.now(UTC)
    return MarketInputs(
        prices=_read(store, PRICES, as_of),
        actions=_read(store, CORPORATE_ACTIONS, as_of),
        snapshots=_read(store, INDEX_SNAPSHOTS, as_of),
        identifiers=_read(store, INSTRUMENT_IDENTIFIERS, now),
        fetch_log=_read(store, FETCH_LOG, as_of),
        calendar=_read(store, INDEX_CALENDAR, now),
        changes=_read(store, INDEX_CHANGES, now),
        profiles=_read(store, INSTRUMENT_PROFILES, now),
        catalog_members=_read(store, CATALOG_MEMBERS, now),
    )
