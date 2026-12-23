import uuid
from datetime import date

import pyarrow as pa
import pytest
from conftest import NOW, action_row, price_row, table, ts

from open_data_store.contracts.registry import discover_contracts
from open_data_store.contracts.rules import BatchInvalid, conform, validate_contract
from open_data_store.contracts.standard import (
    ENTITY_OBSERVATIONS,
    FILING_STATEMENTS,
    FILINGS,
    FUNDAMENTALS,
)
from open_data_store.contracts.standard.market import (
    ASSET_CLASSES,
    CATALOG_MEMBERS,
    CORPORATE_ACTIONS,
    FETCH_LOG,
    INCEPTION_BASES,
    INDEX_CALENDAR,
    INDEX_CHANGES,
    INDEX_SNAPSHOTS,
    INSTRUMENT_IDENTIFIERS,
    INSTRUMENT_PROFILES,
    INSTRUMENT_TYPES,
    LEGAL_FORMS,
    LINK_REASONS,
    MARKET_CONTRACTS,
    MARKET_ID_SCHEMES,
    PRICES,
    PROFILE_STATUSES,
    VENDOR_TOTAL_RETURN,
)

# Computed on the code before the market contracts were added.
FINGERPRINTS_BEFORE = {
    "entity_observations": "8b7260f697934ad13546c611d0ba71d33cd3161c3de4b8ef6e9d32f57b5465e3",
    "filing_statements": "78714daa856dcbd3fded9bd43b2d255fc433b8fbe6d9365f557c8a391fd61665",
    "filings": "82164e8519eb3affae2a6381832cecf2aa14fdf24005ad1db6649aaa6ef424bd",
    "fundamentals": "1a828cfc77c20239f858a9582d8ea6990991782f39d84cc3ea8ec1f4ee35b951",
}

# The six market contracts at 1.0.0 (fetch_log with a nullable requested range). A change here is
# a new MAJOR, or a MINOR the publisher accepts: never an edit of this dict alone.
MARKET_FINGERPRINTS_V1 = {
    "prices": "2ac2c813d515a3b3c3fdbba8ee6b5b700078acbb25fcadf6a8c9b67e740559c8",
    "corporate_actions": "1d5dbb8cdcb23e913d4756a7fda325eedd5c769c5073fba7b011f6cda0ad72f4",
    "vendor_total_return": "e0fd9d4f6c84553829d9f7f9896ff6f288cb850492e522f0ac0e04065856b7c0",
    "index_snapshots": "56a538f32d9b9eada0571ace47caf14eb8e46cc24678a25b31d0723239be7bb9",
    "instrument_identifiers": "034169f616fdee7bb42d8c9441b2ce8d6c3bbd2c97edf25aed694fb8850a721d",
    "fetch_log": "0cdbfee56fa30b40e6e6017ab836128cebf8eb1bff7f069e2d7edc585521445d",
}


# instrument_identifiers 1.1.0: MARKET_ID_SCHEMES gained sec_series_id, sec_class_id, lei (a
# vocabulary MINOR the publisher auto-approves over 1.0.0). prices 1.1.0: nullable volume_basis
# appended (decision 2026-12-20, second-review S10).
MARKET_FINGERPRINTS_V1_1 = {
    **MARKET_FINGERPRINTS_V1,
    "prices": "f39753f2449c65f9d2bea9444d17d0a507b55e27d66f9a1238ca2533bfbf6493",
    "instrument_identifiers": "c9f195fa3ab942e91474dde22acc9b7c046d890102090c7998df5c9198d61bd1",
}


# prices 1.2.0: nullable volume_exact appended (Marc, 2026-12-02: a MINOR, not a decimal volume)
MARKET_FINGERPRINTS_V1_2 = {
    **MARKET_FINGERPRINTS_V1_1,
    "prices": "d030b6802b15acf5be78f96de59c0343d3b1a03a5bb8d6df8a7cbb6759676531",
}


def test_market_fingerprints_pinned():
    six = {c.name: c.fingerprint() for c in MARKET_CONTRACTS if c.name in MARKET_FINGERPRINTS_V1}
    assert six == MARKET_FINGERPRINTS_V1_2


