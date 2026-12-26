"""docs/PUBLIC_API.md is the public surface, and this test keeps it.

Every row resolves (a class member by its kind), the rows equal the pinned NAMES, every callable
keeps the parameters it has (a new one must come last with a default), every constant keeps its
type, and the environment names, entry-point groups and CLI commands keep their values. A failure
here means a consumer may break: update the table and the pinned lists together, on purpose, with
a CHANGELOG line."""

import dataclasses
import importlib
import inspect
import re
from pathlib import Path

import pytest

DOC = Path(__file__).resolve().parents[1] / "docs" / "PUBLIC_API.md"
ROW = re.compile(r"^\| `(open_data_store(?:\.\w+)*)` \| `([\w.]+)` \| (\w+) \|", re.M)
TABLE_LINE = re.compile(r"^\| `open_data_store", re.M)
KIND = {
    inspect.Parameter.POSITIONAL_ONLY: "pos",
    inspect.Parameter.POSITIONAL_OR_KEYWORD: "pk",
    inspect.Parameter.VAR_POSITIONAL: "*",
    inspect.Parameter.KEYWORD_ONLY: "kw",
    inspect.Parameter.VAR_KEYWORD: "**",
}
# values consumers write in their own environments and pyproject.toml
VALUES = {
    "open_data_store.config.ENV_DATA_ROOT": "OPEN_DATA_STORE_DATA_ROOT",
    "open_data_store.config.ENV_CATALOG": "OPEN_DATA_STORE_CATALOG",
    "open_data_store.contracts.registry.GROUP": "open_data_store.contracts",
    "open_data_store.sources.GROUP": "open_data_store.sources",
}
CONTRACT = "open_data_store.contracts.base.Contract"
CLI_COMMANDS = (["contracts", "list"], ["contracts", "approve"], ["publish"])

