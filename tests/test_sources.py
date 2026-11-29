import pytest

from open_data_store import sources
from open_data_store.contracts.base import ContractError
from open_data_store.sources import GROUP, ORIGINS, SourceInfo, discover_sources, parse_flag


def _src(code, licence="L", **kw):
    return SourceInfo(code, licence, terms_url="https://x", attribution="a", **kw)


def test_source_info_defaults():
    s = SourceInfo("my_broker", "terms")
    assert s.redistribution is None
    assert s.public_display is None
    assert s.ml_training is None
    assert s.origin == "adapter"
    assert s.terms_url == "" and s.attribution == ""


@pytest.mark.parametrize("bad", ["My_Broker", "my-broker", "a" * 64, " x"])
def test_source_info_refuses_bad_code(bad):
    with pytest.raises(ContractError, match=r"\[a-z\]\[a-z0-9_\]\{0,62\}"):
        SourceInfo(bad, "terms")


@pytest.mark.parametrize("kw", [{"licence": ""}, {"licence": "  "}, {"origin": "user"}])
def test_source_info_refuses_empty_licence_and_bad_origin(kw):
    args = {"licence": "terms", **kw}
    with pytest.raises(ContractError):
        SourceInfo("my_broker", **args)


def test_origins():
    assert ORIGINS == ("adapter", "file", "operator")


def test_parse_flag():
    assert parse_flag("TRUE") is True
    assert parse_flag("False") is False
    assert parse_flag("yes") is True
    assert parse_flag("1") is True
    assert parse_flag("0") is False
    assert parse_flag("") is None
    assert parse_flag(None) is None
    assert parse_flag(True) is True
    with pytest.raises(ValueError):
        parse_flag("maybe")


def test_gate_functions_are_gone():
    for name in ("filter_sources", "restricted_codes", "ml_forbidden_codes"):
        assert not hasattr(sources, name)


def test_conflicting_declarations_raise():
    with pytest.raises(ContractError):
        discover_sources([_src("a", licence="X"), _src("a", licence="Y")])


def test_identical_redeclaration_ok():
    assert discover_sources([_src("a"), _src("a")])["a"].code == "a"


@pytest.mark.parametrize("bad", ["", " tiingo", "tiingo ", "Tiingo", "ti-ingo", "1tiingo", "_x"])
def test_bad_source_code_raises(bad):
    with pytest.raises(ContractError, match="code"):
        _src(bad)


@pytest.mark.parametrize("good", ["a", "sec", "srcx_2", "a" * 63])
def test_good_source_code_accepted(good):
    assert _src(good).code == good


class _FakeEntryPoint:
    def __init__(self, declared):
        self.declared = declared

    def load(self):
        return lambda: list(self.declared)


def test_discover_sources_reads_the_entry_point_group(monkeypatch):
    asked = []

    def fake_entry_points(*, group):
        asked.append(group)
        return [_FakeEntryPoint([_src("plug")]), _FakeEntryPoint([_src("open1")])]

    monkeypatch.setattr(sources, "entry_points", fake_entry_points)
    got = discover_sources([_src("extra")])
    assert asked == [GROUP]
    assert sorted(got) == ["extra", "open1", "plug"]


def test_entry_point_conflicting_with_extra_raises(monkeypatch):
    monkeypatch.setattr(sources, "entry_points", lambda *, group: [_FakeEntryPoint([_src("plug")])])
    with pytest.raises(ContractError, match="plug"):
        discover_sources([_src("plug", licence="other")])


def test_sources_table_roundtrip():
    from datetime import UTC, datetime

    from open_data_store.sources import infos_from_table, sources_table

    t0 = datetime(2026, 3, 1, 12, tzinfo=UTC)
    a = _src("a", redistribution=False, origin="file")
    b = _src("b", ml_training=None, public_display=True)
    table = sources_table([a, b], known_at=t0)
    assert table.column("valid_date").to_pylist() == [t0.date()] * 2
    assert set(table.column("known_at_kind").to_pylist()) == {"collected"}
    assert table.column("source_doc_id").null_count == 2
    assert infos_from_table(table) == {"a": a, "b": b}


def test_sources_table_requires_aware_known_at():
    from datetime import datetime

    from open_data_store.sources import sources_table

    with pytest.raises(ValueError, match="timezone"):
        sources_table([_src("a")], known_at=datetime(2026, 3, 1))


def test_infos_from_table_latest_declaration_wins():
    from datetime import UTC, datetime

    import pyarrow as pa

    from open_data_store.sources import infos_from_table, sources_table

    old = sources_table([_src("a", "old")], known_at=datetime(2026, 1, 1, tzinfo=UTC))
    new = sources_table([_src("a", "new")], known_at=datetime(2026, 2, 1, tzinfo=UTC))
    assert infos_from_table(pa.concat_tables([new, old]))["a"].licence == "new"


def test_two_declarations_of_one_code_in_one_batch_refused(tmp_path):
    from datetime import UTC, datetime

    import pyarrow as pa

    from open_data_store.contracts.rules import BatchInvalid
    from open_data_store.contracts.standard.sources import SOURCES
    from open_data_store.sources import sources_table
    from open_data_store.writer import write_batch

    t0 = datetime(2026, 3, 1, 12, tzinfo=UTC)  # sources_table refuses it earlier: build by hand
    one, two = (sources_table([_src("a", lic)], known_at=t0) for lic in ("one", "two"))
    table = pa.concat_tables([one, two])
    with pytest.raises(BatchInvalid, match="duplicate_natural_key"):
        write_batch(SOURCES, table, landing_root=tmp_path, run_id="r", producer="t", now=t0)


