import dataclasses
from datetime import date, datetime

import pytest
from conftest import NOW, identifier_row, price_row, snapshot_row, table, ts
from test_publisher import declare, land

from open_data_store.contracts.standard.market import (
    CATALOG_MEMBERS,
    CORPORATE_ACTIONS,
    FETCH_LOG,
    INDEX_CALENDAR,
    INDEX_CHANGES,
    INDEX_SNAPSHOTS,
    INSTRUMENT_IDENTIFIERS,
    INSTRUMENT_PROFILES,
    MARKET_CONTRACTS,
    PRICES,
)
from open_data_store.contracts.standard.sources import SOURCES
from open_data_store.market.store import MarketInputs, load_market_inputs
from open_data_store.publisher import approve_contract, publish_pending
from open_data_store.reader import Store
from open_data_store.writer import write_batch

LATE = ts("2026-06-01T00:00:00")


@pytest.fixture
def store(approved):
    for c in (PRICES, INDEX_SNAPSHOTS, INSTRUMENT_IDENTIFIERS):
        approve_contract(approved, c, "test")
    declare(approved, "massive", "vendr", "srcx", "mapper")
    land(
        approved,
        PRICES,
        [price_row(), price_row(source_code="vendr", source_symbol="VND", close=7.0)],
    )
    land(approved, INSTRUMENT_IDENTIFIERS, [identifier_row()], run_id="r2")
    land(approved, INDEX_SNAPSHOTS, [snapshot_row()], run_id="r3")
    assert publish_pending(approved, now=NOW).exit_code == 0
    s = Store.open(approved)
    yield s
    s.close()


def test_binding_reads_published_rows_of_every_source(store):
    got = load_market_inputs(store, as_of=LATE)
    assert isinstance(got, MarketInputs)
    assert sorted(got.prices.column("source_code").to_pylist()) == ["massive", "vendr"]
    assert got.snapshots.num_rows == 1
    assert got.identifiers.column("id_value").to_pylist() == ["srcx:TOKA"]


def test_facts_respect_as_of_and_identifiers_are_latest(store):
    before = load_market_inputs(store, as_of=ts("2025-06-01T00:00:00"))
    assert before.prices.num_rows == 0
    assert before.identifiers.num_rows == 1  # mapping read latest, whatever as_of


def test_unpublished_dataset_gives_an_empty_table_with_the_contract_schema(store):
    got = load_market_inputs(store, as_of=LATE)
    assert got.actions.num_rows == 0
    assert got.actions.schema.equals(CORPORATE_ACTIONS.schema)
    assert got.fetch_log.num_rows == 0


def test_publisher_columns_are_dropped(store):
    got = load_market_inputs(store, as_of=LATE)
    for t in (got.prices, got.snapshots, got.identifiers):
        assert "entity_id" not in t.column_names
        assert "batch_id" not in t.column_names
    for t, c in ((got.prices, PRICES), (got.snapshots, INDEX_SNAPSHOTS)):
        assert t.schema.names == c.schema.names
        assert t.schema.types == c.schema.types


def test_inputs_are_frozen(store):
    got = load_market_inputs(store, as_of=LATE)
    with pytest.raises(dataclasses.FrozenInstanceError):
        got.prices = got.actions  # type: ignore[misc]


def test_approved_but_unpublished_datasets_give_empty_tables(approved):
    for c in MARKET_CONTRACTS:
        approve_contract(approved, c, "test")
    with Store.open(approved) as s:
        got = load_market_inputs(s, as_of=LATE)
    for t, c in (
        (got.prices, PRICES),
        (got.actions, CORPORATE_ACTIONS),
        (got.snapshots, INDEX_SNAPSHOTS),
        (got.identifiers, INSTRUMENT_IDENTIFIERS),
        (got.fetch_log, FETCH_LOG),
    ):
        assert t.num_rows == 0
        assert t.schema.equals(c.schema)


def test_empty_and_non_empty_tables_share_the_contract_schema(store):
    got = load_market_inputs(store, as_of=LATE)
    assert got.prices.num_rows == 2
    assert got.prices.schema.equals(PRICES.schema)
    assert got.snapshots.schema.equals(INDEX_SNAPSHOTS.schema)
    assert load_market_inputs(store, as_of=ts("2025-06-01T00:00:00")).prices.schema.equals(
        PRICES.schema
    )