NAMES = frozenset(
    {
        "open_data_store.publisher",
        "open_data_store.sources",
        "open_data_store.cli.main",
        "open_data_store.config.ENV_CATALOG",
        "open_data_store.config.ENV_DATA_ROOT",
        "open_data_store.config.StoreConfig",
        "open_data_store.config.StoreConfig.from_env",
        "open_data_store.config.StoreConfig.lake_data",
        "open_data_store.config.StoreConfig.landing",
        "open_data_store.contracts.standard",
        "open_data_store.contracts.base.Column",
        "open_data_store.contracts.base.Contract",
        "open_data_store.contracts.base.Contract.column",
        "open_data_store.contracts.base.Contract.fingerprint",
        "open_data_store.contracts.base.Contract.major",
        "open_data_store.contracts.base.Contract.schema",
        "open_data_store.contracts.base.Contract.table_name",
        "open_data_store.contracts.registry.GROUP",
        "open_data_store.contracts.registry.discover_contracts",
        "open_data_store.contracts.rules.BatchInvalid",
        "open_data_store.contracts.rules.BatchInvalid.reasons",
        "open_data_store.contracts.rules.conform",
        "open_data_store.contracts.rules.validate_contract",
        "open_data_store.contracts.standard.ENTITY_OBSERVATIONS",
        "open_data_store.contracts.standard.FILINGS",
        "open_data_store.contracts.standard.FILING_STATEMENTS",
        "open_data_store.contracts.standard.FUNDAMENTALS",
        "open_data_store.contracts.standard._common.BITEMPORAL_COLUMNS",
        "open_data_store.contracts.standard.market.ACTION_TYPES",
        "open_data_store.contracts.standard.market.ASSET_CLASSES",
        "open_data_store.contracts.standard.market.CATALOG_MEMBERS",
        "open_data_store.contracts.standard.market.CORPORATE_ACTIONS",
        "open_data_store.contracts.standard.market.FETCH_LOG",
        "open_data_store.contracts.standard.market.FETCH_STATUSES",
        "open_data_store.contracts.standard.market.INCEPTION_BASES",
        "open_data_store.contracts.standard.market.INDEX_CALENDAR",
        "open_data_store.contracts.standard.market.INDEX_CHANGES",
        "open_data_store.contracts.standard.market.INDEX_SNAPSHOTS",
        "open_data_store.contracts.standard.market.INSTRUMENT_IDENTIFIERS",
        "open_data_store.contracts.standard.market.INSTRUMENT_PROFILES",
        "open_data_store.contracts.standard.market.INSTRUMENT_TYPES",
        "open_data_store.contracts.standard.market.LEGAL_FORMS",
        "open_data_store.contracts.standard.market.LINK_REASONS",
        "open_data_store.contracts.standard.market.MARKET_CONTRACTS",
        "open_data_store.contracts.standard.market.MARKET_ID_SCHEMES",
        "open_data_store.contracts.standard.market.PER_SHARE_BASES",
        "open_data_store.contracts.standard.market.PRICES",
        "open_data_store.contracts.standard.market.PROFILE_STATUSES",
        "open_data_store.contracts.standard.market.VENDOR_TOTAL_RETURN",
        "open_data_store.contracts.standard.market.VOLUME_BASES",
        "open_data_store.contracts.standard.sources.SOURCES",
        "open_data_store.lake.connect",
        "open_data_store.market._mapping.MAX_LISTED",
        "open_data_store.market._mapping.resolve",
        "open_data_store.market._mapping.symbol_mappings",
        "open_data_store.market._mapping.symbol_token",
        "open_data_store.market.asof.asof",
        "open_data_store.market.asof.latest",
        "open_data_store.market.asof.sessions",
        "open_data_store.market.catalog.catalog_intervals",
        "open_data_store.market.coverage.COVERAGE_PER_MEMBER_SCHEMA",
        "open_data_store.market.coverage.COVERAGE_PER_SESSION_SCHEMA",
        "open_data_store.market.coverage.CoverageResult",
        "open_data_store.market.coverage.DEFAULT_MAX_MISSING_SHARE",
        "open_data_store.market.coverage.DEFAULT_MIN_DELISTING_GAP_SESSIONS",
        "open_data_store.market.coverage.FAILED_FETCH_STATUSES",
        "open_data_store.market.coverage.FETCH_COVERAGE_SCHEMA",
        "open_data_store.market.coverage.NO_DATA_STATUSES",
        "open_data_store.market.coverage.coverage",
        "open_data_store.market.coverage.delisting_exits",
        "open_data_store.market.membership.DEFAULT_STALENESS_DAYS",
        "open_data_store.market.membership.INTERVALS_SCHEMA",
        "open_data_store.market.membership.membership_intervals",
        "open_data_store.market.membership.unresolved_members",
        "open_data_store.market.returns.RESOLVED_ACTIONS_SCHEMA",
        "open_data_store.market.returns.RESOLVED_PRICES_SCHEMA",
        "open_data_store.market.returns.resolve_actions",
        "open_data_store.market.returns.resolve_prices",
        "open_data_store.market.returns.total_return",
        "open_data_store.market.store.MarketInputs",
        "open_data_store.market.store.load_market_inputs",
        "open_data_store.publisher.PublishReport",
        "open_data_store.publisher.PublishReport.exit_code",
        "open_data_store.publisher.PublishReport.to_json",
        "open_data_store.publisher.approve_contract",
        "open_data_store.publisher.publish_pending",
        "open_data_store.reader.Recipe",
        "open_data_store.reader.Store",
        "open_data_store.reader.Store.__enter__",
        "open_data_store.reader.Store.__exit__",
        "open_data_store.reader.Store.assemble",
        "open_data_store.reader.Store.close",
        "open_data_store.reader.Store.con",
        "open_data_store.reader.Store.datasets",
        "open_data_store.reader.Store.describe",
        "open_data_store.reader.Store.freshness",
        "open_data_store.reader.Store.is_published",
        "open_data_store.reader.Store.open",
        "open_data_store.reader.Store.read_asof",
        "open_data_store.reader.export",
        "open_data_store.reader.api.UnknownDataset",
        "open_data_store.sources.ContractError",
        "open_data_store.sources.GROUP",
        "open_data_store.sources.SOURCE_CODE_PATTERN",
        "open_data_store.sources.SourceInfo",
        "open_data_store.sources.describe_sources",
        "open_data_store.sources.discover_sources",
        "open_data_store.sources.infos_from_table",
        "open_data_store.sources.parse_flag",
        "open_data_store.sources.published_sources",
        "open_data_store.sources.sources_table",
        "open_data_store.writer.write_batch",
        "open_data_store.writer.batch.BatchRef",
        "open_data_store.writer.batch.BatchRef.batch_id",
        "open_data_store.writer.batch.BatchRef.created",
        "open_data_store.writer.batch.BatchRef.path",
        "open_data_store.writer.batch.BatchRef.rows",
        "open_data_store.writer.batch.batch_id_for",
        "open_data_store.writer.batch.content_hash",
        "open_data_store.writer.batch.write_batch",
    }
)

