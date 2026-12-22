"""publish_pending(tables=...) and `publish --tables`: publish a subset of landing tables."""

import json
from datetime import date

import pyarrow as pa
import pytest
from conftest import NOW, ts
from test_cli import _env
from test_publisher import land, q

from open_data_store.cli import main
from open_data_store.contracts.base import Column, Contract
from open_data_store.contracts.standard._common import BITEMPORAL_COLUMNS
from open_data_store.publisher import approve_contract, publish_pending


def _contract(name: str) -> Contract:
    return Contract(
        name=name,
        version="1.0.0",
        kind="fact",
        owner="test",
        licence="test",
        columns=(Column("label", pa.string(), nullable=False), *BITEMPORAL_COLUMNS),
        natural_key=("label", "valid_date", "source_code"),
    )


A, B = _contract("aa"), _contract("bb")
CONTRACTS = {("aa", 1): A, ("bb", 1): B}


def _row(label="x"):
    return dict(
        label=label,
        valid_date=date(2025, 6, 30),
        known_at=ts("2025-07-30T20:00:00"),
        known_at_kind="published",
        source_code="test_src",
        source_doc_id=None,
    )


@pytest.fixture
def two(cfg):
    for c in (A, B):
        approve_contract(cfg, c, "test")
        land(cfg, c, [_row()])
    return cfg


def _count(cfg, table):
    return q(cfg, f"SELECT count(*) FROM lake.facts.{table}")[0][0]


def _batches(cfg, table):
    return [p for p in (cfg.landing / table).iterdir() if p.is_dir()]


def test_tables_none_publishes_everything(two):
    rep = publish_pending(two, now=NOW, contracts=CONTRACTS)
    assert {p["contract"] for p in rep.published} == {"aa_v1", "bb_v1"}
    assert rep.left_pending == {}
    assert rep.exit_code == 0


def test_tables_subset_leaves_others_pending(two):
    rep = publish_pending(two, now=NOW, contracts=CONTRACTS, tables=["aa_v1"])
    assert [p["contract"] for p in rep.published] == ["aa_v1"]
    assert _count(two, "aa_v1") == 1
    assert len(_batches(two, "bb_v1")) == 1
    assert rep.left_pending == {"bb_v1": 1}
    assert rep.exit_code == 0
    assert json.loads(rep.to_json())["left_pending"] == {"bb_v1": 1}


def test_left_pending_ignores_tmp_and_buckets(two):
    (two.landing / "bb_v1" / ".tmp-abc").mkdir()
    (two.landing / "_quarantine").mkdir()
    rep = publish_pending(two, now=NOW, contracts=CONTRACTS, tables=["aa_v1"])
    assert rep.left_pending == {"bb_v1": 1}


def test_unknown_table_name_is_fatal(two):
    rep = publish_pending(two, now=NOW, contracts=CONTRACTS, tables=["aa_v1", "nope_v1"])
    assert rep.fatal and "nope_v1" in rep.fatal and "aa_v1" not in rep.fatal
    assert rep.exit_code == 1
    assert rep.published == []
    assert len(_batches(two, "aa_v1")) == 1


def test_empty_tables_publishes_nothing(two):
    rep = publish_pending(two, now=NOW, contracts=CONTRACTS, tables=[])
    assert rep.published == []
    assert rep.left_pending == {"aa_v1": 1, "bb_v1": 1}


