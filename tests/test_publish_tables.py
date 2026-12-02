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