def test_profile_contracts_pinned():
    assert INSTRUMENT_PROFILES.fingerprint() == (
        "cf5d70dfd1a61b07ac1131e7e25515fc89d7f798bb2dc69912d471e9a45a4aaf"
    )
    assert CATALOG_MEMBERS.fingerprint() == (
        "b28e7819ed9339df13f76c52844f8fa6f7ef2da0af33f3eb2fad664016d74311"
    )


def test_new_contracts_pinned():
    assert INDEX_CALENDAR.fingerprint() == (
        "3e7bf9a219909385ada87e4ed1bb6b198d54dfe1f4e7328aa449bcc4faa71550"
    )
    assert INDEX_CHANGES.fingerprint() == (
        "cc932513608ac4b7a682a2cddbc48bf105df6205fc4d3571551f9f23a4498010"
    )


def _calendar_row(**over):
    row = dict(
        index_code="idx1",
        event_type="review",
        last_old_session=date(2025, 6, 27),
        announce_date=None,
        status="verified",
        reference=None,
        is_active=True,
        known_at_basis="announce_date",
        valid_date=date(2025, 6, 30),
        known_at=ts("2025-06-01T00:00:00"),
        known_at_kind="published",
        source_code="srcx",
        source_doc_id=None,
    )
    row.update(over)
    return row


def test_calendar_checks_session_order():
    assert INDEX_CALENDAR.checks == ("calendar_session_order",)
    assert INDEX_CHANGES.checks == ()
    ok = _calendar_row()
    assert conform(INDEX_CALENDAR, table(INDEX_CALENDAR, [ok]), now=NOW).num_rows == 1


@pytest.mark.parametrize("last_old", [date(2025, 6, 30), date(2025, 7, 1)])
def test_calendar_refuses_last_old_session_not_before_valid_date(last_old):
    rows = [_calendar_row(), _calendar_row(event_type="rebalance", last_old_session=last_old)]
    with pytest.raises(BatchInvalid, match="last_old_session_not_before_valid_date:1"):
        conform(INDEX_CALENDAR, table(INDEX_CALENDAR, rows), now=NOW)


def test_calendar_natural_key_and_vocabularies():
    assert INDEX_CALENDAR.natural_key == ("source_code", "index_code", "event_type", "valid_date")
    assert INDEX_CALENDAR.column("event_type").allowed == ("review", "rebalance")
    assert INDEX_CALENDAR.column("status").allowed == ("verified", "rule", "projected")
    assert INDEX_CHANGES.column("change").allowed == ("add", "remove")


def test_changes_natural_key():
    assert INDEX_CHANGES.natural_key == (
        "source_code",
        "index_code",
        "snapshot_source_code",
        "source_symbol",
        "change",
        "valid_date",
    )


def test_new_contracts_are_market_contracts():
    assert {INDEX_CALENDAR, INDEX_CHANGES} <= set(MARKET_CONTRACTS)
    assert INDEX_CALENDAR.requires_declared_source and INDEX_CHANGES.requires_declared_source


def test_market_contracts_validate():
    assert len(MARKET_CONTRACTS) == 10
    for c in MARKET_CONTRACTS:
        validate_contract(c)


def test_common_shape():
    for c in MARKET_CONTRACTS:
        assert c.kind == "fact"
        expected = {INSTRUMENT_IDENTIFIERS: "1.1.0", PRICES: "1.2.0"}.get(c, "1.0.0")
        assert c.version == expected
        assert c.entity_column_pair is None
        assert c.owner == "open-data-store"
        assert c.licence == "per-source; see the source registry"
        assert c.partition_by == ("source_code",)
        assert not c.column("known_at_basis").nullable
        assert c.column("known_at_basis").allowed is not None


def test_existing_fingerprints_unchanged():
    """entity_observations is checked in its released 1.0.0 form; its 1.1.0 MINOR (sic) is
    pinned in tests/test_entity_observations_sic.py."""
    import dataclasses

    released = dataclasses.replace(
        ENTITY_OBSERVATIONS,
        version="1.0.0",
        columns=ENTITY_OBSERVATIONS.columns[:-1],
        checks=(),
    )
    got = {c.name: c.fingerprint() for c in (released, FILINGS, FUNDAMENTALS, FILING_STATEMENTS)}
    assert got == FINGERPRINTS_BEFORE


