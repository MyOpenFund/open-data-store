"""A batch refused with `conflicting_republish` shows its rows: `conflicts.json` beside
`reason.json`, in the quarantine directory only. Every number here is made up."""

import dataclasses
import json
import shutil
import time
from datetime import date

import pytest
from conftest import NOW, fund_row, obs_rows
from test_publisher import (
    SEGMENTED,
    SEGMENTED_REG,
    _approve_market,
    _price,
    _segment_history,
    declare,
    land,
    q,
)

from open_data_store.config import StoreConfig
from open_data_store.contracts.standard import ENTITY_OBSERVATIONS, FUNDAMENTALS
from open_data_store.contracts.standard.market import PRICES
from open_data_store.publisher import approve_contract, publish, publish_pending

DAYS = [date(2026, 10, d) for d in (26, 27, 28, 29, 30)]


@pytest.fixture
def market(cfg):
    """Five sessions of X1 published at 7.25."""
    _approve_market(cfg)
    declare(cfg, "my_broker")
    ref = land(cfg, PRICES, [_price(valid_date=d, close=7.25) for d in DAYS])
    rep = publish_pending(cfg, now=NOW)
    assert rep.exit_code == 0, rep.to_json()
    return cfg, ref.batch_id


def _refused(cfg, rows, contract=PRICES, **publish_args):
    ref = land(cfg, contract, rows, run_id="r2")
    rep = publish_pending(cfg, now=NOW, **publish_args)
    assert [x["batch_id"] for x in rep.quarantined] == [ref.batch_id], rep.to_json()
    return rep, cfg.landing / "_quarantine" / contract.table_name / ref.batch_id


def _shown(qdir):
    return json.loads((qdir / "conflicts.json").read_text())


def test_the_changed_row_is_shown_among_ordinary_ones(market):
    cfg, stored = market
    changed = _price(valid_date=DAYS[1], close=8.5)
    new = _price(source_symbol="X2", close=3.0)
    rep, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=7.25), changed, new])
    assert rep.quarantined[0]["reasons"] == ["conflicting_republish:1"] and rep.exit_code == 3
    assert _shown(qdir) == {
        "run_id": rep.run_id,
        "conflicts": 1,
        "shown": 1,
        "rows": [
            {
                "key": {
                    "source_code": "my_broker",
                    "source_symbol": "X1",
                    "valid_date": "2026-10-27",
                },
                "known_at": "2026-10-30T21:00:00.000000Z",
                "stored_batch_id": stored,
                "changed": {"close": {"stored": "7.25", "sent": "8.5"}},
            }
        ],
    }
    # one conflict refuses the whole batch, the ordinary new row included
    assert q(cfg, "SELECT count(*) FROM lake.facts.prices_v1") == [(5,)]


def test_a_float_that_differs_in_its_last_bit_shows_two_texts(cfg):
    _approve_market(cfg)
    declare(cfg, "my_broker")
    land(cfg, PRICES, [_price(close=0.1 + 0.2)])
    publish_pending(cfg, now=NOW)
    _, qdir = _refused(cfg, [_price(close=0.3)])
    (row,) = _shown(qdir)["rows"]
    got = row["changed"]["close"]
    assert (float(got["stored"]), float(got["sent"])) == (0.1 + 0.2, 0.3)
    assert got["stored"] != got["sent"]


def test_null_on_either_side_is_null(market):
    cfg, _ = market
    _, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=7.25, volume=12)])
    assert _shown(qdir)["rows"][0]["changed"] == {"volume": {"stored": None, "sent": "12"}}


def test_the_number_of_rows_is_capped_and_the_total_kept(market):
    cfg, _ = market
    cfg = dataclasses.replace(cfg, quarantine_sample_rows=2)
    _, qdir = _refused(cfg, [_price(valid_date=d, close=9.0) for d in DAYS])
    got = _shown(qdir)
    assert (got["conflicts"], got["shown"], len(got["rows"])) == (5, 2, 2)


