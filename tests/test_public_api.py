"""docs/PUBLIC_API.md is the public surface: every name imports, the table equals the pinned list,
and every callable keeps the parameters it has (a new parameter must have a default and come last).
A failure here means a consumer may break: update the table, NAMES and SIGNATURES together, on
purpose, with a CHANGELOG line."""

import importlib
import inspect
import re
from pathlib import Path

import pytest

DOC = Path(__file__).resolve().parents[1] / "docs" / "PUBLIC_API.md"
ROW = re.compile(r"^\| `(open_data_store(?:\.\w+)*)` \| `([\w.]+)` \|", re.M)
KIND = {
    inspect.Parameter.POSITIONAL_ONLY: "pos",
    inspect.Parameter.POSITIONAL_OR_KEYWORD: "pk",
    inspect.Parameter.VAR_POSITIONAL: "*",
    inspect.Parameter.KEYWORD_ONLY: "kw",
    inspect.Parameter.VAR_KEYWORD: "**",
}

NAMES = frozenset(
    {
        "open_data_store.config.ENV_CATALOG",
        "open_data_store.config.ENV_DATA_ROOT",
        "open_data_store.config.StoreConfig",
        "open_data_store.contracts.base.Column",
        "open_data_store.contracts.base.Contract",
        "open_data_store.contracts.registry.discover_contracts",
        "open_data_store.contracts.rules.BatchInvalid",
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
        "open_data_store.publisher.approve_contract",
        "open_data_store.publisher.publish_pending",
        "open_data_store.reader.Recipe",
        "open_data_store.reader.Store",
        "open_data_store.reader.Store.assemble",
        "open_data_store.reader.Store.close",
        "open_data_store.reader.Store.datasets",
        "open_data_store.reader.Store.describe",
        "open_data_store.reader.Store.freshness",
        "open_data_store.reader.Store.is_published",
        "open_data_store.reader.Store.open",
        "open_data_store.reader.Store.read_asof",
        "open_data_store.reader.export",
        "open_data_store.reader.api.UnknownDataset",
        "open_data_store.sources.ContractError",
        "open_data_store.sources.SOURCE_CODE_PATTERN",
        "open_data_store.sources.SourceInfo",
        "open_data_store.sources.describe_sources",
        "open_data_store.sources.discover_sources",
        "open_data_store.sources.infos_from_table",
        "open_data_store.sources.parse_flag",
        "open_data_store.sources.published_sources",
        "open_data_store.sources.sources_table",
        "open_data_store.writer.write_batch",
        "open_data_store.writer.batch.batch_id_for",
        "open_data_store.writer.batch.content_hash",
        "open_data_store.writer.batch.write_batch",
    }
)
SIGNATURES = {
    "open_data_store.config.StoreConfig": (
        "data_root:pk",
        "catalog:pk",
        "data_inlining_row_limit:pk=",
        "known_at_future_tolerance_s:pk=",
        "resolving_schemes:pk=",
        "single_valued_schemes:pk=",
    ),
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
    ),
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


def _table() -> list[str]:
    return [f"{m}.{n}" for m, n in ROW.findall(DOC.read_text(encoding="utf-8"))]


def _resolve(dotted: str):
    for cut in range(dotted.count("."), 0, -1):
        parts = dotted.split(".")
        module = ".".join(parts[:cut])
        try:
            obj = importlib.import_module(module)
        except ModuleNotFoundError:
            continue
        for attr in parts[cut:]:
            obj = getattr(obj, attr)
        return obj
    raise ModuleNotFoundError(dotted)


def _params(obj) -> list[str]:
    return [
        f"{p.name}:{KIND[p.kind]}{'=' if p.default is not p.empty else ''}"
        for p in inspect.signature(obj).parameters.values()
    ]


def test_the_table_equals_the_pinned_list():
    table = _table()
    assert len(table) == len(set(table)), "a name is listed twice"
    assert set(table) == NAMES


@pytest.mark.parametrize("dotted", sorted(NAMES))
def test_every_name_imports(dotted):
    _resolve(dotted)


@pytest.mark.parametrize("dotted", sorted(SIGNATURES))
def test_signatures_only_grow(dotted):
    """Existing parameters keep their name, order, kind and default-ness; any new one is last
    and has a default (or is *args / **kwargs), so every call that worked still works."""
    pinned = list(SIGNATURES[dotted])
    now = _params(_resolve(dotted))
    assert now[: len(pinned)] == pinned, f"{dotted}: {now}"
    for extra in now[len(pinned) :]:
        assert extra.endswith("=") or extra.split(":")[1] in ("*", "**"), f"{dotted}: {extra}"


def test_every_callable_has_a_pinned_signature():
    for dotted in NAMES:
        obj = _resolve(dotted)
        if inspect.isclass(obj) and issubclass(obj, BaseException):
            continue
        if callable(obj) and not isinstance(obj, (tuple, frozenset)):
            assert dotted in SIGNATURES, dotted


def test_catalog_intervals_keywords_are_keyword_only():
    from open_data_store.market.catalog import catalog_intervals

    params = inspect.signature(catalog_intervals).parameters
    assert all(params[p].kind is inspect.Parameter.KEYWORD_ONLY for p in list(params)[3:])