def test_discovered():
    names = {k[0] for k in discover_contracts()}
    assert {
        "prices",
        "corporate_actions",
        "vendor_total_return",
        "index_snapshots",
        "instrument_identifiers",
        "fetch_log",
    } <= names


def test_natural_keys():
    assert PRICES.natural_key == ("source_code", "source_symbol", "valid_date")
    assert CORPORATE_ACTIONS.natural_key == (
        "source_code",
        "source_symbol",
        "valid_date",
        "action_type",
        "action_seq",
    )
    assert VENDOR_TOTAL_RETURN.natural_key == ("source_code", "source_symbol", "valid_date")
    assert INDEX_SNAPSHOTS.natural_key == (
        "source_code",
        "index_code",
        "source_symbol",
        "valid_date",
    )
    assert INSTRUMENT_IDENTIFIERS.natural_key == (
        "source_code",
        "instrument_id",
        "id_scheme",
        "id_value",
        "valid_date",
    )
    assert FETCH_LOG.natural_key == ("source_code", "source_symbol", "fetch_id", "valid_date")


def test_id_schemes_untouched_and_own_vocabulary():
    assert INSTRUMENT_IDENTIFIERS.column("id_scheme").allowed == MARKET_ID_SCHEMES


def test_prices_accepts_a_raw_row_with_only_close():
    row = price_row(open=None, high=None, low=None, volume=None)
    assert conform(PRICES, table(PRICES, [row]), now=NOW).num_rows == 1


def test_prices_rejects_adjusted_basis():
    with pytest.raises(BatchInvalid, match="value_not_allowed:price_basis"):
        conform(PRICES, table(PRICES, [price_row(price_basis="adjusted")]), now=NOW)


def test_prices_require_close_and_currency():
    for col in ("close", "currency"):
        with pytest.raises(BatchInvalid, match=f"nulls_in_required:{col}"):
            conform(PRICES, table(PRICES, [price_row(**{col: None})]), now=NOW)


def test_prices_refuse_unknown_known_at_basis():
    with pytest.raises(BatchInvalid, match="value_not_allowed:known_at_basis"):
        conform(PRICES, table(PRICES, [price_row(known_at_basis="midnight")]), now=NOW)


def test_two_actions_same_day_need_distinct_seq():
    rows = [action_row(action_type="split", action_seq=0)] * 2
    with pytest.raises(BatchInvalid, match="duplicate_natural_key"):
        conform(CORPORATE_ACTIONS, table(CORPORATE_ACTIONS, rows), now=NOW)
    rows = [action_row(action_seq=0), action_row(action_seq=1)]
    assert conform(CORPORATE_ACTIONS, table(CORPORATE_ACTIONS, rows), now=NOW).num_rows == 2


def test_actions_refuse_unknown_type():
    with pytest.raises(BatchInvalid, match="value_not_allowed:action_type"):
        conform(
            CORPORATE_ACTIONS,
            table(CORPORATE_ACTIONS, [action_row(action_type="merger")]),
            now=NOW,
        )


def test_nullable_vocabulary_columns_accept_null_but_refuse_other_values():
    ok = action_row(amount_basis=None, per_share_basis=None)
    assert conform(CORPORATE_ACTIONS, table(CORPORATE_ACTIONS, [ok]), now=NOW).num_rows == 1
    with pytest.raises(BatchInvalid, match="value_not_allowed:amount_basis"):
        conform(
            CORPORATE_ACTIONS,
            table(CORPORATE_ACTIONS, [action_row(amount_basis="net_ish")]),
            now=NOW,
        )


_COMMON = dict(
    valid_date=date(2025, 6, 30),
    known_at=ts("2025-06-30T20:00:00"),
    known_at_kind="published",
    source_code="massive",
    source_doc_id=None,
)


