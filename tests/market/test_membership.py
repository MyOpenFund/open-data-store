from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import numpy as np
import pyarrow as pa
import pytest
from conftest import identifier_row, snapshot_row, table

from open_data_store.contracts.standard.market import (
    INDEX_CALENDAR,
    INDEX_CHANGES,
    INDEX_SNAPSHOTS,
    INSTRUMENT_IDENTIFIERS,
)
from open_data_store.market.membership import membership_intervals, unresolved_members

M1 = "mof:" + "1" * 32
M2 = "mof:" + "2" * 32
M3 = "mof:" + "3" * 32


def _at(d: date, hour: int = 23) -> datetime:
    return datetime(d.year, d.month, d.day, hour, tzinfo=UTC)


def _snaps(*members, index_code="idx1"):
    """members: (valid_date, source_symbol[, overrides]). known_at = valid_date 23:00 UTC."""
    rows = []
    for m in members:
        d, sym = m[0], m[1]
        over = m[2] if len(m) > 2 else {}
        row = dict(valid_date=d, source_symbol=sym, known_at=_at(d), index_code=index_code)
        row.update(over)
        rows.append(snapshot_row(**row))
    return table(INDEX_SNAPSHOTS, rows)


def _ids(*maps):
    """maps: (id_value, instrument_id[, overrides])."""
    rows = []
    for m in maps:
        row = dict(id_value=m[0], instrument_id=m[1])
        row.update(m[2] if len(m) > 2 else {})
        rows.append(identifier_row(**row))
    return table(INSTRUMENT_IDENTIFIERS, rows)


def _rows(out: pa.Table):
    return [
        (r["instrument_id"], r["valid_from"], r["valid_to"], r["source_code"])
        for r in out.to_pylist()
    ]


def _run(snaps, ids, as_of: date, **kw):
    return membership_intervals(snaps, ids, index_code="idx1", as_of=_at(as_of, 12), **kw)


# --- core rules --------------------------------------------------------------------------------


def test_venue_change_no_gap():
    snaps = _snaps((date(2006, 5, 31), "TOKA"), (date(2006, 6, 30), "TOKB"))
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M1))
    out = _run(snaps, ids, date(2006, 7, 15))
    assert _rows(out) == [(M1, date(2006, 5, 31), None, "srcx")]


def test_weekend_month_end_kept_as_filed():
    assert date(2026, 1, 31).weekday() == 5
    out = _run(_snaps((date(2026, 1, 31), "TOKA")), _ids(("srcx:TOKA", M1)), date(2026, 2, 10))
    assert _rows(out) == [(M1, date(2026, 1, 31), None, "srcx")]


def test_removed_member_interval_closes_at_next_snapshot():
    snaps = _snaps(
        (date(2020, 1, 31), "TOKA"), (date(2020, 1, 31), "TOKB"), (date(2020, 2, 29), "TOKA")
    )
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2))
    out = _run(snaps, ids, date(2020, 3, 10))
    assert _rows(out) == [
        (M1, date(2020, 1, 31), None, "srcx"),
        (M2, date(2020, 1, 31), date(2020, 2, 29), "srcx"),
    ]


def test_staleness_cap():
    snaps = _snaps((date(2001, 1, 31), "TOKA"), (date(2001, 6, 30), "TOKA"))
    out = _run(snaps, _ids(("srcx:TOKA", M1)), date(2001, 7, 1), staleness_days=45)
    assert _rows(out) == [
        (M1, date(2001, 1, 31), date(2001, 3, 17), "srcx"),
        (M1, date(2001, 6, 30), None, "srcx"),
    ]


def test_unmapped_reported_not_dropped():
    snaps = _snaps((date(2020, 1, 31), "TOKA"), (date(2020, 1, 31), "TOKZ"))
    ids = _ids(("srcx:TOKA", M1))
    out = _run(snaps, ids, date(2020, 2, 10))
    assert _rows(out) == [(M1, date(2020, 1, 31), None, "srcx")]
    un = unresolved_members(snaps, ids, index_code="idx1", as_of=_at(date(2020, 2, 10), 12))
    assert un.to_pylist() == [
        dict(
            source_code="srcx",
            source_symbol="TOKZ",
            first_seen=date(2020, 1, 31),
            last_seen=date(2020, 1, 31),
            valid_to=None,
        )
    ]


def test_asof_hides_later_snapshot():
    snaps = _snaps(
        (date(2020, 1, 31), "TOKA"),
        (date(2020, 1, 31), "TOKB"),
        # Filed for 2020-02-29 but only known on 2020-03-05.
        (date(2020, 2, 29), "TOKA", dict(known_at=_at(date(2020, 3, 5)))),
    )
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2))
    open_both = [(M1, date(2020, 1, 31), None, "srcx"), (M2, date(2020, 1, 31), None, "srcx")]
    assert _rows(_run(snaps, ids, date(2020, 2, 15))) == open_both  # valid_date in the future
    assert _rows(_run(snaps, ids, date(2020, 3, 1))) == open_both  # not yet known
    assert _rows(_run(snaps, ids, date(2020, 3, 6))) == [
        (M1, date(2020, 1, 31), None, "srcx"),
        (M2, date(2020, 1, 31), date(2020, 2, 29), "srcx"),
    ]


# --- edge cases --------------------------------------------------------------------------------