def test_naive_as_of_is_rejected(store):
    with pytest.raises(ValueError, match="as_of"):
        load_market_inputs(store, as_of=datetime(2026, 6, 1))
    with pytest.raises(ValueError, match="identifiers_as_of"):
        load_market_inputs(store, as_of=LATE, identifiers_as_of=datetime(2026, 6, 1))


def test_identifiers_as_of_reproduces_a_read(store):
    assert load_market_inputs(store, as_of=LATE, identifiers_as_of=NOW).identifiers.num_rows == 1
    early = ts("2020-01-01T00:00:00")
    assert load_market_inputs(store, as_of=LATE, identifiers_as_of=early).identifiers.num_rows == 0


def test_no_source_is_filtered_in_snapshots_and_identifiers(approved):
    for c in (INDEX_SNAPSHOTS, INSTRUMENT_IDENTIFIERS):
        approve_contract(approved, c, "test")
    declare(approved, "srcx", "vendr", "mapper")
    land(approved, INDEX_SNAPSHOTS, [snapshot_row(), snapshot_row(source_code="vendr")])
    land(
        approved,
        INSTRUMENT_IDENTIFIERS,
        [identifier_row(), identifier_row(source_code="vendr", id_value="vendr:TOKA")],
        run_id="r2",
    )
    assert publish_pending(approved, now=NOW).exit_code == 0
    with Store.open(approved) as s:
        got = load_market_inputs(s, as_of=LATE)
    assert got.snapshots.num_rows == 2
    assert got.identifiers.num_rows == 2


def test_every_declared_source_is_read(approved):
    approve_contract(approved, PRICES, "test")
    declare(approved, "massive", "ghost")
    land(approved, PRICES, [price_row(), price_row(source_code="ghost", source_symbol="GHO")])
    assert publish_pending(approved, now=NOW).exit_code == 0
    with Store.open(approved) as s:
        got = load_market_inputs(s, as_of=LATE)
    assert sorted(got.prices.column("source_code").to_pylist()) == ["ghost", "massive"]


def test_identifier_rows_naming_any_source_are_read(approved):
    approve_contract(approved, INSTRUMENT_IDENTIFIERS, "test")
    declare(approved, "srcx", "mapper")
    # Both rows are stamped by the mapper; the second maps a symbol of another source.
    land(
        approved,
        INSTRUMENT_IDENTIFIERS,
        [identifier_row(), identifier_row(id_value="vendr:VND")],
    )
    assert publish_pending(approved, now=NOW).exit_code == 0
    with Store.open(approved) as s:
        got = load_market_inputs(s, as_of=LATE)
    assert sorted(got.identifiers.column("id_value").to_pylist()) == ["srcx:TOKA", "vendr:VND"]


def test_each_contract_is_read_at_its_own_major(approved):
    approve_contract(approved, PRICES, "test")
    declare(approved, "massive")
    land(approved, PRICES, [price_row()])
    assert publish_pending(approved, now=NOW).exit_code == 0
    # An approved, unpublished later major must not hide the published v1 rows.
    approve_contract(approved, dataclasses.replace(PRICES, version="2.0.0"), "test")
    with Store.open(approved) as s:
        got = load_market_inputs(s, as_of=LATE)
    assert got.prices.column("source_code").to_pylist() == ["massive"]


def test_load_market_inputs_returns_every_source(approved):
    approve_contract(approved, PRICES, "test")
    declare(approved, "massive", "my_broker")
    land(
        approved,
        PRICES,
        [
            price_row(),
            price_row(source_code="my_broker", source_symbol="MYB"),
            price_row(source_code="legacy", source_symbol="LEG"),
        ],
    )
    # "legacy" is undeclared: such rows predate 0.3.0, so publish with the check switched off.
    legacy = {
        (c.name, c.major): dataclasses.replace(c, requires_declared_source=False)
        for c in MARKET_CONTRACTS
    }
    legacy[(SOURCES.name, SOURCES.major)] = SOURCES
    assert publish_pending(approved, now=NOW, contracts=legacy).exit_code == 0
    with Store.open(approved) as s:
        got = load_market_inputs(s, as_of=LATE)
    assert sorted(got.prices.column("source_code").to_pylist()) == [
        "legacy",
        "massive",
        "my_broker",
    ]