def _rows():
    return {
        VENDOR_TOTAL_RETURN: dict(
            source_symbol="AAPL", tr_index=1234.5, known_at_basis="fetch_time", **_COMMON
        ),
        INDEX_SNAPSHOTS: dict(
            index_code="sp500",
            source_symbol="AAPL",
            snapshot_size=503,
            weight=None,
            is_member=True,
            known_at_basis="snapshot_date",
            **_COMMON,
        ),
        INSTRUMENT_IDENTIFIERS: dict(
            instrument_id="mof:" + uuid.uuid4().hex,
            id_scheme="source_symbol",
            id_value="massive:AAPL",
            valid_to=None,
            link_reason=None,
            known_at_basis="load_time",
            **_COMMON,
        ),
        FETCH_LOG: dict(
            source_symbol="AAPL",
            fetch_id="f-1",
            requested_from=date(2025, 1, 1),
            requested_to=date(2025, 6, 30),
            returned_from=date(2025, 1, 2),
            returned_to=date(2025, 6, 30),
            status="ok",
            row_count=124,
            archive_ref=None,
            known_at_basis="fetch_time",
            **_COMMON,
        ),
    }


@pytest.mark.parametrize(
    "contract", [VENDOR_TOTAL_RETURN, INDEX_SNAPSHOTS, INSTRUMENT_IDENTIFIERS, FETCH_LOG]
)
def test_valid_synthetic_row_conforms(contract):
    row = _rows()[contract]
    assert conform(contract, table(contract, [row]), now=NOW).num_rows == 1


def test_link_reason_is_a_closed_nullable_vocabulary():
    assert INSTRUMENT_IDENTIFIERS.column("link_reason").allowed == LINK_REASONS
    row = _rows()[INSTRUMENT_IDENTIFIERS]
    row["link_reason"] = "successor"
    assert conform(INSTRUMENT_IDENTIFIERS, table(INSTRUMENT_IDENTIFIERS, [row]), now=NOW)
    row["link_reason"] = "because"
    with pytest.raises(BatchInvalid, match="value_not_allowed:link_reason"):
        conform(INSTRUMENT_IDENTIFIERS, table(INSTRUMENT_IDENTIFIERS, [row]), now=NOW)


def test_column_types_are_pinned():
    assert PRICES.column("close").type == pa.float64()
    assert PRICES.column("volume").type == pa.int64()
    assert CORPORATE_ACTIONS.column("action_seq").type == pa.int16()


def test_fetch_log_requested_range_is_nullable():
    # A fetch of "everything the source has" requests no range.
    for col in ("requested_from", "requested_to"):
        assert FETCH_LOG.column(col).nullable
    row = dict(_rows()[FETCH_LOG], requested_from=None, requested_to=None)
    assert conform(FETCH_LOG, table(FETCH_LOG, [row]), now=NOW).num_rows == 1


def test_sources_contract_shape():
    from open_data_store.contracts.standard.sources import SOURCES
    from open_data_store.sources import ORIGINS

    validate_contract(SOURCES)
    assert (SOURCES.name, SOURCES.version, SOURCES.kind) == ("sources", "1.0.0", "fact")
    assert SOURCES.owner == "open-data-store"
    assert SOURCES.natural_key == ("source_code", "valid_date")
    assert SOURCES.entity_column_pair is None
    assert SOURCES.partition_by == ()
    assert SOURCES.column("origin").allowed == ORIGINS
    assert not SOURCES.column("origin").nullable
    assert not SOURCES.column("licence").nullable
    for flag in ("redistribution", "public_display", "ml_training"):
        assert SOURCES.column(flag).nullable
        assert SOURCES.column(flag).type == pa.bool_()
    assert SOURCES not in MARKET_CONTRACTS
    assert "sources" in {k[0] for k in discover_contracts()}


# --- chantier 6: instrument profiles, catalogue members, identifier schemes MINOR ---------------


MARKET_ID_SCHEMES_V1_0 = (
    "figi",
    "composite_figi",
    "share_class_figi",
    "isin",
    "cik",
    "ticker",
    "source_symbol",
    "export_member_id",
    "export_name",
    "successor_of",
)


def _profile_row(**over):
    row = dict(
        instrument_id="mof:" + uuid.UUID(int=1).hex,
        instrument_type="etf",
        legal_form="open_end_fund",
        asset_class="fixed_income",
        exposure_group="ust_20y_plus",
        region="us",
        issuer_name="Issuer A",
        issuer_lei=None,
        benchmark_name="Index A",
        is_index_fund=True,
        leverage_factor=1.0,
        futures_based=False,
        inception_date=date(2002, 7, 26),
        inception_basis="derived_first_price",
        status="active",
        closed_date=None,
        evidence="n_cen:2026q2;openfigi:ETP",
        known_at_basis="load_time",
        valid_date=date(2002, 7, 26),
        known_at=ts("2026-12-20T12:00:00"),
        known_at_kind="collected",
        source_code="mof_catalog",
        source_doc_id=None,
    )
    row.update(over)
    return row