def test_zero_writes_no_file(market):
    cfg, _ = market
    cfg = dataclasses.replace(cfg, quarantine_sample_rows=0)
    rep, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=9.0)])
    assert not (qdir / "conflicts.json").exists()
    reason = json.loads((qdir / "reason.json").read_text())
    assert reason == {"reasons": ["conflicting_republish:1"], "run_id": rep.run_id}


def test_a_minor_column_over_a_published_null_is_not_part_of_the_conflict(approved):
    _segment_history(approved)
    row = fund_row(segment="Cloud", value=fund_row()["value"] + 1)
    _, qdir = _refused(approved, [row], SEGMENTED, contracts=SEGMENTED_REG)
    assert list(_shown(qdir)["rows"][0]["changed"]) == ["value"]


def test_a_changed_minor_column_is_shown(approved):
    _segment_history(approved)
    row = fund_row(original_tag="us-gaap:Cash", segment="Devices")
    _, qdir = _refused(approved, [row], SEGMENTED, contracts=SEGMENTED_REG)
    changed = _shown(qdir)["rows"][0]["changed"]
    assert changed == {"segment": {"stored": "Cloud", "sent": "Devices"}}


def test_instants_are_in_utc_whatever_the_process_zone(market, monkeypatch):
    cfg, _ = market
    monkeypatch.setenv("TZ", "Europe/Paris")
    time.tzset()
    try:
        _, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=9.0)])
    finally:
        monkeypatch.undo()
        time.tzset()
    assert _shown(qdir)["rows"][0]["known_at"] == "2026-10-30T21:00:00.000000Z"


def test_nothing_of_a_row_leaves_the_quarantine_directory(market, monkeypatch, capsys):
    from open_data_store import cli
    from open_data_store.contracts import rules

    cfg, _ = market
    monkeypatch.setenv("OPEN_DATA_STORE_DATA_ROOT", str(cfg.data_root))
    monkeypatch.setenv("OPEN_DATA_STORE_CATALOG", cfg.catalog)
    ref = land(cfg, PRICES, [_price(valid_date=DAYS[0], close=9.125)], run_id="r2")
    monkeypatch.setattr(
        publish,
        "conform",
        lambda c, t, now=None, future_tolerance_s=300: rules.conform(c, t, now=NOW),
    )
    assert cli.main(["publish"]) == 3
    out = capsys.readouterr()
    reports = "".join(p.read_text() for p in (cfg.data_root / "reports").rglob("*.json"))
    qdir = cfg.landing / "_quarantine" / "prices_v1" / ref.batch_id
    public = out.out + out.err + reports + (qdir / "reason.json").read_text()
    assert ref.batch_id in public
    for private in ("X1", "7.25", "9.125", "2026-10-26"):
        assert private not in public
        assert private in (qdir / "conflicts.json").read_text()


def test_a_failure_to_collect_the_rows_never_changes_the_outcome(market, monkeypatch):
    cfg, _ = market

    def boom(*a):
        raise RuntimeError("X1 at 9.125")

    monkeypatch.setattr(publish, "_conflict_sample", boom)
    rep, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=9.125)])
    assert rep.errors == [] and rep.exit_code == 3
    assert not (qdir / "conflicts.json").exists()
    assert json.loads((qdir / "reason.json").read_text()) == {
        "reasons": ["conflicting_republish:1"],
        "run_id": rep.run_id,
        "conflicts_error": "RuntimeError",
    }


@pytest.mark.parametrize("batches", [1, 2])
def test_a_failure_to_write_the_rows_never_changes_the_outcome(market, monkeypatch, batches):
    cfg, _ = market
    real = publish.Path.write_text

    def full(self, *a, **k):
        if self.name == "conflicts.json":
            raise OSError(28, "No space left on device")
        return real(self, *a, **k)

    monkeypatch.setattr(publish.Path, "write_text", full)
    if batches == 2:
        land(cfg, PRICES, [_price(source_symbol="X9")], run_id="r3")
    rep, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=9.125)])
    assert (rep.errors, rep.exit_code, len(rep.published)) == ([], 3, batches - 1)
    assert json.loads((qdir / "reason.json").read_text())["conflicts_error"] == "OSError"


