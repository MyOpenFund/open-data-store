"""catalog_intervals: the universe of a curated catalogue (chantier 6, spec §7.3)."""

from datetime import UTC, date, datetime

import pyarrow as pa
import pytest

from open_data_store.contracts.standard.market import CATALOG_MEMBERS, INSTRUMENT_PROFILES
from open_data_store.market.catalog import catalog_intervals
from open_data_store.market.membership import INTERVALS_SCHEMA
from open_data_store.market.returns import RESOLVED_PRICES_SCHEMA

A = "mof:" + "a" * 32
B = "mof:" + "b" * 32
LOADED = datetime(2026, 12, 20, 12, tzinfo=UTC)
AS_OF = datetime(2026, 12, 21, tzinfo=UTC)


def _members(*rows):
    base = dict(
        catalog_code="mof_etf_v1",
        valid_to=None,
        known_at_basis="load_time",
        valid_date=date(2026, 12, 20),
        known_at=LOADED,
        known_at_kind="collected",
        source_code="mof_catalog",
        source_doc_id=None,
    )
    return pa.Table.from_pylist([{**base, **r} for r in rows], schema=CATALOG_MEMBERS.schema)


def _profiles(*rows):
    base = dict(
        instrument_type="etf",
        legal_form=None,
        asset_class=None,
        exposure_group=None,
        region=None,
        issuer_name=None,
        issuer_lei=None,
        benchmark_name=None,
        is_index_fund=None,
        leverage_factor=1.0,
        futures_based=None,
        inception_date=None,
        inception_basis=None,
        status="active",
        closed_date=None,
        evidence=None,
        known_at_basis="load_time",
        valid_date=date(2000, 1, 3),
        known_at=LOADED,
        known_at_kind="collected",
        source_code="mof_catalog",
        source_doc_id=None,
    )
    return pa.Table.from_pylist([{**base, **r} for r in rows], schema=INSTRUMENT_PROFILES.schema)


def _prices(*pairs):
    rows = [
        dict(
            instrument_id=i,
            session_date=d,
            close=10.0,
            volume=100,
            currency="USD",
            source_code="private_history_etf",
        )
        for i, d in pairs
    ]
    return pa.Table.from_pylist(rows, schema=RESOLVED_PRICES_SCHEMA)


def _run(members, prices, profiles=None, **kw):
    kw.setdefault("catalog_code", "mof_etf_v1")
    kw.setdefault("as_of", AS_OF)
    return catalog_intervals(
        members, profiles if profiles is not None else _profiles(), prices, **kw
    )


def test_starts_at_first_price():
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2004, 11, 18)), (A, date(2004, 11, 19))),
    )
    assert got.schema.equals(INTERVALS_SCHEMA)
    assert got.to_pylist() == [
        dict(
            instrument_id=A,
            index_code="mof_etf_v1",
            valid_from=date(2004, 11, 18),
            valid_to=None,
            source_code="mof_catalog",
        )
    ]


def test_no_price_no_member():
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2004, 11, 18))),
        as_of=datetime(2004, 11, 17, tzinfo=UTC),
    )
    assert got.num_rows == 0


def test_closed_profile_ends():
    profiles = _profiles(dict(instrument_id=A, status="closed", closed_date=date(2020, 3, 31)))
    got = _run(_members(dict(instrument_id=A)), _prices((A, date(2010, 1, 4))), profiles)
    assert got["valid_to"].to_pylist() == [date(2020, 4, 1)]


def test_latest_profile_row_decides():
    # an earlier validity says closed, a later one says active again (e.g. a corrected status)
    profiles = _profiles(
        dict(instrument_id=A, valid_date=date(2000, 1, 3), status="closed",
             closed_date=date(2015, 1, 2)),
        dict(instrument_id=A, valid_date=date(2016, 1, 4), status="active"),
    )  # fmt: skip
    got = _run(_members(dict(instrument_id=A)), _prices((A, date(2010, 1, 4))), profiles)
    assert got["valid_to"].to_pylist() == [None]


def test_stale_prices_without_evidence_stay_member():
    got = _run(_members(dict(instrument_id=A)), _prices((A, date(2026, 10, 30))))
    assert got["valid_to"].to_pylist() == [None]


def test_removed_from_catalog():
    members = _members(dict(instrument_id=A, valid_to=date(2026, 12, 21)))
    got = _run(members, _prices((A, date(2010, 1, 4))), as_of=datetime(2027, 1, 5, tzinfo=UTC))
    assert got.to_pylist()[0]["valid_from"] == date(2010, 1, 4)
    assert got["valid_to"].to_pylist() == [date(2026, 12, 21)]


def test_end_after_as_of_is_not_known_yet():
    # a closure dated after as_of is the future: the member is open as known at as_of
    profiles = _profiles(dict(instrument_id=A, status="closed", closed_date=date(2021, 6, 30)))
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2010, 1, 4))),
        profiles,
        as_of=datetime(2020, 1, 2, tzinfo=UTC),
    )
    assert got["valid_to"].to_pylist() == [None]


def test_exit_evidence():
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2010, 1, 4))),
        exits={A: date(2025, 6, 2)},
    )
    assert got["valid_to"].to_pylist() == [date(2025, 6, 2)]


def test_earliest_end_wins():
    profiles = _profiles(dict(instrument_id=A, status="merged", closed_date=date(2024, 5, 31)))
    members = _members(dict(instrument_id=A, valid_to=date(2026, 12, 21)))
    got = _run(members, _prices((A, date(2010, 1, 4))), profiles, exits={A: date(2025, 6, 2)})
    assert got["valid_to"].to_pylist() == [date(2024, 6, 1)]