def test_instrument_profiles_contract():
    validate_contract(INSTRUMENT_PROFILES)
    assert INSTRUMENT_PROFILES.natural_key == ("source_code", "instrument_id", "valid_date")
    assert INSTRUMENT_PROFILES.column("status").allowed == PROFILE_STATUSES
    assert INSTRUMENT_PROFILES.column("instrument_type").allowed == INSTRUMENT_TYPES
    assert INSTRUMENT_PROFILES.column("legal_form").allowed == LEGAL_FORMS
    assert INSTRUMENT_PROFILES.column("asset_class").allowed == ASSET_CLASSES
    assert INSTRUMENT_PROFILES.column("inception_basis").allowed == INCEPTION_BASES
    assert INSTRUMENT_PROFILES.column("leverage_factor").type == pa.float64()
    assert INSTRUMENT_PROFILES.column("inception_date").type == pa.date32()
    assert INSTRUMENT_PROFILES.column("closed_date").type == pa.date32()
    assert INSTRUMENT_PROFILES.column("is_index_fund").type == pa.bool_()
    assert not INSTRUMENT_PROFILES.column("status").nullable
    assert INSTRUMENT_PROFILES.column("legal_form").nullable
    assert not any(pa.types.is_nested(c.type) for c in INSTRUMENT_PROFILES.columns)
    assert PROFILE_STATUSES == ("active", "closed", "merged", "no_daily_source")


def test_catalog_members_contract():
    validate_contract(CATALOG_MEMBERS)
    assert CATALOG_MEMBERS.natural_key == (
        "source_code",
        "catalog_code",
        "instrument_id",
        "valid_date",
    )
    assert CATALOG_MEMBERS.column("valid_to").nullable
    assert CATALOG_MEMBERS.column("valid_to").type == pa.date32()


def test_market_id_schemes_minor():
    assert MARKET_ID_SCHEMES[: len(MARKET_ID_SCHEMES_V1_0)] == MARKET_ID_SCHEMES_V1_0
    assert MARKET_ID_SCHEMES[len(MARKET_ID_SCHEMES_V1_0) :] == (
        "sec_series_id",
        "sec_class_id",
        "lei",
    )
    assert INSTRUMENT_IDENTIFIERS.version == "1.1.0"
    others = [c for c in MARKET_CONTRACTS if c not in (INSTRUMENT_IDENTIFIERS, PRICES)]
    assert all(c.version == "1.0.0" for c in others)


def test_new_contracts_in_market_contracts():
    assert {INSTRUMENT_PROFILES, CATALOG_MEMBERS} <= set(MARKET_CONTRACTS)


def test_conform_profiles_row():
    t = table(INSTRUMENT_PROFILES, [_profile_row()])
    assert conform(INSTRUMENT_PROFILES, t, now=NOW.replace(year=2027)).num_rows == 1
    bad = table(INSTRUMENT_PROFILES, [_profile_row(status="dead")])
    with pytest.raises(BatchInvalid, match="value_not_allowed:status"):
        conform(INSTRUMENT_PROFILES, bad, now=NOW.replace(year=2027))


def test_conform_catalog_member_row():
    row = dict(
        catalog_code="mof_etf_v1",
        instrument_id="mof:" + uuid.UUID(int=1).hex,
        valid_to=None,
        known_at_basis="load_time",
        valid_date=date(2026, 12, 20),
        known_at=ts("2026-12-20T12:00:00"),
        known_at_kind="collected",
        source_code="mof_catalog",
        source_doc_id=None,
    )
    t = table(CATALOG_MEMBERS, [row])
    assert conform(CATALOG_MEMBERS, t, now=NOW.replace(year=2027)).num_rows == 1