def test_recycled_symbol_maps_to_disjoint_instruments():
    snaps = _snaps(
        (date(2009, 11, 30), "TOKA"), (date(2009, 12, 31), "TOKA"), (date(2010, 1, 31), "TOKA")
    )
    ids = _ids(
        ("srcx:TOKA", M1, dict(valid_date=date(1990, 1, 1), valid_to=date(2010, 1, 31))),
        ("srcx:TOKA", M2, dict(valid_date=date(2010, 1, 31))),
    )
    out = _run(snaps, ids, date(2010, 2, 5))
    assert _rows(out) == [
        (M1, date(2009, 11, 30), date(2010, 1, 31), "srcx"),
        (M2, date(2010, 1, 31), None, "srcx"),
    ]


def test_mapping_not_yet_valid_is_unresolved():
    snaps = _snaps((date(2020, 1, 31), "TOKA"), (date(2020, 2, 29), "TOKA"))
    ids = _ids(("srcx:TOKA", M1, dict(valid_date=date(2020, 2, 1))))
    as_of = date(2020, 3, 5)
    assert _rows(_run(snaps, ids, as_of)) == [(M1, date(2020, 2, 29), None, "srcx")]
    un = unresolved_members(snaps, ids, index_code="idx1", as_of=_at(as_of, 12))
    assert [(r["source_symbol"], r["first_seen"]) for r in un.to_pylist()] == [
        ("TOKA", date(2020, 1, 31))
    ]


def test_mapping_correction_read_latest():
    snaps = _snaps((date(2020, 1, 31), "TOKA"))
    ids = _ids(
        ("srcx:TOKA", M1, dict(known_at=_at(date(2019, 1, 1)))),
        ("srcx:TOKA", M2, dict(known_at=_at(date(2019, 1, 1)), valid_date=date(1991, 1, 1))),
        # Correction of the M2 row: its validity is closed before any snapshot.
        (
            "srcx:TOKA",
            M2,
            dict(
                known_at=_at(date(2025, 1, 1)),
                valid_date=date(1991, 1, 1),
                valid_to=date(1992, 1, 1),
            ),
        ),
    )
    assert _rows(_run(snaps, ids, date(2020, 2, 5))) == [(M1, date(2020, 1, 31), None, "srcx")]


def test_ambiguous_mapping_raises():
    snaps = _snaps((date(2020, 1, 31), "TOKA"))
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKA", M2, dict(valid_date=date(2000, 1, 1))))
    with pytest.raises(ValueError, match=r"srcx:TOKA.*2020-01-31|2020-01-31.*srcx:TOKA"):
        _run(snaps, ids, date(2020, 2, 5))
    with pytest.raises(ValueError, match="TOKA"):
        unresolved_members(snaps, ids, index_code="idx1", as_of=_at(date(2020, 2, 5)))


def test_two_covering_rows_same_instrument_is_not_ambiguous():
    snaps = _snaps((date(2020, 1, 31), "TOKA"))
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKA", M1, dict(valid_date=date(2000, 1, 1))))
    assert _rows(_run(snaps, ids, date(2020, 2, 5))) == [(M1, date(2020, 1, 31), None, "srcx")]


def test_other_schemes_and_sources_ignored():
    snaps = _snaps((date(2020, 1, 31), "TOKA"))
    ids = _ids(
        ("srcx:TOKA", M1, dict(id_scheme="ticker")),  # wrong scheme
        ("srcy:TOKA", M2),  # same symbol, other source
    )
    assert _run(snaps, ids, date(2020, 2, 5)).num_rows == 0


def test_two_sources_without_precedence_raises():
    snaps = pa.concat_tables(
        [
            _snaps((date(2020, 1, 31), "TOKA")),
            _snaps((date(2020, 1, 31), "TOKA", dict(source_code="srcy"))),
        ]
    )
    ids = _ids(("srcx:TOKA", M1), ("srcy:TOKA", M1))
    with pytest.raises(ValueError, match="precedence"):
        _run(snaps, ids, date(2020, 2, 5))


def test_other_index_does_not_make_sources_ambiguous():
    snaps = pa.concat_tables(
        [
            _snaps((date(2020, 1, 31), "TOKA")),
            _snaps((date(2020, 1, 31), "TOKA", dict(source_code="srcy")), index_code="idx2"),
        ]
    )
    ids = _ids(("srcx:TOKA", M1))
    assert _rows(_run(snaps, ids, date(2020, 2, 5))) == [(M1, date(2020, 1, 31), None, "srcx")]


def test_precedence_chooses_source_per_date():
    y = dict(source_code="srcy")
    snaps = pa.concat_tables(
        [
            _snaps(
                (date(2020, 1, 31), "TOKA"),
                (date(2020, 1, 31), "TOKB"),
                (date(2020, 2, 29), "TOKA"),
                (date(2020, 2, 29), "TOKB"),
            ),
            # srcy wins 2020-01-31 (TOKA only) and has no 2020-02-29 snapshot.
            _snaps((date(2020, 1, 31), "TOKA", y)),
        ]
    )
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2), ("srcy:TOKA", M1))
    out = _run(snaps, ids, date(2020, 3, 5), precedence=("srcy", "srcx"))
    assert _rows(out) == [
        (M1, date(2020, 1, 31), date(2020, 2, 29), "srcy"),
        (M1, date(2020, 2, 29), None, "srcx"),
        (M2, date(2020, 2, 29), None, "srcx"),
    ]


