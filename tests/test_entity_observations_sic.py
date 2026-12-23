"""entity_observations 1.1.0: a nullable `sic` appended as a MINOR (TASK-6).

NULL means "not stated" (before the producer's first fetch day, no code, or malformed at the
source). A stated code is the SEC's four digits. Both directions are covered: a producer that
does not know the column with the new store, and a producer that gates on the column with the
old store; plus the cross-version batches the publisher still quarantines (an earlier MINOR).
"""

import dataclasses

import pyarrow as pa
import pytest
from conftest import NOW, fund_row, obs_rows, table
from test_publisher import land, q

from open_data_store.contracts.base import Column
from open_data_store.contracts.rules import BatchInvalid, conform, validate_contract
from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS
from open_data_store.publisher import approve_contract, publish_pending
from open_data_store.publisher.publish import _additive, _definition
from open_data_store.reader import Store
from open_data_store.writer import write_batch

APPLE = dict(subject_value="0000320193", id_value="HWUPKR0MPOU8FGXBT394", name="APPLE INC")
# The definition open-data-store <= 0.5.0 shipped (fingerprint pinned).
FINGERPRINT_1_0 = "8b7260f697934ad13546c611d0ba71d33cd3161c3de4b8ef6e9d32f57b5465e3"
V1_0 = dataclasses.replace(
    ENTITY_OBSERVATIONS, version="1.0.0", columns=ENTITY_OBSERVATIONS.columns[:-1], checks=()
)
OLD_STORE = {("entity_observations", 1): V1_0, ("fundamentals", 3): FUNDAMENTALS}


def _has_column(contract, name):
    """company-corpus's emission gate (`opendata.batches.has_column`, #48)."""
    return any(c.name == name for c in contract.columns)


def _producer_rows(contract, **over):
    """A producer that gates `sic` on the installed contract, as company-corpus #48 does."""
    row = obs_rows(**over)
    if not _has_column(contract, "sic"):
        row.pop("sic", None)
    return row


# --- the contract --------------------------------------------------------------------------------


def test_sic_is_appended_last_nullable_and_checked():
    col = ENTITY_OBSERVATIONS.column("sic")
    assert ENTITY_OBSERVATIONS.version == "1.1.0"
    assert ENTITY_OBSERVATIONS.columns[-1].name == "sic"  # appended last: a MINOR
    assert col.type == pa.string() and col.nullable and col.allowed is None
    assert "NULL" in col.doc and "not stated" in col.doc
    assert ENTITY_OBSERVATIONS.checks == ("sic_code",)
    validate_contract(ENTITY_OBSERVATIONS)


FINGERPRINT_1_1 = "0b4ffbb531d4afcf302598f4b0b1e61acf2c8f319dbf438de100deffcaeb48fa"


def test_1_1_is_an_auto_minor_of_the_released_1_0():
    assert V1_0.fingerprint() == FINGERPRINT_1_0
    assert ENTITY_OBSERVATIONS.fingerprint() == FINGERPRINT_1_1
    assert _additive(_definition(V1_0), _definition(ENTITY_OBSERVATIONS))


def test_a_minor_may_not_add_a_check_on_an_existing_column():
    """The MINOR rule admits a new row check only when every column it reads is appended in the
    same MINOR: a check on old columns would re-judge data the major already accepted."""
    unchanged = dataclasses.replace(FUNDAMENTALS, version="3.9.0", checks=(*FUNDAMENTALS.checks,))
    assert _additive(_definition(FUNDAMENTALS), _definition(unchanged))
    old_cols = dataclasses.replace(
        FUNDAMENTALS,
        version="3.9.0",
        checks=tuple(c for c in FUNDAMENTALS.checks if c != "instant_period"),
    )
    plus_old = dataclasses.replace(old_cols, version="3.9.1", checks=FUNDAMENTALS.checks)
    assert not _additive(_definition(old_cols), _definition(plus_old))  # reads old columns
    # the sic check without the sic column appended in that MINOR (here: already there)
    with_sic = dataclasses.replace(ENTITY_OBSERVATIONS, version="1.1.0", checks=())
    assert not _additive(_definition(with_sic), _definition(ENTITY_OBSERVATIONS))


