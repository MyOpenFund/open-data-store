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

    from open_data_store.contracts.rules import BatchInvalid
    from open_data_store.contracts.standard.sources import SOURCES
    from open_data_store.sources import sources_table
    from open_data_store.writer import write_batch

    t0 = datetime(2026, 3, 1, 12, tzinfo=UTC)
    table = sources_table([_src("a", "one"), _src("a", "two")], known_at=t0)
    with pytest.raises(BatchInvalid, match="duplicate_natural_key"):
        write_batch(SOURCES, table, landing_root=tmp_path, run_id="r", producer="t", now=t0)