def test_source_not_in_precedence_ignored():
    snaps = pa.concat_tables(
        [
            _snaps((date(2020, 1, 31), "TOKA")),
            # srcy alone files a later snapshot: it is not listed, so it must not end the interval.
            _snaps((date(2020, 2, 29), "TOKB", dict(source_code="srcy"))),
        ]
    )
    ids = _ids(("srcx:TOKA", M1), ("srcy:TOKB", M2))
    out = _run(snaps, ids, date(2020, 3, 5), precedence=("srcx",))
    assert _rows(out) == [(M1, date(2020, 1, 31), None, "srcx")]


def test_last_snapshot_staleness():
    snaps = _snaps((date(2020, 1, 31), "TOKA"))
    ids = _ids(("srcx:TOKA", M1))
    # 2020-01-31 + 45 days = 2020-03-16.
    assert _rows(_run(snaps, ids, date(2020, 3, 16))) == [(M1, date(2020, 1, 31), None, "srcx")]
    assert _rows(_run(snaps, ids, date(2020, 3, 17))) == [
        (M1, date(2020, 1, 31), date(2020, 3, 16), "srcx")
    ]
    assert _rows(_run(snaps, ids, date(2020, 2, 5), staleness_days=3)) == [
        (M1, date(2020, 1, 31), date(2020, 2, 3), "srcx")
    ]


def test_gap_equal_to_staleness_is_not_capped():
    snaps = _snaps((date(2020, 1, 1), "TOKA"), (date(2020, 1, 11), "TOKB"))
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2))
    out = _run(snaps, ids, date(2020, 1, 12), staleness_days=10)
    assert _rows(out) == [
        (M1, date(2020, 1, 1), date(2020, 1, 11), "srcx"),
        (M2, date(2020, 1, 11), None, "srcx"),
    ]


def test_is_member_false_removes_member():
    snaps = _snaps(
        (date(2020, 1, 31), "TOKA"),
        (date(2020, 1, 31), "TOKB"),
        (date(2020, 2, 29), "TOKA"),
        (date(2020, 2, 29), "TOKB", dict(is_member=False)),
    )
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2))
    out = _run(snaps, ids, date(2020, 3, 5))
    assert _rows(out) == [
        (M1, date(2020, 1, 31), None, "srcx"),
        (M2, date(2020, 1, 31), date(2020, 2, 29), "srcx"),
    ]


def test_is_member_correction_is_bitemporal():
    d = date(2020, 1, 31)
    snaps = _snaps(
        (d, "TOKA"),
        (d, "TOKB"),
        (d, "TOKB", dict(is_member=False, known_at=_at(date(2020, 2, 10)))),
    )
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2))
    before = _run(snaps, ids, date(2020, 2, 5))
    assert [r[0] for r in _rows(before)] == [M1, M2]
    after = _run(snaps, ids, date(2020, 2, 15))
    assert [r[0] for r in _rows(after)] == [M1]
    un = unresolved_members(
        snaps, _ids(("srcx:TOKA", M1)), index_code="idx1", as_of=_at(date(2020, 2, 15))
    )
    assert un.num_rows == 0  # a non-member is never reported as unresolved


def test_duplicate_tokens_count_once():
    d = date(2020, 1, 31)
    snaps = _snaps((d, "TOKA"), (d, "TOKB"), (d + timedelta(days=29), "TOKA"))
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M1))
    out = _run(snaps, ids, date(2020, 3, 5))
    assert _rows(out) == [(M1, d, None, "srcx")]


def test_reentry_after_absence_gives_two_intervals():
    snaps = _snaps(
        (date(2020, 1, 31), "TOKA"),
        (date(2020, 1, 31), "TOKC"),
        (date(2020, 2, 29), "TOKC"),
        (date(2020, 3, 31), "TOKA"),
        (date(2020, 3, 31), "TOKC"),
    )
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKC", M3))
    out = _run(snaps, ids, date(2020, 4, 5))
    assert _rows(out) == [
        (M1, date(2020, 1, 31), date(2020, 2, 29), "srcx"),
        (M1, date(2020, 3, 31), None, "srcx"),
        (M3, date(2020, 1, 31), None, "srcx"),
    ]


def test_unresolved_first_last_seen_sorted():
    snaps = _snaps(
        (date(2020, 1, 31), "TOKZ"),
        (date(2020, 1, 31), "TOKY"),
        (date(2020, 2, 29), "TOKA"),
        (date(2020, 3, 31), "TOKZ"),
    )
    ids = _ids(("srcx:TOKA", M1))
    un = unresolved_members(snaps, ids, index_code="idx1", as_of=_at(date(2020, 4, 5)))
    assert un.schema == pa.schema(
        [
            ("source_code", pa.string()),
            ("source_symbol", pa.string()),
            ("first_seen", pa.date32()),
            ("last_seen", pa.date32()),
            ("valid_to", pa.date32()),
        ]
    )
    assert [tuple(r.values()) for r in un.to_pylist()] == [
        ("srcx", "TOKY", date(2020, 1, 31), date(2020, 1, 31), date(2020, 2, 29)),
        ("srcx", "TOKZ", date(2020, 1, 31), date(2020, 3, 31), None),
    ]