def test_a_minor_may_not_drop_or_reorder_checks():
    base = dataclasses.replace(FUNDAMENTALS, version="3.9.0")
    dropped = dataclasses.replace(base, version="3.9.1", checks=FUNDAMENTALS.checks[:1])
    reordered = dataclasses.replace(base, version="3.9.1", checks=FUNDAMENTALS.checks[::-1])
    assert not _additive(_definition(base), _definition(dropped))
    assert not _additive(_definition(base), _definition(reordered))


# --- values --------------------------------------------------------------------------------------


@pytest.mark.parametrize("sic", ["7372", "6021", "0100", None])
def test_valid_or_absent_codes_conform(sic):
    t = conform(ENTITY_OBSERVATIONS, table(ENTITY_OBSERVATIONS, [obs_rows(sic=sic)]), now=NOW)
    assert t["sic"].to_pylist() == [sic]


@pytest.mark.parametrize(
    "sic", ["", " ", "737", "73721", "73a2", " 7372", "7372 ", "0000", "７３７２", "-372"]
)
def test_empty_or_malformed_codes_are_refused(sic):
    """A stored value is four ASCII digits, never 0000. An empty string would read as a stated
    code: refused, never guessed. (company-corpus writes NULL for these, but its `\\d{4}` still
    admits non-ASCII digits such as the full-width ones: a producer fix, see TASK-6.)"""
    rows = [obs_rows(sic=sic), obs_rows(id_value="X" * 20, sic="7372")]
    with pytest.raises(BatchInvalid) as exc:
        conform(ENTITY_OBSERVATIONS, table(ENTITY_OBSERVATIONS, rows), now=NOW)
    assert exc.value.reasons == ["sic_malformed:1"]


# --- direction 1: a producer that does not know `sic`, with the new store ------------------------


def test_a_producer_unaware_of_sic_writes_a_valid_batch_with_the_new_store(approved):
    """Rows without a `sic` key, built from the installed (1.1.0) schema, as company-corpus
    builds its tables: the column is NULL ("not stated") and the batch publishes."""
    land(approved, ENTITY_OBSERVATIONS, [obs_rows()])
    rep = publish_pending(approved, now=NOW)
    assert rep.exit_code == 0 and len(rep.published) == 1, rep.to_json()
    with Store.open(approved) as s:
        got = s.read_asof("entity_observations", NOW)
    assert got["sic"].to_pylist() == [None]


def test_a_store_published_under_1_0_upgrades_by_itself(cfg):
    """A store holding 1.0.0 rows meets the 1.1.0 publisher: the MINOR approves itself, the
    table gains `sic`, the old rows read NULL, the new row its code; identity is unchanged."""
    approve_contract(cfg, V1_0, "test")
    approve_contract(cfg, FUNDAMENTALS, "test")
    land(cfg, V1_0, [obs_rows()])
    land(cfg, FUNDAMENTALS, [fund_row()])
    assert publish_pending(cfg, now=NOW, contracts=OLD_STORE).exit_code == 0
    fetch_day = dict(valid_date=NOW.date(), known_at=NOW, sic="7372")
    land(cfg, ENTITY_OBSERVATIONS, [obs_rows(**fetch_day)], run_id="r2")
    rep = publish_pending(cfg, now=NOW)
    assert rep.exit_code == 0 and rep.published[0]["rows"] == 1, rep.to_json()
    assert q(cfg, "SELECT approved_by FROM lake.ref.contracts WHERE version = '1.1.0'") == [
        ("auto-minor",)
    ]
    rows = q(cfg, "SELECT valid_date, sic FROM lake.facts.entity_observations_v1 ORDER BY 1")
    assert [r[1] for r in rows] == [None, "7372"]
    assert q(cfg, "SELECT count(DISTINCT entity_id) FROM lake.ref.entity_identifiers") == [(1,)]
    assert q(cfg, "SELECT count(*) FROM lake.ref.entity_attributes") == [(1,)]  # name unchanged
    with Store.open(cfg) as s:  # facts of the issuer still resolve and read
        assert s.read_asof("fundamentals", NOW).num_rows == 1