def test_instrument_identifiers_1_1_is_an_auto_minor_of_1_0():
    import dataclasses

    from open_data_store.publisher.publish import _additive, _definition

    old_schemes = MARKET_ID_SCHEMES_V1_0
    cols = tuple(
        dataclasses.replace(c, allowed=old_schemes) if c.name == "id_scheme" else c
        for c in INSTRUMENT_IDENTIFIERS.columns
    )
    v1_0 = dataclasses.replace(INSTRUMENT_IDENTIFIERS, version="1.0.0", columns=cols)
    assert v1_0.fingerprint() == MARKET_FINGERPRINTS_V1["instrument_identifiers"]
    assert _additive(_definition(v1_0), _definition(INSTRUMENT_IDENTIFIERS))


# --- volume basis (decision 2026-12-20, second-review S10) ----------------------------------------


def test_prices_volume_basis_minor():
    from open_data_store.contracts.standard.market import VOLUME_BASES

    assert VOLUME_BASES == ("regular_session", "extended_23h")
    col = PRICES.column("volume_basis")
    assert col.nullable and col.allowed == VOLUME_BASES
    assert PRICES.columns[-2].name == "volume_basis"  # appended in 1.1.0


def test_prices_1_1_is_an_auto_minor_of_1_0():
    import dataclasses

    from open_data_store.publisher.publish import _additive, _definition

    v1_1 = dataclasses.replace(PRICES, version="1.1.0", columns=PRICES.columns[:-1], checks=())
    v1_0 = dataclasses.replace(PRICES, version="1.0.0", columns=PRICES.columns[:-2], checks=())
    assert v1_0.fingerprint() == MARKET_FINGERPRINTS_V1["prices"]
    assert _additive(_definition(v1_0), _definition(v1_1))


def test_prices_row_with_volume_basis_conforms():
    row = price_row(volume_basis="extended_23h")
    assert conform(PRICES, table(PRICES, [row]), now=NOW).num_rows == 1
    with pytest.raises(BatchInvalid, match="value_not_allowed:volume_basis"):
        conform(PRICES, table(PRICES, [price_row(volume_basis="24h")]), now=NOW)


# --- exact volume (Marc, 2026-12-02: a nullable float64 MINOR, the integer volume unchanged) -----


def test_prices_volume_exact_minor():
    col = PRICES.column("volume_exact")
    assert col.type == pa.float64() and col.nullable and col.allowed is None
    assert PRICES.checks == ("volume_exact_range",)
    assert PRICES.columns[-1].name == "volume_exact"  # appended last: a MINOR
    assert PRICES.column("volume").type == pa.int64()  # unchanged
    assert PRICES.version == "1.2.0"


def test_prices_1_2_is_an_auto_minor_of_1_1():
    import dataclasses

    from open_data_store.publisher.publish import _additive, _definition

    v1_1 = dataclasses.replace(PRICES, version="1.1.0", columns=PRICES.columns[:-1], checks=())
    assert v1_1.fingerprint() == MARKET_FINGERPRINTS_V1_1["prices"]
    assert _additive(_definition(v1_1), _definition(PRICES))


def test_prices_row_with_volume_exact_conforms():
    for volume, exact in ((None, None), (1235, 1234.5678), (0, 0.0), (None, 5.5)):
        row = price_row(volume=volume, volume_exact=exact)
        assert conform(PRICES, table(PRICES, [row]), now=NOW).num_rows == 1


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -5.5])
def test_prices_volume_exact_must_be_finite_and_non_negative(bad):
    rows = [price_row(volume_exact=bad), price_row(source_symbol="MSFT", volume_exact=1.5)]
    with pytest.raises(BatchInvalid, match="volume_exact_out_of_range:1"):
        conform(PRICES, table(PRICES, rows), now=NOW)


def test_prices_1_2_is_an_auto_minor_of_1_0():
    import dataclasses

    from open_data_store.publisher.publish import _additive, _definition

    v1_0 = dataclasses.replace(PRICES, version="1.0.0", columns=PRICES.columns[:-2], checks=())
    assert v1_0.fingerprint() == MARKET_FINGERPRINTS_V1["prices"]
    assert _additive(_definition(v1_0), _definition(PRICES))


def test_prices_row_without_volume_exact_key_is_null():
    # dict rows through from_pylist (market-data's builder) fill the missing key with NULL
    row = price_row()
    row.pop("volume_exact", None)
    got = conform(PRICES, pa.Table.from_pylist([row], schema=PRICES.schema), now=NOW)
    assert got.column("volume_exact").to_pylist() == [None]