def test_output_schema_and_empty_index():
    out = _run(_snaps((date(2020, 1, 31), "TOKA")), _ids(("srcx:TOKA", M1)), date(2020, 2, 5))
    assert out.schema == pa.schema(
        [
            ("instrument_id", pa.string()),
            ("index_code", pa.string()),
            ("valid_from", pa.date32()),
            ("valid_to", pa.date32()),
            ("source_code", pa.string()),
        ]
    )
    assert out.column("index_code").to_pylist() == ["idx1"]
    empty = membership_intervals(
        _snaps((date(2020, 1, 31), "TOKA")),
        _ids(("srcx:TOKA", M1)),
        index_code="other",
        as_of=_at(date(2020, 2, 5)),
    )
    assert empty.num_rows == 0 and empty.schema == out.schema


def test_parameters_validated():
    snaps, ids = _snaps((date(2020, 1, 31), "TOKA")), _ids(("srcx:TOKA", M1))
    for bad in (0, -1):
        with pytest.raises(ValueError, match="staleness_days"):
            _run(snaps, ids, date(2020, 2, 5), staleness_days=bad)
    with pytest.raises(ValueError, match="timezone"):
        membership_intervals(snaps, ids, index_code="idx1", as_of=datetime(2020, 2, 5))
    with pytest.raises(TypeError, match="precedence"):
        _run(snaps, ids, date(2020, 2, 5), precedence="srcx")
    for bad in (3.0, "3", True):
        with pytest.raises(TypeError, match="staleness_days"):
            _run(snaps, ids, date(2020, 2, 5), staleness_days=bad)


def test_staleness_days_accepts_any_integral():
    snaps, ids = _snaps((date(2020, 1, 31), "TOKA")), _ids(("srcx:TOKA", M1))
    out = _run(snaps, ids, date(2020, 2, 5), staleness_days=np.int64(3))
    assert _rows(out) == [(M1, date(2020, 1, 31), date(2020, 2, 3), "srcx")]


# --- source choice, restatements and staleness -------------------------------------------------


def test_all_non_member_snapshot_closes_every_interval():
    snaps = _snaps(
        (date(2020, 1, 31), "TOKA"),
        (date(2020, 1, 31), "TOKB"),
        (date(2020, 2, 29), "TOKA", dict(is_member=False)),
        (date(2020, 2, 29), "TOKB", dict(is_member=False)),
    )
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2))
    out = _run(snaps, ids, date(2020, 3, 5))
    assert _rows(out) == [
        (M1, date(2020, 1, 31), date(2020, 2, 29), "srcx"),
        (M2, date(2020, 1, 31), date(2020, 2, 29), "srcx"),
    ]


def test_losing_source_unmapped_symbol_not_reported():
    y = dict(source_code="srcy")
    snaps = pa.concat_tables(
        [
            _snaps((date(2020, 1, 31), "TOKA")),
            _snaps((date(2020, 1, 31), "TOKA", y), (date(2020, 1, 31), "TOKQ", y)),
        ]
    )
    ids = _ids(("srcx:TOKA", M1), ("srcy:TOKA", M1))  # srcy:TOKQ unmapped, but srcy loses
    as_of = _at(date(2020, 2, 5))
    kw = dict(index_code="idx1", as_of=as_of, precedence=("srcx", "srcy"))
    assert unresolved_members(snaps, ids, **kw).num_rows == 0
    assert _rows(membership_intervals(snaps, ids, **kw)) == [(M1, date(2020, 1, 31), None, "srcx")]


def test_preferred_source_unmapped_leaves_universe_hole():
    y = dict(source_code="srcy")
    snaps = pa.concat_tables(
        [
            _snaps((date(2020, 1, 31), "TOKA"), (date(2020, 2, 29), "TOKA")),
            _snaps((date(2020, 1, 31), "TOKA", y), (date(2020, 2, 29), "TOKA", y)),
        ]
    )
    # srcx:TOKA maps only from 2020-02-01; srcy:TOKA maps on both dates.
    ids = _ids(
        ("srcx:TOKA", M1, dict(valid_date=date(2020, 2, 1))),
        ("srcy:TOKA", M1),
    )
    kw = dict(index_code="idx1", as_of=_at(date(2020, 3, 5)), precedence=("srcx", "srcy"))
    # No fallback to srcy on 2020-01-31: the instrument is missing that month.
    assert _rows(membership_intervals(snaps, ids, **kw)) == [(M1, date(2020, 2, 29), None, "srcx")]
    assert [tuple(r.values()) for r in unresolved_members(snaps, ids, **kw).to_pylist()] == [
        ("srcx", "TOKA", date(2020, 1, 31), date(2020, 1, 31), date(2020, 2, 29))
    ]


def test_restatement_omitting_symbol_keeps_old_row():
    d = date(2020, 1, 31)
    late = dict(known_at=_at(date(2020, 2, 10)))
    ids = _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2))
    # Restatement re-files TOKA only: the TOKB row of the original filing stays visible.
    omitted = _snaps((d, "TOKA"), (d, "TOKB"), (d, "TOKA", late))
    assert [r[0] for r in _rows(_run(omitted, ids, date(2020, 2, 15)))] == [M1, M2]
    # The ingestor contract: a removal is an explicit is_member = false row.
    explicit = _snaps(
        (d, "TOKA"), (d, "TOKB"), (d, "TOKA", late), (d, "TOKB", dict(is_member=False, **late))
    )
    assert [r[0] for r in _rows(_run(explicit, ids, date(2020, 2, 15)))] == [M1]