def test_cli_tables_flag(cfg, monkeypatch, capsys):
    _env(monkeypatch, cfg)
    from conftest import obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, SOURCES

    assert main(["contracts", "approve", "entity_observations", "1", "--by", "t"]) == 0
    assert main(["contracts", "approve", "sources", "1", "--by", "t"]) == 0
    land(cfg, ENTITY_OBSERVATIONS, [obs_rows()])
    land(
        cfg,
        SOURCES,
        [
            dict(
                licence="L",
                terms_url=None,
                attribution=None,
                redistribution=None,
                public_display=None,
                ml_training=None,
                origin="operator",
                valid_date=date(2025, 6, 30),
                known_at=ts("2025-07-30T20:00:00"),
                known_at_kind="published",
                source_code="test_src",
                source_doc_id=None,
            )
        ],
    )
    capsys.readouterr()
    assert main(["publish", "--tables", "sources_v1"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert [p["contract"] for p in rep["published"]] == ["sources_v1"]
    assert rep["left_pending"] == {"entity_observations_v1": 1}
    assert len(_batches(cfg, "entity_observations_v1")) == 1


# --- fact batches behind an identity batch left out by `tables` (review 2026-12-21 M3) ---

APPLE = dict(subject_value="0000320193", id_value="HWUPKR0MPOU8FGXBT394", name="APPLE INC")


@pytest.fixture
def ident(cfg):
    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FILINGS, FUNDAMENTALS

    for c in (ENTITY_OBSERVATIONS, FUNDAMENTALS, FILINGS):
        approve_contract(cfg, c, "test")
    return cfg


def _published_ids(rep):
    return {p["batch_id"] for p in rep.published}


def _pending_ids(cfg):
    from open_data_store.publisher import publish as pub

    return {p.name for p in pub._pending(cfg.landing)}


def test_tables_defers_facts_whose_identity_batch_is_left_out(ident):
    """The issuer's identity batch waits in landing/ and `tables` leaves it out: its facts are
    deferred (left pending, exit 1), never quarantined as unknown_entity; a full run then
    publishes both without any manual move."""
    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS
    from open_data_store.publisher.publish import IDENTITY_PENDING

    obs = land(ident, ENTITY_OBSERVATIONS, [obs_rows()]).batch_id
    fact = land(ident, FUNDAMENTALS, [fund_row()]).batch_id
    rep = publish_pending(ident, now=NOW, tables=["fundamentals_v3"])
    assert rep.quarantined == [] and rep.published == [], rep.to_json()
    assert [e["batch_id"] for e in rep.errors] == [fact], rep.to_json()
    assert rep.errors[0]["error"].startswith(IDENTITY_PENDING), rep.errors[0]["error"]
    assert rep.errors[0]["error"].startswith("deferred:")
    assert rep.exit_code == 1
    assert rep.left_pending == {"entity_observations_v1": 1}
    assert _pending_ids(ident) == {obs, fact}
    rep = publish_pending(ident, now=NOW)
    assert rep.exit_code == 0 and _published_ids(rep) == {obs, fact}, rep.to_json()


def test_tables_defers_a_partial_batch_as_a_whole(ident):
    """One fact batch, two issuers: one already published, one only in the identity batch left
    out by `tables`. The whole batch is deferred: no row of it is inserted."""
    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS
    from open_data_store.publisher.publish import IDENTITY_PENDING

    land(ident, ENTITY_OBSERVATIONS, [obs_rows()])  # Microsoft, published now
    assert publish_pending(ident, now=NOW).exit_code == 0
    land(ident, ENTITY_OBSERVATIONS, [obs_rows(**APPLE)])
    mixed = land(
        ident,
        FUNDAMENTALS,
        [
            fund_row(),
            fund_row(entity_value="0000320193", filing_ref="0000320193-25-000001"),
        ],
    ).batch_id
    rep = publish_pending(ident, now=NOW, tables=["fundamentals_v3"])
    assert rep.quarantined == [] and rep.published == [], rep.to_json()
    assert [e["batch_id"] for e in rep.errors] == [mixed]
    assert rep.errors[0]["error"].startswith(IDENTITY_PENDING)
    assert rep.exit_code == 1 and rep.left_pending == {"entity_observations_v1": 1}
    assert (
        q(ident, "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'fundamentals_v3'")[0][0]
        == 0
    )  # nothing inserted: the fact table was never even created
    rep = publish_pending(ident, now=NOW)
    assert rep.exit_code == 0 and len(rep.published) == 2, rep.to_json()
    assert _count(ident, "fundamentals_v3") == 2


def test_tables_still_publishes_facts_whose_entities_are_known(ident):
    """No over-deferral: with an identity batch left out by `tables`, a fact batch whose
    entities are all known publishes."""
    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS

    land(ident, ENTITY_OBSERVATIONS, [obs_rows()])
    assert publish_pending(ident, now=NOW).exit_code == 0
    land(ident, ENTITY_OBSERVATIONS, [obs_rows(**APPLE)])
    known = land(ident, FUNDAMENTALS, [fund_row()]).batch_id
    rep = publish_pending(ident, now=NOW, tables=["fundamentals_v3"])
    assert _published_ids(rep) == {known} and rep.errors == [], rep.to_json()
    assert rep.exit_code == 0 and rep.left_pending == {"entity_observations_v1": 1}


def test_tables_deferral_never_hides_an_orphan_forever(ident):
    """A real orphan is deferred while an unrelated identity batch is left out by `tables`;
    the first run that includes the identity table quarantines it as unknown_entity."""
    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS

    obs = land(ident, ENTITY_OBSERVATIONS, [obs_rows()]).batch_id
    orphan = land(ident, FUNDAMENTALS, [fund_row(entity_value="0000000001")]).batch_id
    rep = publish_pending(ident, now=NOW, tables=["fundamentals_v3"])
    assert [e["batch_id"] for e in rep.errors] == [orphan] and rep.quarantined == []
    assert rep.exit_code == 1
    rep = publish_pending(ident, now=NOW)
    assert _published_ids(rep) == {obs}, rep.to_json()
    assert [x["batch_id"] for x in rep.quarantined] == [orphan]
    assert rep.quarantined[0]["reasons"] == ["unknown_entity:1"] and rep.exit_code == 3


def test_tables_quarantines_an_orphan_when_no_identity_batch_is_left_out(ident):
    """The identity table left out by `tables` holds only a .tmp- dir (a write in progress, not
    a batch): nothing defers, an orphan is quarantined as before."""
    from conftest import fund_row

    from open_data_store.contracts.standard import FUNDAMENTALS

    (ident.landing / "entity_observations_v1" / ".tmp-abc").mkdir(parents=True)
    orphan = land(ident, FUNDAMENTALS, [fund_row(entity_value="0000000001")]).batch_id
    rep = publish_pending(ident, now=NOW, tables=["fundamentals_v3"])
    assert [x["batch_id"] for x in rep.quarantined] == [orphan], rep.to_json()
    assert rep.quarantined[0]["reasons"] == ["unknown_entity:1"]
    assert rep.errors == [] and rep.exit_code == 3 and rep.left_pending == {}


def test_tables_selecting_identity_still_quarantines_an_orphan(ident):
    """Reverse guard: `tables` selects the identity table and the fact table, the identity batch
    publishes, so an orphan is quarantined as in a full run."""
    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS

    obs = land(ident, ENTITY_OBSERVATIONS, [obs_rows()]).batch_id
    fact = land(ident, FUNDAMENTALS, [fund_row()]).batch_id
    orphan = land(ident, FUNDAMENTALS, [fund_row(entity_value="0000000001")]).batch_id
    rep = publish_pending(ident, now=NOW, tables=["entity_observations_v1", "fundamentals_v3"])
    assert _published_ids(rep) == {obs, fact}, rep.to_json()
    assert [x["batch_id"] for x in rep.quarantined] == [orphan]
    assert rep.errors == [] and rep.exit_code == 3 and rep.left_pending == {}


def test_tables_with_a_failing_identity_batch_defers_as_before(ident, monkeypatch):
    """Transient database error on the selected identity batch: its facts are deferred with the
    unchanged DEFERRED message; the rerun publishes all of them."""
    from conftest import filing_row, fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FILINGS, FUNDAMENTALS
    from open_data_store.publisher import publish as pub

    ids = {
        land(ident, ENTITY_OBSERVATIONS, [obs_rows()]).batch_id,
        land(ident, FUNDAMENTALS, [fund_row()]).batch_id,
        land(ident, FILINGS, [filing_row()]).batch_id,
    }
    real_schema = pub._schema
    monkeypatch.setattr(
        pub, "_schema", lambda c: "no_such_schema" if c.resolves_entities else real_schema(c)
    )
    tables = ["entity_observations_v1", "fundamentals_v3", "filings_v1"]
    rep = publish_pending(ident, now=NOW, tables=tables)
    assert rep.quarantined == [] and rep.published == [], rep.to_json()
    deferred = [e for e in rep.errors if e["error"] == pub.DEFERRED]
    assert len(deferred) == 2 and rep.exit_code == 1, rep.to_json()
    assert _pending_ids(ident) == ids
    monkeypatch.undo()
    rep = publish_pending(ident, now=NOW, tables=tables)
    assert rep.exit_code == 0 and _published_ids(rep) == ids, rep.to_json()


def test_facts_behind_an_identity_batch_of_an_uninstalled_major_are_deferred(ident):
    """An identity batch of a major no installed package declares (entity_observations v2 on a
    publisher with only v1) stays in landing as unknown_contract; the facts that may need its
    entities are deferred in a full run, not quarantined as unknown_entity."""
    import shutil

    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS
    from open_data_store.publisher import publish as pub

    v1 = land(ident, ENTITY_OBSERVATIONS, [obs_rows()])
    src = ident.landing / "entity_observations_v1" / v1.batch_id
    dst = ident.landing / "entity_observations_v2" / v1.batch_id
    dst.parent.mkdir()
    shutil.move(src, dst)
    from open_data_store.writer.batch import MANIFEST

    manifest = dst / MANIFEST
    m = json.loads(manifest.read_text())
    m["contract_version"] = "2.0.0"
    manifest.write_text(json.dumps(m))
    fact = land(ident, FUNDAMENTALS, [fund_row()]).batch_id
    rep = publish_pending(ident, now=NOW)
    assert rep.quarantined == [] and rep.published == [], rep.to_json()
    errors = {e["batch_id"]: e["error"] for e in rep.errors}
    assert errors[v1.batch_id].startswith("unknown_contract:entity_observations_v2")
    assert errors[fact] == pub.DEFERRED and rep.exit_code == 1
    assert _pending_ids(ident) == {v1.batch_id, fact}


def _move_to_v2(cfg, batch_id):
    """Turn a landed entity_observations v1 batch into a v2 one (a major nobody installed)."""
    import shutil

    from open_data_store.writer.batch import MANIFEST

    src = cfg.landing / "entity_observations_v1" / batch_id
    dst = cfg.landing / "entity_observations_v2" / batch_id
    dst.parent.mkdir(exist_ok=True)
    shutil.move(src, dst)
    m = json.loads((dst / MANIFEST).read_text())
    m["contract_version"] = "2.0.0"
    (dst / MANIFEST).write_text(json.dumps(m))


def test_tables_defers_facts_behind_a_left_out_identity_batch_of_an_uninstalled_major(ident):
    """The issuer's identity batch is in landing/entity_observations_v2 (only v1 installed) and
    `--tables` cannot even name it: the facts are deferred, as in a full run."""
    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS
    from open_data_store.publisher.publish import IDENTITY_PENDING

    _move_to_v2(ident, land(ident, ENTITY_OBSERVATIONS, [obs_rows()]).batch_id)
    fact = land(ident, FUNDAMENTALS, [fund_row()]).batch_id
    rep = publish_pending(ident, now=NOW, tables=["fundamentals_v3"])
    assert rep.quarantined == [] and [e["batch_id"] for e in rep.errors] == [fact], rep.to_json()
    assert rep.errors[0]["error"].startswith(IDENTITY_PENDING) and rep.exit_code == 1
    assert rep.left_pending == {"entity_observations_v2": 1}


def test_an_in_run_identity_failure_wins_over_a_left_out_identity_table(ident, monkeypatch):
    """Both reasons hold (the selected identity batch fails on infrastructure and `--tables`
    leaves out another identity table holding a batch): the message is DEFERRED."""
    from conftest import fund_row, obs_rows

    from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS
    from open_data_store.publisher import publish as pub

    _move_to_v2(ident, land(ident, ENTITY_OBSERVATIONS, [obs_rows(**APPLE)]).batch_id)
    land(ident, ENTITY_OBSERVATIONS, [obs_rows()])
    fact = land(ident, FUNDAMENTALS, [fund_row()]).batch_id
    real_schema = pub._schema
    monkeypatch.setattr(
        pub, "_schema", lambda c: "no_such_schema" if c.resolves_entities else real_schema(c)
    )
    rep = publish_pending(ident, now=NOW, tables=["entity_observations_v1", "fundamentals_v3"])
    errors = {e["batch_id"]: e["error"] for e in rep.errors}
    assert errors[fact] == pub.DEFERRED and rep.quarantined == [], rep.to_json()
    assert rep.left_pending == {"entity_observations_v2": 1} and rep.exit_code == 1
    assert fact in _pending_ids(ident)


def test_tables_a_malformed_dir_in_a_left_out_identity_table_also_defers(ident):
    """Conservative by design: a batch dir with a bad name in a left-out identity table counts
    as a pending identity batch, so an orphan is deferred, never lost; the full run then
    quarantines both."""
    from conftest import fund_row

    from open_data_store.contracts.standard import FUNDAMENTALS

    (ident.landing / "entity_observations_v1" / "not-a-batch-id").mkdir(parents=True)
    orphan = land(ident, FUNDAMENTALS, [fund_row(entity_value="0000000001")]).batch_id
    rep = publish_pending(ident, now=NOW, tables=["fundamentals_v3"])
    assert [e["batch_id"] for e in rep.errors] == [orphan] and rep.quarantined == []
    assert rep.exit_code == 1 and rep.left_pending == {"entity_observations_v1": 1}
    rep = publish_pending(ident, now=NOW)
    assert {x["batch_id"] for x in rep.quarantined} == {orphan, "not-a-batch-id"}, rep.to_json()
    assert rep.exit_code == 3