MEMBERS = {
    "open_data_store.config.StoreConfig.from_env": "classmethod",
    "open_data_store.config.StoreConfig.lake_data": "property",
    "open_data_store.config.StoreConfig.landing": "property",
    "open_data_store.contracts.base.Contract.column": "method",
    "open_data_store.contracts.base.Contract.fingerprint": "method",
    "open_data_store.contracts.base.Contract.major": "property",
    "open_data_store.contracts.base.Contract.schema": "property",
    "open_data_store.contracts.base.Contract.table_name": "property",
    "open_data_store.contracts.rules.BatchInvalid.reasons": "attribute",
    "open_data_store.publisher.PublishReport.exit_code": "property",
    "open_data_store.publisher.PublishReport.to_json": "method",
    "open_data_store.reader.Store.__enter__": "method",
    "open_data_store.reader.Store.__exit__": "method",
    "open_data_store.reader.Store.assemble": "method",
    "open_data_store.reader.Store.close": "method",
    "open_data_store.reader.Store.con": "attribute",
    "open_data_store.reader.Store.datasets": "method",
    "open_data_store.reader.Store.describe": "method",
    "open_data_store.reader.Store.freshness": "method",
    "open_data_store.reader.Store.is_published": "method",
    "open_data_store.reader.Store.open": "classmethod",
    "open_data_store.reader.Store.read_asof": "method",
    "open_data_store.writer.batch.BatchRef.batch_id": "field",
    "open_data_store.writer.batch.BatchRef.created": "field",
    "open_data_store.writer.batch.BatchRef.path": "field",
    "open_data_store.writer.batch.BatchRef.rows": "field",
}