def test_sic_filled_over_a_published_row_is_a_reported_dropped_enrichment(cfg):
    """Replaying an already-published row with `sic` filled at the same known_at does not write
    the code (it needs a later known_at): the report lists it. Hence the republish rule: a
    fresh submissions fetch (a new fetch-day row), not a replay."""
    approve_contract(cfg, V1_0, "test")
    land(cfg, V1_0, [obs_rows()])
    assert publish_pending(cfg, now=NOW, contracts=OLD_STORE).exit_code == 0
    land(cfg, ENTITY_OBSERVATIONS, [obs_rows(sic="7372")], run_id="r2")
    rep = publish_pending(cfg, now=NOW)
    assert [(p["rows"], p["rows_skipped"]) for p in rep.published] == [(0, 1)], rep.to_json()
    assert [(d["rows"], d["columns"]) for d in rep.dropped_enrichments] == [(1, ["sic"])]
    # nothing was inserted, so the table did not even gain the column
    cols = (
        "SELECT count(*) FROM duckdb_columns() "
        "WHERE table_name = 'entity_observations_v1' AND column_name = 'sic'"
    )
    assert q(cfg, cols) == [(0,)]


# --- direction 2: a producer that gates on `sic`, with the old store -----------------------------


def test_a_gated_producer_with_the_old_store_writes_no_sic_and_publishes(cfg):
    """company-corpus #48 with open-data-store 1.0.0 installed: the gate is off, no `sic`
    column, and the old store publishes the batch byte for byte as before."""
    approve_contract(cfg, V1_0, "test")
    assert not _has_column(V1_0, "sic")
    ref = land(cfg, V1_0, [_producer_rows(V1_0, sic="7372")])
    assert ref.batch_id == land(cfg, V1_0, [obs_rows()]).batch_id  # same rows, same batch id
    rep = publish_pending(cfg, now=NOW, contracts=OLD_STORE)
    assert rep.exit_code == 0 and [p["batch_id"] for p in rep.published] == [ref.batch_id]


def test_sic_cannot_reach_an_old_contract(cfg):
    """Without the gate, a `sic` column against the 1.0.0 contract is refused at write time:
    it never lands, so the old store never sees it."""
    t = pa.Table.from_pylist([obs_rows(sic="7372")])
    with pytest.raises(BatchInvalid, match="unknown_columns:sic"):
        write_batch(V1_0, t, landing_root=cfg.landing, run_id="r1", producer="t", now=NOW)


def test_a_gated_producer_with_the_new_store_emits_sic(approved):
    assert _has_column(ENTITY_OBSERVATIONS, "sic")
    land(approved, ENTITY_OBSERVATIONS, [_producer_rows(ENTITY_OBSERVATIONS, sic="7372")])
    rep = publish_pending(approved, now=NOW)
    assert rep.exit_code == 0, rep.to_json()
    assert q(approved, "SELECT sic FROM lake.facts.entity_observations_v1") == [("7372",)]


# --- across versions: what the publisher still quarantines (review 2026-12-21 I6) ----------------


def test_a_1_0_batch_pending_when_the_store_upgrades_is_quarantined(cfg):
    """A batch written with 1.0.0 (a producer still on open-data-store <= 0.5) met by the 1.1.0
    publisher: quarantined as written with another definition, as for every earlier MINOR today.
    Producer pin and NAS ref move together; the way out is to re-emit under 1.1.0."""
    approve_contract(cfg, V1_0, "test")
    land(cfg, V1_0, [obs_rows()])
    assert publish_pending(cfg, now=NOW, contracts=OLD_STORE).exit_code == 0
    pending = land(cfg, V1_0, [obs_rows(**APPLE)], run_id="r2")
    rep = publish_pending(cfg, now=NOW)
    assert rep.exit_code == 3, rep.to_json()
    assert rep.quarantined == [
        {
            "batch_id": pending.batch_id,
            "contract": "entity_observations",
            "reasons": ["batch_written_with_other_contract_definition"],
        }
    ]
    land(cfg, ENTITY_OBSERVATIONS, [obs_rows(**APPLE)], run_id="r3")
    assert publish_pending(cfg, now=NOW).exit_code == 0


def test_a_1_1_batch_met_by_the_old_publisher_is_quarantined(cfg):
    """The reverse: a 1.1.0 batch reaching a publisher that only knows 1.0.0 (store not yet
    upgraded) is quarantined too, never published with the `sic` column dropped."""
    approve_contract(cfg, V1_0, "test")
    ref = land(cfg, ENTITY_OBSERVATIONS, [obs_rows(sic="7372")])
    rep = publish_pending(cfg, now=NOW, contracts=OLD_STORE)
    assert [x["batch_id"] for x in rep.quarantined] == [ref.batch_id], rep.to_json()
    assert rep.quarantined[0]["reasons"] == ["batch_written_with_other_contract_definition"]