def test_last_snapshot_staleness_uses_utc_date_of_non_utc_as_of():
    snaps, ids = _snaps((date(2020, 1, 31), "TOKA")), _ids(("srcx:TOKA", M1))

    def run(as_of):
        return _rows(membership_intervals(snaps, ids, index_code="idx1", as_of=as_of))

    # 2020-03-16 20:00 at UTC-5 is 2020-03-17 01:00 UTC: 46 days, closed at D + 45.
    west = datetime(2020, 3, 16, 20, tzinfo=timezone(timedelta(hours=-5)))
    assert run(west) == [(M1, date(2020, 1, 31), date(2020, 3, 16), "srcx")]
    # 2020-03-17 02:00 at UTC+5 is 2020-03-16 21:00 UTC: 45 days, still open.
    east = datetime(2020, 3, 17, 2, tzinfo=timezone(timedelta(hours=5)))
    assert run(east) == [(M1, date(2020, 1, 31), None, "srcx")]


def test_unresolved_valid_to_follows_the_interval_rules():
    """valid_to closes the last unresolved snapshot exactly as membership_intervals would."""
    snaps = _snaps(
        (date(2020, 1, 31), "TOKZ"),
        (date(2020, 1, 31), "TOKA"),
        (date(2020, 6, 30), "TOKA"),  # gap > staleness after 2020-01-31
    )
    ids = _ids(("srcx:TOKA", M1))
    kw = dict(index_code="idx1", staleness_days=45)

    def valid_to(as_of):
        un = unresolved_members(snaps, ids, as_of=_at(as_of, 12), **kw)
        return un.column("valid_to").to_pylist()

    assert valid_to(date(2020, 2, 10)) == [None]  # last snapshot, still fresh
    assert valid_to(date(2020, 5, 1)) == [date(2020, 3, 16)]  # last snapshot, stale
    assert valid_to(date(2020, 7, 1)) == [date(2020, 3, 16)]  # gap capped at 45 days
    iv = membership_intervals(snaps, ids, as_of=_at(date(2020, 7, 1), 12), **kw)
    assert _rows(iv)[0] == (M1, date(2020, 1, 31), date(2020, 3, 16), "srcx")


# --- boundary dates: index_calendar and index_changes ------------------------------------------

M4 = "mof:" + "4" * 32
P_FEB, D_MAR = date(2020, 2, 29), date(2020, 3, 31)
LOAD = datetime(2026, 1, 1, tzinfo=UTC)


def _cal(*events, index_code="idx1"):
    """events: (effective_date[, overrides]). Active review rows of source calsrc."""
    rows = []
    for e in events:
        d = e[0]
        row = dict(
            index_code=index_code,
            event_type="review",
            last_old_session=d - timedelta(days=3),
            announce_date=None,
            status="rule",
            reference=None,
            is_active=True,
            known_at_basis="load_time",
            valid_date=d,
            known_at=LOAD,
            known_at_kind="published",
            source_code="calsrc",
            source_doc_id=None,
        )
        row.update(e[1] if len(e) > 1 else {})
        rows.append(row)
    return table(INDEX_CALENDAR, rows)


def _chg(*changes, index_code="idx1"):
    """changes: (source_symbol, change, effective_date[, overrides]). Snapshot source srcx."""
    rows = []
    for c in changes:
        row = dict(
            index_code=index_code,
            snapshot_source_code="srcx",
            source_symbol=c[0],
            change=c[1],
            reason=None,
            reference=None,
            evidence_source="evsrc",
            is_active=True,
            known_at_basis="load_time",
            valid_date=c[2],
            known_at=LOAD,
            known_at_kind="published",
            source_code="chgsrc",
            source_doc_id=None,
        )
        row.update(c[3] if len(c) > 3 else {})
        rows.append(row)
    return table(INDEX_CHANGES, rows)


def _swap(p=P_FEB, d=D_MAR):
    """Snapshots p {AAA, BBB} and d {AAA, CCC}; AAA -> M1, BBB -> M2, CCC -> M3."""
    snaps = _snaps((p, "AAA"), (p, "BBB"), (d, "AAA"), (d, "CCC"))
    return snaps, _ids(("srcx:AAA", M1), ("srcx:BBB", M2), ("srcx:CCC", M3))


AS_OF = date(2020, 4, 5)


def _cases():
    """Fixtures of the existing tests: (snaps, ids, as_of, kwargs)."""
    y = dict(source_code="srcy")
    return [
        (*_swap(), AS_OF, {}),
        (
            _snaps((date(2001, 1, 31), "TOKA"), (date(2001, 6, 30), "TOKA")),
            _ids(("srcx:TOKA", M1)),
            date(2001, 7, 1),
            dict(staleness_days=45),
        ),
        (
            _snaps(
                (date(2020, 1, 31), "TOKA"),
                (date(2020, 1, 31), "TOKC"),
                (date(2020, 2, 29), "TOKC"),
                (date(2020, 3, 31), "TOKA"),
                (date(2020, 3, 31), "TOKC"),
                (date(2020, 3, 31), "TOKZ"),
            ),
            _ids(("srcx:TOKA", M1), ("srcx:TOKC", M3)),
            date(2020, 4, 5),
            {},
        ),
        (
            pa.concat_tables(
                [
                    _snaps(
                        (date(2020, 1, 31), "TOKA"),
                        (date(2020, 1, 31), "TOKB"),
                        (date(2020, 2, 29), "TOKA"),
                        (date(2020, 2, 29), "TOKB"),
                    ),
                    _snaps((date(2020, 1, 31), "TOKA", y)),
                ]
            ),
            _ids(("srcx:TOKA", M1), ("srcx:TOKB", M2), ("srcy:TOKA", M1)),
            date(2020, 3, 5),
            dict(precedence=("srcy", "srcx")),
        ),
        (
            _snaps(
                (date(2020, 1, 31), "TOKZ"),
                (date(2020, 1, 31), "TOKY"),
                (date(2020, 2, 29), "TOKA"),
                (date(2020, 3, 31), "TOKZ"),
            ),
            _ids(("srcx:TOKA", M1)),
            date(2020, 4, 5),
            {},
        ),
    ]