CONSTANT_TYPES = {
    "open_data_store.config.ENV_CATALOG": "builtins.str",
    "open_data_store.config.ENV_DATA_ROOT": "builtins.str",
    "open_data_store.contracts.registry.GROUP": "builtins.str",
    "open_data_store.contracts.standard.ENTITY_OBSERVATIONS": CONTRACT,
    "open_data_store.contracts.standard.FILINGS": CONTRACT,
    "open_data_store.contracts.standard.FILING_STATEMENTS": CONTRACT,
    "open_data_store.contracts.standard.FUNDAMENTALS": CONTRACT,
    "open_data_store.contracts.standard._common.BITEMPORAL_COLUMNS": "builtins.tuple",
    "open_data_store.contracts.standard.market.ACTION_TYPES": "builtins.tuple",
    "open_data_store.contracts.standard.market.ASSET_CLASSES": "builtins.tuple",
    "open_data_store.contracts.standard.market.CATALOG_MEMBERS": CONTRACT,
    "open_data_store.contracts.standard.market.CORPORATE_ACTIONS": CONTRACT,
    "open_data_store.contracts.standard.market.FETCH_LOG": CONTRACT,
    "open_data_store.contracts.standard.market.FETCH_STATUSES": "builtins.tuple",
    "open_data_store.contracts.standard.market.INCEPTION_BASES": "builtins.tuple",
    "open_data_store.contracts.standard.market.INDEX_CALENDAR": CONTRACT,
    "open_data_store.contracts.standard.market.INDEX_CHANGES": CONTRACT,
    "open_data_store.contracts.standard.market.INDEX_SNAPSHOTS": CONTRACT,
    "open_data_store.contracts.standard.market.INSTRUMENT_IDENTIFIERS": CONTRACT,
    "open_data_store.contracts.standard.market.INSTRUMENT_PROFILES": CONTRACT,
    "open_data_store.contracts.standard.market.INSTRUMENT_TYPES": "builtins.tuple",
    "open_data_store.contracts.standard.market.LEGAL_FORMS": "builtins.tuple",
    "open_data_store.contracts.standard.market.LINK_REASONS": "builtins.tuple",
    "open_data_store.contracts.standard.market.MARKET_CONTRACTS": "builtins.tuple",
    "open_data_store.contracts.standard.market.MARKET_ID_SCHEMES": "builtins.tuple",
    "open_data_store.contracts.standard.market.PER_SHARE_BASES": "builtins.tuple",
    "open_data_store.contracts.standard.market.PRICES": CONTRACT,
    "open_data_store.contracts.standard.market.PROFILE_STATUSES": "builtins.tuple",
    "open_data_store.contracts.standard.market.VENDOR_TOTAL_RETURN": CONTRACT,
    "open_data_store.contracts.standard.market.VOLUME_BASES": "builtins.tuple",
    "open_data_store.contracts.standard.sources.SOURCES": CONTRACT,
    "open_data_store.market._mapping.MAX_LISTED": "builtins.int",
    "open_data_store.market.coverage.COVERAGE_PER_MEMBER_SCHEMA": "pyarrow.lib.Schema",
    "open_data_store.market.coverage.COVERAGE_PER_SESSION_SCHEMA": "pyarrow.lib.Schema",
    "open_data_store.market.coverage.DEFAULT_MAX_MISSING_SHARE": "builtins.float",
    "open_data_store.market.coverage.DEFAULT_MIN_DELISTING_GAP_SESSIONS": "builtins.int",
    "open_data_store.market.coverage.FAILED_FETCH_STATUSES": "builtins.tuple",
    "open_data_store.market.coverage.FETCH_COVERAGE_SCHEMA": "pyarrow.lib.Schema",
    "open_data_store.market.coverage.NO_DATA_STATUSES": "builtins.tuple",
    "open_data_store.market.membership.DEFAULT_STALENESS_DAYS": "builtins.int",
    "open_data_store.market.membership.INTERVALS_SCHEMA": "pyarrow.lib.Schema",
    "open_data_store.market.returns.RESOLVED_ACTIONS_SCHEMA": "pyarrow.lib.Schema",
    "open_data_store.market.returns.RESOLVED_PRICES_SCHEMA": "pyarrow.lib.Schema",
    "open_data_store.sources.GROUP": "builtins.str",
    "open_data_store.sources.SOURCE_CODE_PATTERN": "re.Pattern",
}