def test_a_minor_with_a_new_check_on_its_appended_column_is_auto_approved(approved, monkeypatch):
    """The generic rule behind 1.1.0: fundamentals gains a column and a check reading only that
    column; the publisher approves it by itself and applies the check to new batches."""
    from open_data_store.contracts import rules

    def _check(t):
        bad = sum(1 for v in t["segment"].to_pylist() if v == "")
        return [f"segment_empty:{bad}"] if bad else []

    monkeypatch.setitem(rules.ROW_CHECKS, "segment_not_empty", (("segment",), _check))
    land(approved, ENTITY_OBSERVATIONS, [obs_rows()])
    land(approved, FUNDAMENTALS, [fund_row()])
    assert publish_pending(approved, now=NOW).exit_code == 0
    minor = _with_segment(checks=(*FUNDAMENTALS.checks, "segment_not_empty"))
    reg = {("fundamentals", 3): minor, ("entity_observations", 1): ENTITY_OBSERVATIONS}
    with pytest.raises(BatchInvalid, match="segment_empty:1"):
        land(approved, minor, [fund_row(original_tag="us-gaap:Cash", segment="")])
    land(approved, minor, [fund_row(original_tag="us-gaap:Cash", segment="Cloud")])
    rep = publish_pending(approved, now=NOW, contracts=reg)
    assert rep.exit_code == 0, rep.to_json()
    assert q(approved, "SELECT approved_by FROM lake.ref.contracts WHERE version = '3.2.0'") == [
        ("auto-minor",)
    ]


def _with_segment(checks):
    return dataclasses.replace(
        FUNDAMENTALS,
        version="3.2.0",
        columns=(*FUNDAMENTALS.columns, Column("segment", pa.string())),
        checks=checks,
    )


def test_a_minor_check_that_refuses_null_is_not_a_minor(monkeypatch):
    """A new check on the appended column that refuses NULL would refuse every batch of a
    producer unaware of the column: not a MINOR."""
    from open_data_store.contracts import rules

    def _required(t):
        n = t["segment"].null_count
        return [f"segment_missing:{n}"] if n else []

    monkeypatch.setitem(rules.ROW_CHECKS, "segment_required", (("segment",), _required))
    minor = _with_segment(checks=(*FUNDAMENTALS.checks, "segment_required"))
    assert not _additive(_definition(FUNDAMENTALS), _definition(minor))


def test_a_minor_check_that_declares_no_column_is_not_a_minor(monkeypatch):
    from open_data_store.contracts import rules
    from open_data_store.contracts.base import ContractError

    monkeypatch.setitem(rules.ROW_CHECKS, "anything", ((), lambda t: []))
    minor = _with_segment(checks=(*FUNDAMENTALS.checks, "anything"))
    assert not _additive(_definition(FUNDAMENTALS), _definition(minor))
    with pytest.raises(ContractError, match="declares no column"):
        validate_contract(minor)


def test_a_minor_check_unknown_here_is_not_a_minor():
    new = _definition(ENTITY_OBSERVATIONS)
    new["checks"] = ["not_installed_here"]
    assert not _additive(_definition(V1_0), new)


def test_an_old_definition_without_checks_reads_as_none():
    """A stored definition_json that predates the `checks` key compares as no checks."""
    old = _definition(V1_0)
    del old["checks"]
    assert _additive(old, _definition(ENTITY_OBSERVATIONS))


def test_a_1_0_identity_batch_quarantined_at_the_upgrade_takes_its_facts_with_it(cfg):
    """The identity cascade the migration note warns about: the 1.0.0 identity batch is
    quarantined, so the facts of the issuer it declares are quarantined as unknown_entity in the
    same run, not deferred. Draining landing/ before the upgrade avoids it."""
    approve_contract(cfg, V1_0, "test")
    approve_contract(cfg, FUNDAMENTALS, "test")
    ident = land(cfg, V1_0, [obs_rows(**APPLE)])
    fact = land(cfg, FUNDAMENTALS, [fund_row(entity_value="0000320193")])
    rep = publish_pending(cfg, now=NOW)
    reasons = {x["batch_id"]: x["reasons"] for x in rep.quarantined}
    assert reasons == {
        ident.batch_id: ["batch_written_with_other_contract_definition"],
        fact.batch_id: ["unknown_entity:1"],
    }, rep.to_json()
    assert rep.exit_code == 3