def test_truncation_on_prices():
    members = _members(dict(instrument_id=A), dict(instrument_id=B))
    as_of = datetime(2012, 1, 3, tzinfo=UTC)
    base = _prices((A, date(2010, 1, 4)))
    future = _prices((A, date(2010, 1, 4)), (B, date(2015, 1, 2)), (A, date(2013, 1, 2)))
    assert _run(members, base, as_of=as_of).equals(_run(members, future, as_of=as_of))


def test_other_catalog_ignored():
    members = _members(dict(instrument_id=A, catalog_code="other"))
    assert _run(members, _prices((A, date(2010, 1, 4)))).num_rows == 0


def test_latest_member_row_per_key():
    later = datetime(2027, 1, 5, tzinfo=UTC)
    members = _members(
        dict(instrument_id=A),
        dict(instrument_id=A, valid_to=date(2027, 1, 4), known_at=later),
    )
    got = _run(members, _prices((A, date(2010, 1, 4))), as_of=datetime(2027, 1, 6, tzinfo=UTC))
    assert got["valid_to"].to_pylist() == [date(2027, 1, 4)]


def test_sorted_by_instrument():
    members = _members(dict(instrument_id=B), dict(instrument_id=A))
    got = _run(members, _prices((B, date(2001, 1, 2)), (A, date(2005, 1, 3))))
    assert got["instrument_id"].to_pylist() == [A, B]


def test_naive_as_of_raises():
    with pytest.raises(ValueError, match="timezone-aware"):
        _run(_members(dict(instrument_id=A)), _prices(), as_of=datetime(2026, 12, 21))


# --- review fixes (Fable, A1–A3) -----------------------------------------------------------------


def test_closure_row_dated_after_as_of_still_ends(  # I1
):
    profiles = _profiles(
        dict(instrument_id=A, valid_date=date(2026, 12, 20), status="closed",
             closed_date=date(2020, 3, 31)),
    )  # fmt: skip
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2010, 1, 4))),
        profiles,
        as_of=datetime(2023, 1, 3, tzinfo=UTC),
    )
    assert got["valid_to"].to_pylist() == [date(2020, 4, 1)]


def test_removed_then_readded_is_one_open_row():  # I2
    members = _members(
        dict(instrument_id=A, valid_date=date(2020, 1, 2), valid_to=date(2021, 1, 4)),
        dict(instrument_id=A, valid_date=date(2022, 1, 3)),
    )
    got = _run(members, _prices((A, date(2010, 1, 4))))
    assert got.to_pylist() == [
        dict(instrument_id=A, index_code="mof_etf_v1", valid_from=date(2010, 1, 4),
             valid_to=None, source_code="mof_catalog"),
    ]  # fmt: skip


def test_removed_twice_keeps_latest_removal():  # I2
    as_of = datetime(2027, 1, 5, tzinfo=UTC)
    members = _members(
        dict(instrument_id=A, valid_date=date(2020, 1, 2), valid_to=date(2021, 1, 4)),
        dict(instrument_id=A, valid_date=date(2022, 1, 3), valid_to=date(2023, 1, 3)),
    )
    got = _run(members, _prices((A, date(2010, 1, 4))), as_of=as_of)
    assert got["valid_to"].to_pylist() == [date(2023, 1, 3)]


def _two_source_profiles():
    return _profiles(
        dict(instrument_id=A, status="closed", closed_date=date(2020, 3, 31), source_code="s1"),
        dict(instrument_id=A, status="active", source_code="s2"),
    )


def test_several_profile_sources_need_precedence():  # I3
    with pytest.raises(ValueError, match="precedence"):
        _run(_members(dict(instrument_id=A)), _prices((A, date(2010, 1, 4))),
             _two_source_profiles())  # fmt: skip


@pytest.mark.parametrize(
    ("precedence", "end"), [(("s1", "s2"), date(2020, 4, 1)), (("s2", "s1"), None)]
)
def test_profile_precedence_decides(precedence, end):  # I3
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2010, 1, 4))),
        _two_source_profiles(),
        profile_precedence=precedence,
    )
    assert got["valid_to"].to_pylist() == [end]


def test_profile_correction_with_later_known_at():  # I5: latest() on profiles
    profiles = _profiles(
        dict(instrument_id=A, status="closed", closed_date=date(2020, 3, 31)),
        dict(instrument_id=A, status="active", known_at=datetime(2026, 12, 21, tzinfo=UTC)),
    )
    got = _run(_members(dict(instrument_id=A)), _prices((A, date(2010, 1, 4))), profiles)
    assert got["valid_to"].to_pylist() == [None]


def test_end_on_as_of_date_is_known():  # I5
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2010, 1, 4))),
        exits={A: date(2026, 12, 21)},
    )
    assert got["valid_to"].to_pylist() == [date(2026, 12, 21)]


def test_end_day_after_as_of_is_open():  # I5
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2010, 1, 4))),
        exits={A: date(2026, 12, 22)},
    )
    assert got["valid_to"].to_pylist() == [None]


def test_end_before_first_price_drops_member():  # I5
    got = _run(
        _members(dict(instrument_id=A)),
        _prices((A, date(2010, 1, 4))),
        exits={A: date(2010, 1, 4)},
    )
    assert got.num_rows == 0


def test_empty_inputs():  # I5
    empty_members = CATALOG_MEMBERS.schema.empty_table()
    empty_profiles = INSTRUMENT_PROFILES.schema.empty_table()
    assert _run(empty_members, _prices((A, date(2010, 1, 4))), empty_profiles).num_rows == 0
    got = _run(_members(dict(instrument_id=A)), _prices((A, date(2010, 1, 4))), empty_profiles)
    assert got.num_rows == 1
    assert _run(_members(dict(instrument_id=A)), _prices()).num_rows == 0