SIGNATURES = {
    "open_data_store.cli.main": ("argv:pk=",),
    "open_data_store.config.StoreConfig": (
        "data_root:pk",
        "catalog:pk",
        "data_inlining_row_limit:pk=",
        "known_at_future_tolerance_s:pk=",
        "resolving_schemes:pk=",
        "single_valued_schemes:pk=",
        "dropped_enrichments_degrade:pk=",
        "quarantine_sample_rows:pk=",
    ),
    "open_data_store.config.StoreConfig.from_env": (),
    "open_data_store.contracts.base.Column": (
        "name:pk",
        "type:pk",
        "nullable:pk=",
        "allowed:pk=",
        "doc:pk=",
    ),
    "open_data_store.contracts.base.Contract": (
        "name:pk",
        "version:pk",
        "kind:pk",
        "owner:pk",
        "licence:pk",
        "columns:pk",
        "natural_key:pk",
        "entity_column_pair:pk=",
        "partition_by:pk=",
        "doc:pk=",
        "checks:pk=",
        "resolves_entities:pk=",
        "requires_declared_source:pk=",
    ),
    "open_data_store.contracts.base.Contract.column": ("self:pk", "name:pk"),
    "open_data_store.contracts.base.Contract.fingerprint": ("self:pk",),
    "open_data_store.contracts.registry.discover_contracts": ("extra:pk=",),
    "open_data_store.contracts.rules.conform": (
        "contract:pk",
        "table:pk",
        "now:kw=",
        "future_tolerance_s:kw=",
    ),
    "open_data_store.contracts.rules.validate_contract": ("c:pk",),
    "open_data_store.lake.connect": ("cfg:pk", "read_only:kw"),
    "open_data_store.market._mapping.resolve": ("mappings:pk", "token:pk", "on:pk"),
    "open_data_store.market._mapping.symbol_mappings": ("identifiers:pk",),
    "open_data_store.market._mapping.symbol_token": ("source_code:pk", "source_symbol:pk"),
    "open_data_store.market.asof.asof": ("table:pk", "natural_key:pk", "as_of:pk"),
    "open_data_store.market.asof.latest": ("table:pk", "natural_key:pk"),
    "open_data_store.market.asof.sessions": ("mic:pk", "start:pk", "end:pk"),
    "open_data_store.market.catalog.catalog_intervals": (
        "catalog_members:pk",
        "profiles:pk",
        "prices_resolved:pk",
        "catalog_code:kw",
        "as_of:kw",
        "exits:kw=",
        "profile_precedence:kw=",
    ),
    "open_data_store.market.coverage.CoverageResult": (
        "per_member:pk",
        "per_session:pk",
        "passed:pk",
    ),
    "open_data_store.market.coverage.coverage": (
        "intervals:pk",
        "prices_resolved:pk",
        "sessions:pk",
        "fetch_coverage:pk=",
        "unresolved:kw=",
        "max_missing_share:kw=",
        "min_delisting_gap_sessions:kw=",
    ),
    "open_data_store.market.coverage.delisting_exits": (
        "intervals:pk",
        "prices_resolved:pk",
        "sessions:pk",
        "rule:kw=",
        "fixed_return:kw=",
        "post_prices:kw=",
        "fetch_coverage:kw=",
        "min_delisting_gap_sessions:kw=",
    ),
    "open_data_store.market.membership.membership_intervals": (
        "snapshots:pk",
        "identifiers:pk",
        "index_code:kw",
        "as_of:kw",
        "staleness_days:kw=",
        "precedence:kw=",
        "calendar:kw=",
        "changes:kw=",
    ),
    "open_data_store.market.membership.unresolved_members": (
        "snapshots:pk",
        "identifiers:pk",
        "index_code:kw",
        "as_of:kw",
        "staleness_days:kw=",
        "precedence:kw=",
        "calendar:kw=",
        "changes:kw=",
    ),
    "open_data_store.market.returns.resolve_actions": (
        "actions:pk",
        "identifiers:pk",
        "as_of:kw",
        "precedence:kw",
    ),
    "open_data_store.market.returns.resolve_prices": (
        "prices:pk",
        "identifiers:pk",
        "as_of:kw",
        "precedence:kw",
    ),
    "open_data_store.market.returns.total_return": (
        "prices:pk",
        "actions:pk",
        "sessions:pk",
        "reinvest_at:kw=",
    ),
    "open_data_store.market.store.MarketInputs": (
        "prices:pk",
        "actions:pk",
        "snapshots:pk",
        "identifiers:pk",
        "fetch_log:pk",
        "calendar:pk=",
        "changes:pk=",
        "profiles:pk=",
        "catalog_members:pk=",
    ),
    "open_data_store.market.store.load_market_inputs": (
        "store:pk",
        "as_of:kw",
        "identifiers_as_of:kw=",
    ),
    "open_data_store.publisher.PublishReport": (
        "run_id:pk",
        "started_at:pk",
        "published:pk=",
        "skipped_duplicates:pk=",
        "skipped_rows:pk=",
        "quarantined:pk=",
        "errors:pk=",
        "left_pending:pk=",
        "fatal:pk=",
        "finished_at:pk=",
        "dropped_enrichments:pk=",
        "dropped_enrichments_degrade:pk=",
    ),
    "open_data_store.publisher.PublishReport.to_json": ("self:pk",),
    "open_data_store.publisher.approve_contract": (
        "cfg:pk",
        "contract:pk",
        "approved_by:pk",
        "force:kw=",
    ),
    "open_data_store.publisher.publish_pending": (
        "cfg:pk",
        "run_id:kw=",
        "resolving_schemes:kw=",
        "single_valued_schemes:kw=",
        "contracts:kw=",
        "now:kw=",
        "tables:kw=",
    ),
    "open_data_store.reader.Recipe": ("name:pk", "version:pk", "inputs:pk", "sql:pk"),
    "open_data_store.reader.Store": ("cfg:pk",),
    "open_data_store.reader.Store.__enter__": ("self:pk",),
    "open_data_store.reader.Store.__exit__": ("self:pk", "exc:*"),
    "open_data_store.reader.Store.assemble": ("self:pk", "recipe:pk", "as_of:pk=", "save:kw="),
    "open_data_store.reader.Store.close": ("self:pk",),
    "open_data_store.reader.Store.datasets": ("self:pk",),
    "open_data_store.reader.Store.describe": ("self:pk", "dataset:pk"),
    "open_data_store.reader.Store.freshness": ("self:pk",),
    "open_data_store.reader.Store.is_published": ("self:pk", "dataset:pk"),
    "open_data_store.reader.Store.open": ("cfg:pk=",),
    "open_data_store.reader.Store.read_asof": (
        "self:pk",
        "dataset:pk",
        "as_of:pk=",
        "filters:kw=",
        "columns:kw=",
        "limit:kw=",
        "where:kw=",
        "snapshot:kw=",
        "vintages:kw=",
    ),
    "open_data_store.reader.export": ("table:pk", "path:pk"),
    "open_data_store.sources.SourceInfo": (
        "code:pk",
        "licence:pk",
        "terms_url:pk=",
        "attribution:pk=",
        "redistribution:pk=",
        "public_display:pk=",
        "ml_training:pk=",
        "origin:pk=",
    ),
    "open_data_store.sources.describe_sources": ("store:pk=", "present:kw="),
    "open_data_store.sources.discover_sources": ("extra:pk=",),
    "open_data_store.sources.infos_from_table": ("table:pk",),
    "open_data_store.sources.parse_flag": ("value:pk",),
    "open_data_store.sources.published_sources": ("store:pk", "as_of:kw="),
    "open_data_store.sources.sources_table": ("infos:pk", "known_at:kw"),
    "open_data_store.writer.write_batch": (
        "contract:pk",
        "table:pk",
        "landing_root:kw",
        "run_id:kw",
        "producer:kw",
        "source_inputs:kw=",
        "now:kw=",
        "future_tolerance_s:kw=",
    ),
    "open_data_store.writer.batch.BatchRef": ("batch_id:pk", "path:pk", "rows:pk", "created:pk"),
    "open_data_store.writer.batch.batch_id_for": ("contract:pk", "rows_hash:pk"),
    "open_data_store.writer.batch.content_hash": ("table:pk",),
    "open_data_store.writer.batch.write_batch": (
        "contract:pk",
        "table:pk",
        "landing_root:kw",
        "run_id:kw",
        "producer:kw",
        "source_inputs:kw=",
        "now:kw=",
        "future_tolerance_s:kw=",
    ),
}