def _calendar_row(**over):
    base = dict(
        index_code="idx1",
        event_type="review",
        last_old_session=date(2026, 12, 18),
        announce_date=None,
        status="verified",
        reference=None,
        is_active=True,
        known_at_basis="announce_date",
        valid_date=date(2026, 12, 21),
        known_at=ts("2026-12-01T00:00:00"),
        known_at_kind="published",
        source_code="srcx",
        source_doc_id=None,
    )
    base.update(over)
    return base


def _changes_row(**over):
    base = dict(
        index_code="idx1",
        snapshot_source_code="srcx",
        source_symbol="TOKA",
        change="add",
        reason=None,
        reference=None,
        evidence_source="doc",
        is_active=True,
        known_at_basis="announce_date",
        valid_date=date(2026, 12, 21),
        known_at=ts("2026-12-01T00:00:00"),
        known_at_kind="published",
        source_code="srcx",
        source_doc_id=None,
    )
    base.update(over)
    return base


def _latest_store(approved, contract, row):
    for c in (INDEX_SNAPSHOTS, contract):
        approve_contract(approved, c, "test")
    declare(approved, "srcx")
    later = ts("2026-12-02T00:00:00")
    for run_id, c, rows in (
        ("r1", INDEX_SNAPSHOTS, [snapshot_row(known_at=ts("2026-12-01T00:00:00"))]),
        ("r2", contract, [row]),
    ):
        write_batch(
            c,
            table(c, rows),
            landing_root=approved.landing,
            run_id=run_id,
            producer="test",
            now=later,
        )
    assert publish_pending(approved, now=later).exit_code == 0
    return Store.open(approved)


def test_calendar_read_latest_not_as_of(approved):
    with _latest_store(approved, INDEX_CALENDAR, _calendar_row()) as s:
        got = load_market_inputs(
            s, as_of=ts("2020-01-01T00:00:00"), identifiers_as_of=ts("2026-12-02T00:00:00")
        )
    assert got.calendar.num_rows == 1
    assert got.calendar.schema.equals(INDEX_CALENDAR.schema)
    assert got.snapshots.num_rows == 0


def test_changes_read_latest_not_as_of(approved):
    with _latest_store(approved, INDEX_CHANGES, _changes_row()) as s:
        got = load_market_inputs(
            s, as_of=ts("2020-01-01T00:00:00"), identifiers_as_of=ts("2026-12-02T00:00:00")
        )
    assert got.changes.num_rows == 1
    assert got.changes.schema.equals(INDEX_CHANGES.schema)
    assert got.snapshots.num_rows == 0


def test_calendar_and_changes_bounded_by_identifiers_as_of(approved):
    # A vintage known after identifiers_as_of is not read: the calendar keeps its earlier vintage,
    # the changes row (known only later) is excluded.
    for c in (INDEX_SNAPSHOTS, INDEX_CALENDAR, INDEX_CHANGES):
        approve_contract(approved, c, "test")
    declare(approved, "srcx")
    early, late = ts("2026-11-01T00:00:00"), ts("2026-12-01T00:00:00")
    batches = (
        ("r1", INDEX_SNAPSHOTS, [snapshot_row(known_at=early)]),
        ("r2", INDEX_CALENDAR, [_calendar_row(known_at=early, status="rule")]),
        ("r3", INDEX_CALENDAR, [_calendar_row(known_at=late, status="verified")]),
        ("r4", INDEX_CHANGES, [_changes_row(known_at=late)]),
    )
    now = ts("2026-12-02T00:00:00")
    for run_id, c, rows in batches:
        write_batch(
            c, table(c, rows), landing_root=approved.landing, run_id=run_id, producer="t", now=now
        )
    assert publish_pending(approved, now=now).exit_code == 0
    with Store.open(approved) as s:
        mid = load_market_inputs(s, as_of=now, identifiers_as_of=ts("2026-11-15T00:00:00"))
        after = load_market_inputs(s, as_of=now, identifiers_as_of=now)
    assert mid.calendar.column("status").to_pylist() == ["rule"]
    assert mid.changes.num_rows == 0
    assert mid.changes.schema.equals(INDEX_CHANGES.schema)
    assert after.calendar.column("status").to_pylist() == ["verified"]
    assert after.changes.num_rows == 1


def test_missing_datasets_give_empty_tables(store):
    got = load_market_inputs(store, as_of=LATE)
    assert got.calendar.num_rows == 0
    assert got.calendar.schema.equals(INDEX_CALENDAR.schema)
    assert got.changes.num_rows == 0
    assert got.changes.schema.equals(INDEX_CHANGES.schema)