def _declare_at(cfg, info, known_at, run_id):
    from conftest import NOW

    from open_data_store.contracts.standard.sources import SOURCES
    from open_data_store.publisher import approve_contract
    from open_data_store.writer import write_batch

    approve_contract(cfg, SOURCES, "test")
    write_batch(
        SOURCES,
        sources.sources_table([info], known_at=known_at),
        landing_root=cfg.landing,
        run_id=run_id,
        producer="test",
        now=NOW,
    )


def test_published_sources_latest_and_as_of(approved):
    from conftest import NOW, ts

    from open_data_store.publisher import publish_pending
    from open_data_store.reader import Store

    t1, t2 = ts("2026-01-01T00:00:00"), ts("2026-03-01T00:00:00")
    _declare_at(approved, SourceInfo("my_broker", "old terms"), t1, "r1")
    _declare_at(approved, SourceInfo("my_broker", "new terms"), t2, "r2")
    assert publish_pending(approved, now=NOW).exit_code == 0
    with Store.open(approved) as s:
        assert sources.published_sources(s)["my_broker"].licence == "new terms"
        mid = sources.published_sources(s, as_of=ts("2026-02-01T00:00:00"))
        assert mid["my_broker"].licence == "old terms"
        assert sources.published_sources(s, as_of=ts("2025-01-01T00:00:00")) == {}


def test_published_sources_empty_when_not_published(approved):
    from open_data_store.reader import Store

    with Store.open(approved) as s:
        assert sources.published_sources(s) == {}


def test_describe_sources_stored_wins_and_marks_undeclared(approved, monkeypatch):
    from conftest import NOW, ts

    from open_data_store.publisher import publish_pending
    from open_data_store.reader import Store

    monkeypatch.setattr(
        sources,
        "discover_sources",
        lambda extra=None: {"massive": SourceInfo("massive", "adapter terms")},
    )
    assert sources.describe_sources() == {"massive": SourceInfo("massive", "adapter terms")}
    _declare_at(approved, SourceInfo("massive", "stored terms"), ts("2026-01-01T00:00:00"), "r1")
    assert publish_pending(approved, now=NOW).exit_code == 0
    with Store.open(approved) as s:
        got = sources.describe_sources(s, present=["legacy", "massive"])
    assert got["massive"].licence == "stored terms"
    assert got["legacy"] is None


# --- final-review fix wave ---


def test_positional_0_2_0_call_is_refused_naming_the_field():
    """0.2.0 order was (code, licence, terms_url, attribution, access): "restricted" now lands on
    redistribution, which must be a bool or None."""
    with pytest.raises(ContractError, match="redistribution"):
        SourceInfo("x", "lic", "url", "attr", "restricted")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("redistribution", "yes"),
        ("public_display", 1),
        ("ml_training", "false"),
        ("terms_url", None),
        ("attribution", 3),
    ],
)
def test_source_info_field_types(field, value):
    with pytest.raises(ContractError, match=field):
        SourceInfo("my_broker", "terms", **{field: value})


def test_sources_table_dedupes_identical_entries():
    from datetime import UTC, datetime

    from open_data_store.sources import sources_table

    t = sources_table([_src("a"), _src("a"), _src("b")], known_at=datetime(2026, 3, 1, tzinfo=UTC))
    assert t.column("source_code").to_pylist() == ["a", "b"]


def test_sources_table_refuses_two_different_declarations_of_one_code():
    from datetime import UTC, datetime

    from open_data_store.sources import sources_table

    with pytest.raises(ValueError, match="'a'"):
        sources_table(
            [_src("a", "one"), _src("a", "two")], known_at=datetime(2026, 3, 1, tzinfo=UTC)
        )


def _sources_rows(**over):
    from datetime import UTC, datetime

    from open_data_store.sources import sources_table

    t = sources_table([_src("a")], known_at=datetime(2026, 3, 1, tzinfo=UTC))
    row = {**t.to_pylist()[0], **over}
    return t, row


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"source_code": "Bad-Code"}, "invalid_source_code:1"),
        ({"source_code": "a" * 64}, "invalid_source_code:1"),
        ({"licence": "   "}, "blank_licence:1"),
        ({"licence": ""}, "blank_licence:1"),
    ],
)
def test_sources_row_check_refuses_bad_rows(over, reason):
    import pyarrow as pa

    from open_data_store.contracts.rules import BatchInvalid, conform
    from open_data_store.contracts.standard.sources import SOURCES

    t, row = _sources_rows(**over)
    with pytest.raises(BatchInvalid) as exc:
        conform(SOURCES, pa.Table.from_pylist([row], schema=t.schema))
    assert reason in exc.value.reasons


def test_sources_row_check_refuses_unknown_origin():
    import pyarrow as pa

    from open_data_store.contracts.rules import BatchInvalid, conform
    from open_data_store.contracts.standard.sources import SOURCES

    t, row = _sources_rows(origin="user")
    with pytest.raises(BatchInvalid):
        conform(SOURCES, pa.Table.from_pylist([row], schema=t.schema))


def test_sources_row_check_accepts_good_rows():
    from open_data_store.contracts.rules import conform
    from open_data_store.contracts.standard.sources import SOURCES

    t, _ = _sources_rows()
    assert "source_declaration" in SOURCES.checks
    assert conform(SOURCES, t).num_rows == 1


def test_infos_from_table_skips_an_invalid_stored_row_with_a_warning():
    import pyarrow as pa

    from open_data_store.sources import infos_from_table

    t, bad = _sources_rows(source_code="b", licence="  ")
    mixed = pa.concat_tables([t, pa.Table.from_pylist([bad], schema=t.schema)])
    with pytest.warns(UserWarning, match="'b'"):
        got = infos_from_table(mixed)
    assert set(got) == {"a"}