def _rows() -> list[tuple[str, str, str]]:
    return ROW.findall(DOC.read_text(encoding="utf-8"))


def _module(dotted: str):
    return importlib.import_module(dotted)


def _resolve(module: str, name: str):
    mod = _module(module)
    if "." not in name and not hasattr(mod, name):
        return _module(f"{module}.{name}")  # a submodule imported whole
    obj = mod
    for part in name.split("."):
        obj = getattr(obj, part)
    return obj


def _split(dotted: str) -> tuple[str, str]:
    for module, name, _ in _rows():
        if f"{module}.{name}" == dotted:
            return module, name
    raise KeyError(dotted)


def _params(obj) -> list[str]:
    return [
        f"{p.name}:{KIND[p.kind]}{'=' if p.default is not p.empty else ''}"
        for p in inspect.signature(obj).parameters.values()
    ]


def test_every_table_row_is_parsed_and_listed_once():
    text = DOC.read_text(encoding="utf-8")
    rows = _rows()
    assert len(rows) == len(TABLE_LINE.findall(text)), "a table row does not match the row format"
    dotted = [f"{m}.{n}" for m, n, _ in rows]
    assert len(dotted) == len(set(dotted)), "a name is listed twice"
    assert set(dotted) == NAMES


@pytest.mark.parametrize("dotted", sorted(NAMES - set(MEMBERS)))
def test_every_name_imports(dotted):
    _resolve(*_split(dotted))