def test_no_calendar_no_changes_is_unchanged():
    empty = dict(calendar=_cal(), changes=_chg())
    none = dict(calendar=None, changes=None)
    for snaps, ids, as_of, kw in _cases():
        for fn in (membership_intervals, unresolved_members):
            base = fn(snaps, ids, index_code="idx1", as_of=_at(as_of, 12), **kw)
            for extra in (none, empty):
                got = fn(snaps, ids, index_code="idx1", as_of=_at(as_of, 12), **kw, **extra)
                assert got.equals(base)


def test_review_shifts_entry_and_exit():
    snaps, ids = _swap()
    out = _run(snaps, ids, AS_OF, calendar=_cal((date(2020, 3, 23),)))
    assert _rows(out) == [
        (M1, P_FEB, None, "srcx"),
        (M2, P_FEB, date(2020, 3, 23), "srcx"),
        (M3, date(2020, 3, 23), None, "srcx"),
    ]


def test_change_beats_review():
    snaps, ids = _swap()
    out = _run(
        snaps,
        ids,
        AS_OF,
        calendar=_cal((date(2020, 3, 23),)),
        changes=_chg(("CCC", "add", date(2020, 3, 10))),
    )
    assert _rows(out) == [
        (M1, P_FEB, None, "srcx"),
        (M2, P_FEB, date(2020, 3, 23), "srcx"),
        (M3, date(2020, 3, 10), None, "srcx"),
    ]


def test_change_alone_without_calendar():
    snaps, ids = _swap()
    out = _run(snaps, ids, AS_OF, changes=_chg(("BBB", "remove", date(2020, 3, 16))))
    assert _rows(out) == [
        (M1, P_FEB, None, "srcx"),
        (M2, P_FEB, date(2020, 3, 16), "srcx"),
        (M3, D_MAR, None, "srcx"),
    ]


def test_change_not_matching_a_transition_is_ignored():
    snaps, ids = _swap()
    changes = _chg(
        ("AAA", "remove", date(2020, 3, 10)),  # AAA is in both snapshots
        ("CCC", "remove", date(2020, 3, 10)),  # wrong kind: CCC enters
        ("BBB", "add", date(2020, 3, 10)),  # wrong kind: BBB leaves
        ("CCC", "add", P_FEB),  # not in (P, D]
        ("BBB", "remove", date(2020, 4, 1)),  # not in (P, D]
        ("CCC", "add", date(2020, 3, 10), dict(is_active=False)),
        ("CCC", "add", date(2020, 3, 11), dict(index_code="idx2")),
    )
    assert _rows(_run(snaps, ids, AS_OF, changes=changes)) == _rows(_run(snaps, ids, AS_OF))


def test_two_reviews_latest_applies():
    snaps, ids = _swap()
    out = _run(snaps, ids, AS_OF, calendar=_cal((date(2020, 3, 9),), (date(2020, 3, 23),)))
    assert _rows(out) == [
        (M1, P_FEB, None, "srcx"),
        (M2, P_FEB, date(2020, 3, 23), "srcx"),
        (M3, date(2020, 3, 23), None, "srcx"),
    ]


def test_review_on_snapshot_date():
    snaps, ids = _swap()
    out = _run(snaps, ids, AS_OF, calendar=_cal((D_MAR,), (P_FEB,)))
    assert _rows(out) == _rows(_run(snaps, ids, AS_OF))


def test_shift_never_extends_a_stale_snapshot():
    p, d = date(2020, 1, 31), date(2020, 4, 30)
    snaps, ids = _swap(p, d)
    out = _run(snaps, ids, date(2020, 5, 5), staleness_days=45, calendar=_cal((date(2020, 3, 23),)))
    # 2020-01-31 + 45 days = 2020-03-16. Stale transition: identical to strict.
    assert _rows(out) == _rows(_run(snaps, ids, date(2020, 5, 5), staleness_days=45))
    assert _rows(out) == [
        (M1, p, date(2020, 3, 16), "srcx"),
        (M1, d, None, "srcx"),
        (M2, p, date(2020, 3, 16), "srcx"),
        (M3, d, None, "srcx"),
    ]
    gap = [date(2020, 3, 16) + timedelta(days=k) for k in range((d - date(2020, 3, 16)).days)]
    for r in out.to_pylist():
        assert not any(
            r["valid_from"] <= t and (r["valid_to"] is None or t < r["valid_to"]) for t in gap
        )