def _prices_with_appended_column(nullable):
    import pyarrow as pa

    from open_data_store.contracts.base import Column

    return dataclasses.replace(
        PRICES,
        version="1.3.0",
        columns=(*PRICES.columns, Column("later_column", pa.int64(), nullable=nullable)),
    )


def test_store_published_under_a_previous_minor_loads_with_null_new_columns(store, monkeypatch):
    newer = _prices_with_appended_column(nullable=True)
    monkeypatch.setattr("open_data_store.market.store.PRICES", newer)
    got = load_market_inputs(store, as_of=LATE)
    assert got.prices.num_rows == 2
    assert got.prices.schema.equals(newer.schema)
    assert got.prices.column("later_column").to_pylist() == [None, None]


def test_missing_required_contract_column_is_a_clear_error(store, monkeypatch):
    monkeypatch.setattr(
        "open_data_store.market.store.PRICES", _prices_with_appended_column(nullable=False)
    )
    with pytest.raises(ValueError, match="prices_v1.*later_column"):
        load_market_inputs(store, as_of=LATE)


# --- chantier 6: instrument profiles and catalogue members, read latest --------------------------


_INSTR = "mof:" + "0" * 31 + "1"


def _profile_row(**over):
    base = dict(
        instrument_id=_INSTR,
        instrument_type="etf",
        legal_form=None,
        asset_class="equity",
        exposure_group=None,
        region="us",
        issuer_name=None,
        issuer_lei=None,
        benchmark_name=None,
        is_index_fund=None,
        leverage_factor=1.0,
        futures_based=None,
        inception_date=date(1993, 1, 29),
        inception_basis="derived_first_price",
        status="active",
        closed_date=None,
        evidence=None,
        known_at_basis="load_time",
        valid_date=date(1993, 1, 29),
        known_at=ts("2026-12-01T00:00:00"),
        known_at_kind="collected",
        source_code="srcx",
        source_doc_id=None,
    )
    base.update(over)
    return base


def _member_row(**over):
    base = dict(
        catalog_code="mof_etf_v1",
        instrument_id=_INSTR,
        valid_to=None,
        known_at_basis="load_time",
        valid_date=date(2026, 12, 1),
        known_at=ts("2026-12-01T00:00:00"),
        known_at_kind="collected",
        source_code="srcx",
        source_doc_id=None,
    )
    base.update(over)
    return base


@pytest.mark.parametrize(
    ("contract", "row", "field"),
    [
        (INSTRUMENT_PROFILES, _profile_row(), "profiles"),
        (CATALOG_MEMBERS, _member_row(), "catalog_members"),
    ],
)
def test_profiles_and_members_read_latest(approved, contract, row, field):
    with _latest_store(approved, contract, row) as s:
        old = load_market_inputs(
            s, as_of=ts("2020-01-01T00:00:00"), identifiers_as_of=ts("2026-12-02T00:00:00")
        )
        before = load_market_inputs(
            s, as_of=ts("2026-12-02T00:00:00"), identifiers_as_of=ts("2026-11-15T00:00:00")
        )
    got = getattr(old, field)
    assert got.num_rows == 1  # read latest: a 2020 as_of still sees it
    assert got.schema.equals(contract.schema)
    assert getattr(before, field).num_rows == 0  # bounded by identifiers_as_of


def test_binding_without_new_datasets(store):
    got = load_market_inputs(store, as_of=LATE)
    assert got.profiles.num_rows == 0
    assert got.profiles.schema.equals(INSTRUMENT_PROFILES.schema)
    assert got.catalog_members.num_rows == 0
    assert got.catalog_members.schema.equals(CATALOG_MEMBERS.schema)


def test_inputs_constructor_backward_compatible():
    empty = {c: c.schema.empty_table() for c in MARKET_CONTRACTS}
    got = MarketInputs(
        prices=empty[PRICES],
        actions=empty[CORPORATE_ACTIONS],
        snapshots=empty[INDEX_SNAPSHOTS],
        identifiers=empty[INSTRUMENT_IDENTIFIERS],
        fetch_log=empty[FETCH_LOG],
    )
    assert got.profiles.schema.equals(INSTRUMENT_PROFILES.schema)
    assert got.catalog_members.schema.equals(CATALOG_MEMBERS.schema)