def test_a_query_that_fails_leaves_the_run_going(market, monkeypatch):
    cfg, _ = market
    monkeypatch.setattr(publish, "_as_text", lambda *a: "no_such_function(1)")
    land(cfg, PRICES, [_price(source_symbol="X9")], run_id="r3")
    rep, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=9.125)])
    assert (rep.errors, len(rep.published)) == ([], 1)
    assert json.loads((qdir / "reason.json").read_text())["conflicts_error"] == "CatalogException"


def _move_back(cfg, qdir):
    dest = cfg.landing / qdir.parent.name / qdir.name
    dest.parent.mkdir(exist_ok=True)
    shutil.move(qdir, dest)


def test_moved_back_and_refused_again_the_file_is_the_new_one(market):
    cfg, _ = market
    first, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=9.0)])
    _move_back(cfg, qdir)
    second = publish_pending(cfg, now=NOW)
    assert _shown(qdir)["run_id"] == second.run_id != first.run_id


def test_moved_back_and_refused_for_another_reason_no_file_is_left(market):
    cfg, _ = market
    _, qdir = _refused(cfg, [_price(valid_date=DAYS[0], close=9.0)])
    (qdir / "data.parquet").write_bytes(b"torn")
    _move_back(cfg, qdir)
    rep = publish_pending(cfg, now=NOW)
    assert rep.quarantined[0]["reasons"] == ["manifest_mismatch:file_sha256"]
    assert not (qdir / "conflicts.json").exists()


def test_a_stale_file_does_not_follow_a_batch_that_publishes(market):
    cfg, _ = market
    ref = land(cfg, PRICES, [_price(source_symbol="X9")], run_id="r2")
    (ref.path / "conflicts.json").write_text("{}")
    rep = publish_pending(cfg, now=NOW)
    assert rep.exit_code == 0, rep.to_json()
    done = cfg.landing / "_published" / "prices_v1" / ref.batch_id
    assert sorted(p.name for p in done.iterdir()) == ["batch.json", "data.parquet"]


def test_a_refusal_without_a_stored_value_writes_no_file(approved):
    _, qdir = _refused(approved, [fund_row(entity_value="0000000001")], FUNDAMENTALS)
    assert not (qdir / "conflicts.json").exists()


@pytest.mark.postgres
def test_rows_are_shown_on_a_postgres_catalogue(pg_cfg):
    approve_contract(pg_cfg, ENTITY_OBSERVATIONS, "test")
    approve_contract(pg_cfg, FUNDAMENTALS, "test")
    land(pg_cfg, ENTITY_OBSERVATIONS, [obs_rows()])
    land(pg_cfg, FUNDAMENTALS, [fund_row()])
    assert publish_pending(pg_cfg, now=NOW).exit_code == 0
    _, qdir = _refused(pg_cfg, [fund_row(value=fund_row()["value"] + 1)], FUNDAMENTALS)
    assert list(_shown(qdir)["rows"][0]["changed"]) == ["value"]


def test_the_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("OPEN_DATA_STORE_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("OPEN_DATA_STORE_CATALOG", "x")
    name = "OPEN_DATA_STORE_QUARANTINE_SAMPLE_ROWS"
    monkeypatch.delenv(name, raising=False)
    assert StoreConfig.from_env().quarantine_sample_rows == 20
    monkeypatch.setenv(name, "3")
    assert StoreConfig.from_env().quarantine_sample_rows == 3
    monkeypatch.setenv(name, "-1")
    with pytest.raises(RuntimeError, match=name):
        StoreConfig.from_env()
    with pytest.raises(ValueError, match="quarantine_sample_rows"):
        StoreConfig(data_root=tmp_path, catalog="x", quarantine_sample_rows=-1)