def test_two_symbols_one_instrument_takes_extreme_boundary():
    snaps = _snaps(
        (P_FEB, "AAA"),
        (P_FEB, "BBB"),
        (P_FEB, "BBC"),
        (D_MAR, "AAA"),
        (D_MAR, "CCC"),
        (D_MAR, "CCD"),
    )
    ids = _ids(
        ("srcx:AAA", M1), ("srcx:BBB", M2), ("srcx:BBC", M2), ("srcx:CCC", M3), ("srcx:CCD", M3)
    )
    changes = _chg(
        ("BBB", "remove", date(2020, 3, 5)),
        ("BBC", "remove", date(2020, 3, 12)),
        ("CCC", "add", date(2020, 3, 20)),
        ("CCD", "add", date(2020, 3, 8)),
    )
    out = _run(snaps, ids, AS_OF, calendar=_cal((date(2020, 3, 23),)), changes=changes)
    assert _rows(out) == [
        (M1, P_FEB, None, "srcx"),
        (M2, P_FEB, date(2020, 3, 12), "srcx"),
        (M3, date(2020, 3, 8), None, "srcx"),
    ]


def test_inactive_review_is_ignored():
    snaps, ids = _swap()
    strict = _rows(_run(snaps, ids, AS_OF))
    inactive = _cal((date(2020, 3, 23), dict(is_active=False)))
    assert _rows(_run(snaps, ids, AS_OF, calendar=inactive)) == strict
    # A later vintage retiring the event wins over the active one.
    retired = _cal(
        (date(2020, 3, 23),),
        (date(2020, 3, 23), dict(is_active=False, known_at=LOAD + timedelta(days=1))),
    )
    assert _rows(_run(snaps, ids, AS_OF, calendar=retired)) == strict
    # A later vintage reinstating it applies.
    reinstated = _cal(
        (date(2020, 3, 23), dict(is_active=False)),
        (date(2020, 3, 23), dict(known_at=LOAD + timedelta(days=1))),
    )
    assert _rows(_run(snaps, ids, AS_OF, calendar=reinstated))[1] == (
        M2,
        P_FEB,
        date(2020, 3, 23),
        "srcx",
    )


def test_rebalance_and_other_index_events_ignored():
    snaps, ids = _swap()
    cal = _cal(
        (date(2020, 3, 23), dict(event_type="rebalance")),
        (date(2020, 3, 16),),
    )
    cal = pa.concat_tables([cal, _cal((date(2020, 3, 20),), index_code="idx2")])
    assert _rows(_run(snaps, ids, AS_OF, calendar=cal)) == _rows(
        _run(snaps, ids, AS_OF, calendar=_cal((date(2020, 3, 16),)))
    )
    assert _rows(_run(snaps, ids, AS_OF, calendar=cal))[1][2] == date(2020, 3, 16)


def test_change_for_other_snapshot_source_ignored():
    snaps, ids = _swap()
    changes = _chg(("CCC", "add", date(2020, 3, 10), dict(snapshot_source_code="srcy")))
    assert _rows(_run(snaps, ids, AS_OF, changes=changes)) == _rows(_run(snaps, ids, AS_OF))


def test_unresolved_valid_to_follows_exit_rule():
    snaps = _snaps((P_FEB, "AAA"), (P_FEB, "ZZZ"), (D_MAR, "AAA"))
    ids = _ids(("srcx:AAA", M1))

    def un(**kw):
        out = unresolved_members(snaps, ids, index_code="idx1", as_of=_at(AS_OF, 12), **kw)
        return [tuple(r.values()) for r in out.to_pylist()]

    assert un() == [("srcx", "ZZZ", P_FEB, P_FEB, D_MAR)]
    # first_seen names the snapshot; valid_to ends at the review.
    assert un(calendar=_cal((date(2020, 3, 23),))) == [
        ("srcx", "ZZZ", P_FEB, P_FEB, date(2020, 3, 23))
    ]
    # Stale P: the exit is capped at P + cap, never extended to the review.
    stale = _snaps(
        (date(2020, 1, 31), "AAA"), (date(2020, 1, 31), "ZZZ"), (date(2020, 4, 30), "AAA")
    )
    out = unresolved_members(
        stale,
        ids,
        index_code="idx1",
        as_of=_at(date(2020, 5, 5), 12),
        staleness_days=45,
        calendar=_cal((date(2020, 3, 23),)),
    )
    assert out.column("valid_to").to_pylist() == [date(2020, 3, 16)]
    # A symbol still unresolved in D is untouched: it stays open.
    both = _snaps((P_FEB, "ZZZ"), (D_MAR, "ZZZ"))
    out = unresolved_members(
        both, ids, index_code="idx1", as_of=_at(AS_OF, 12), calendar=_cal((date(2020, 3, 23),))
    )
    assert [tuple(r.values()) for r in out.to_pylist()] == [("srcx", "ZZZ", P_FEB, D_MAR, None)]


def test_as_of_before_D_sees_no_shift():
    snaps, ids = _swap()
    kw = dict(calendar=_cal((date(2020, 3, 23),)), changes=_chg(("CCC", "add", date(2020, 3, 10))))
    as_of = date(2020, 3, 25)
    out = _run(snaps, ids, as_of, **kw)
    assert _rows(out) == _rows(_run(snaps, ids, as_of))
    assert _rows(out) == [(M1, P_FEB, None, "srcx"), (M2, P_FEB, None, "srcx")]