@pytest.mark.parametrize("dotted", sorted(MEMBERS))
def test_every_member_keeps_its_kind(dotted):
    module, name = _split(dotted)
    cls_name, attr = name.split(".")
    cls = getattr(_module(module), cls_name)
    kind = MEMBERS[dotted]
    static = inspect.getattr_static(cls, attr, None)
    if kind == "property":
        assert isinstance(static, property), dotted
    elif kind == "classmethod":
        assert isinstance(static, classmethod), dotted
    elif kind == "method":
        assert inspect.isfunction(static), dotted
    elif kind == "field":
        assert attr in {f.name for f in dataclasses.fields(cls)}, dotted
    elif kind == "attribute":  # set on the instance
        assert re.search(rf"self\.{attr}\s*=", inspect.getsource(cls)), dotted
    else:
        pytest.fail(f"unknown member kind {kind}")


@pytest.mark.parametrize("dotted", sorted(SIGNATURES))
def test_signatures_only_grow(dotted):
    """Existing parameters keep their name, order, kind and default-ness; any new one is last
    and has a default (or is *args / **kwargs), so every call that worked still works."""
    pinned = list(SIGNATURES[dotted])
    now = _params(_resolve(*_split(dotted)))
    assert now[: len(pinned)] == pinned, f"{dotted}: {now}"
    for extra in now[len(pinned) :]:
        assert extra.endswith("=") or extra.split(":")[1] in ("*", "**"), f"{dotted}: {extra}"


@pytest.mark.parametrize("dotted", sorted(CONSTANT_TYPES))
def test_constants_keep_their_type(dotted):
    obj = _resolve(*_split(dotted))
    assert f"{type(obj).__module__}.{type(obj).__qualname__}" == CONSTANT_TYPES[dotted]


@pytest.mark.parametrize("dotted", sorted(VALUES))
def test_names_consumers_write_keep_their_value(dotted):
    assert _resolve(*_split(dotted)) == VALUES[dotted]


KINDS = {
    "function",
    "class",
    "method",
    "classmethod",
    "exception",
    "constant",
    "contract",
    "module",
    "property",
    "field",
    "attribute",
}


def test_every_row_has_its_pin():
    """A new row cannot slip past the guard: its kind is known, a member row is in MEMBERS
    with the same kind, a constant in CONSTANT_TYPES, and anything callable in SIGNATURES."""
    for module, name, kind in _rows():
        dotted = f"{module}.{name}"
        assert kind in KINDS, dotted
        if "." in name:
            assert MEMBERS.get(dotted) == kind, dotted
        if kind in ("constant", "contract"):
            assert dotted in CONSTANT_TYPES, dotted
        if dotted in MEMBERS and kind not in ("method", "classmethod"):
            continue
        obj = _resolve(module, name)
        is_exception = inspect.isclass(obj) and issubclass(obj, BaseException)
        if callable(obj) and not is_exception and not inspect.ismodule(obj):
            assert dotted in SIGNATURES, dotted


@pytest.mark.parametrize("argv", CLI_COMMANDS, ids=" ".join)
def test_cli_commands_exist(argv, capsys):
    from open_data_store.cli import main

    with pytest.raises(SystemExit) as exc:
        main([*argv, "--help"])
    assert exc.value.code == 0
    assert "usage:" in capsys.readouterr().out