def test_reentry_with_reviews_gives_two_disjoint_intervals():
    jan, feb, mar = date(2020, 1, 31), P_FEB, D_MAR
    snaps = _snaps((jan, "AAA"), (jan, "BBB"), (feb, "AAA"), (mar, "AAA"), (mar, "BBB"))
    ids = _ids(("srcx:AAA", M1), ("srcx:BBB", M2))
    out = _run(snaps, ids, AS_OF, calendar=_cal((date(2020, 2, 21),), (date(2020, 3, 20),)))
    assert _rows(out) == [
        (M1, jan, None, "srcx"),
        (M2, jan, date(2020, 2, 21), "srcx"),
        (M2, date(2020, 3, 20), None, "srcx"),
    ]
    runs = [r for r in _rows(out) if r[0] == M2]
    assert all(r[2] is None or r[1] < r[2] for r in runs)
    assert runs[0][2] < runs[1][1]


def test_boundary_equal_to_staleness_cap():
    # Not stale (gap == cap): the review on D = P + cap gives the strict output.
    p, d = date(2020, 1, 1), date(2020, 1, 11)
    snaps, ids = _swap(p, d)
    out = _run(snaps, ids, date(2020, 1, 12), staleness_days=10, calendar=_cal((d,)))
    assert _rows(out) == [
        (M1, p, None, "srcx"),
        (M2, p, d, "srcx"),
        (M3, d, None, "srcx"),
    ]
    # Stale, review exactly on P + cap: nothing shifts, identical to strict.
    p, d = date(2020, 1, 31), date(2020, 4, 30)
    snaps, ids = _swap(p, d)
    cal = _cal((date(2020, 3, 16),))
    out = _run(snaps, ids, date(2020, 5, 5), staleness_days=45, calendar=cal)
    assert _rows(out) == _rows(_run(snaps, ids, date(2020, 5, 5), staleness_days=45))
    assert _rows(out) == [
        (M1, p, date(2020, 3, 16), "srcx"),
        (M1, d, None, "srcx"),
        (M2, p, date(2020, 3, 16), "srcx"),
        (M3, d, None, "srcx"),
    ]


def test_stale_transition_is_exactly_strict():
    # P 2020-01-31, D 2020-04-30, cap 45 (P + cap = 2020-03-16): a review and dated changes
    # before P + cap would shift both sides if the transition were fresh. Stale: nothing moves.
    p, d = date(2020, 1, 31), date(2020, 4, 30)
    snaps = _snaps((p, "AAA"), (p, "BBB"), (p, "UNP"), (d, "AAA"), (d, "CCC"))
    ids = _ids(("srcx:AAA", M1), ("srcx:BBB", M2), ("srcx:CCC", M3))
    kw = dict(staleness_days=45)
    cal = _cal((date(2020, 2, 20),))
    chg = _chg(("CCC", "add", date(2020, 2, 25)), ("BBB", "remove", date(2020, 2, 15)))
    as_of = _at(date(2020, 5, 5), 12)
    strict = _run(snaps, ids, date(2020, 5, 5), **kw)
    for extra in (dict(calendar=cal), dict(changes=chg), dict(calendar=cal, changes=chg)):
        out = _run(snaps, ids, date(2020, 5, 5), **kw, **extra)
        assert _rows(out) == _rows(strict)
        un = unresolved_members(snaps, ids, index_code="idx1", as_of=as_of, **kw, **extra)
        assert un == unresolved_members(snaps, ids, index_code="idx1", as_of=as_of, **kw)
        assert un.column("valid_to").to_pylist() == [date(2020, 3, 16)]
    assert (M2, p, date(2020, 3, 16), "srcx") in _rows(strict)
    assert (M3, d, None, "srcx") in _rows(strict)


def _switch():
    """P (2020-02-29) filed by srcy {AAA, BBB}, D (2020-03-31) by srcx {AAA, CCC}."""
    y = dict(source_code="srcy")
    snaps = pa.concat_tables(
        [_snaps((P_FEB, "AAA", y), (P_FEB, "BBB", y)), _snaps((D_MAR, "AAA"), (D_MAR, "CCC"))]
    )
    ids = _ids(("srcy:AAA", M1), ("srcy:BBB", M2), ("srcx:AAA", M1), ("srcx:CCC", M3))
    return snaps, ids


def test_source_switch_between_snapshots_changes():
    snaps, ids = _switch()
    srcy = dict(snapshot_source_code="srcy")
    changes = _chg(
        ("CCC", "add", date(2020, 3, 10)),  # srcx: the source of D
        ("BBB", "remove", date(2020, 3, 16), srcy),  # srcy: the source of P
        ("CCC", "add", date(2020, 3, 5), srcy),  # wrong source for an add
        ("BBB", "remove", date(2020, 3, 20)),  # wrong source for a remove
    )
    out = _run(snaps, ids, AS_OF, precedence=("srcx", "srcy"), changes=changes)
    assert _rows(out) == [
        (M1, P_FEB, D_MAR, "srcy"),
        (M1, D_MAR, None, "srcx"),
        (M2, P_FEB, date(2020, 3, 16), "srcy"),
        (M3, date(2020, 3, 10), None, "srcx"),
    ]


def test_source_switch_between_snapshots_review():
    snaps, ids = _switch()
    out = _run(snaps, ids, AS_OF, precedence=("srcx", "srcy"), calendar=_cal((date(2020, 3, 23),)))
    assert _rows(out) == [
        (M1, P_FEB, D_MAR, "srcy"),
        (M1, D_MAR, None, "srcx"),
        (M2, P_FEB, date(2020, 3, 23), "srcy"),
        (M3, date(2020, 3, 23), None, "srcx"),
    ]
