# Public API

The names below are the public surface of open-data-store: what other code may import or call. The
list is what the MyOpenFund consumers use today, read from their `main` branches on 2026-12-23
(`myopenfund-mcp` `d38ff3f`, `market-data` `93bbbc9`, `company-corpus` `b55c73a`, `macro-data`
`ba863c0`). That covers every `import` / `from open_data_store... import` in `src/` and `tests/`,
the members of public classes they read, the entry-point groups and the CLI. It also includes the
names added in 0.5.0 for instrument profiles and catalogues, and the `Store` methods the README's
"Reader interface" shows. Three consumers pin `<0.5` today; the promise below is what lets them
move to the next minor. The "used by" of a `Store` method, a class member or the CLI
comes from a text search for its use, so it may be wider than the real use.

**Promise.** Each name stays importable at the path below within 0.x, and each callable keeps
accepting the parameters it accepts today (names, order, kinds). A name is deprecated in one
release before it is removed or its call changes; new optional keyword parameters may be added.
Contracts change only through their own versioning (MINOR adds, a new major breaks). Everything
else is internal: a name without a leading underscore, or one a module re-exports, is not public
unless it is in this table.

**Guard.** `tests/test_public_api.py` checks that:
- every row of the tables resolves (a member by its kind: property, method, classmethod,
  dataclass field, instance attribute);
- the rows equal the list pinned in the test;
- each callable's parameters start with the pinned snapshot (same names, order, kinds and
  defaults). A new parameter passes only if it comes last with a default, or is `*args` /
  `**kwargs`;
- each constant keeps its type, and the `ENV_*` names, the entry-point groups and the CLI commands
  keep their values.

A rename, a removed name or member, or an incompatible signature fails CI. A compatible change
that the prefix rule cannot see (a new optional positional parameter before `*`) also fails it:
re-pin on purpose. Adding a name to the surface means adding it to the table and to the pinned
lists. Contract definitions are guarded separately, by the fingerprints in
`tests/test_contracts.py` and `tests/test_market_contracts.py`.

**Used by.** `mcp` myopenfund-mcp, `md` market-data, `cc` company-corpus, `macro` macro-data. A
`(tests)` mark means only that repo's tests import it.

**Flag `private path`.** A consumer imports these from a private module (leading underscore). They
are public at that path for 0.x, as used, until Marc decides whether to re-export them at a public
path and deprecate the private one.

**Flag `raw connection`.** `Store.con` gives SQL access below the reader's API: the attribute stays,
but what the catalogue tables hold is not part of the promise. Whether to replace that use with a
reader method is Marc's call.

## Packages and modules imported whole (tests only)

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store` | `publisher` | module | md (tests) | `publisher.publish` monkeypatched in a test | |
| `open_data_store` | `sources` | module | mcp (tests) | the sources module | |
| `open_data_store.contracts` | `standard` | module | cc (tests) | `standard.FUNDAMENTALS` monkeypatched in a test | |

## Configuration

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store.config` | `StoreConfig` | class | mcp, md, cc (tests), macro | where the store lives (`data_root`, `catalog`, publisher policy); `StoreConfig.from_env()` | |
| `open_data_store.config` | `ENV_DATA_ROOT` | constant | md, macro | name of the data-root environment variable | |
| `open_data_store.config` | `ENV_CATALOG` | constant | md, macro | name of the catalogue environment variable | |
| `open_data_store.config` | `StoreConfig.from_env` | classmethod | mcp, md, macro | the configuration from the environment | |
| `open_data_store.config` | `StoreConfig.landing` | property | mcp (tests), md, cc (tests), macro | `data_root / "landing"` | |
| `open_data_store.config` | `StoreConfig.lake_data` | property | macro | `data_root / "lake"` | |

## Reader

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store.reader` | `Store` | class | mcp, md, cc (tests), macro | read-only access to the published datasets | |
| `open_data_store.reader` | `Store.open` | classmethod | mcp, md, cc (tests), macro | open the store (`Store.open()`, `Store.open(cfg)`) | |
| `open_data_store.reader` | `Store.__enter__` | method | mcp, md, cc (tests), macro | `with Store.open() as store:` | |
| `open_data_store.reader` | `Store.__exit__` | method | mcp, md, cc (tests), macro | closes the store at the end of the `with` block | |
| `open_data_store.reader` | `Store.con` | attribute | md | the read-only DuckDB connection (market-data reads `lake.ref.contracts` through it) | raw connection |
| `open_data_store.reader` | `Store.close` | method | mcp, md, cc (tests), macro | close the connection | |
| `open_data_store.reader` | `Store.datasets` | method | mcp | published datasets: name, major, version, kind, licence, table | |
| `open_data_store.reader` | `Store.is_published` | method | md, macro | whether a dataset has a published table | |
| `open_data_store.reader` | `Store.describe` | method | mcp, md | columns, docs, natural key, licence of a dataset | |
| `open_data_store.reader` | `Store.read_asof` | method | mcp, md, cc (tests), macro | latest known row per key as of a date, or every vintage; filters, columns, limit, snapshot | |
| `open_data_store.reader` | `Store.freshness` | method | mcp | last published_at and batch count | |
| `open_data_store.reader` | `Store.assemble` | method | cc (tests) | run a `Recipe` over inputs read as of one date | |
| `open_data_store.reader` | `Recipe` | class | cc | a derived dataset: named inputs read as of one date, then one SQL statement | |
| `open_data_store.reader` | `export` | function | — | write a table to `.csv`, `.xlsx` or `.parquet` (README "Reader interface") | |
| `open_data_store.reader.api` | `UnknownDataset` | exception | mcp, md | raised for a dataset name the store does not know | |

## Writing and publishing

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store.writer` | `write_batch` | function | cc, mcp (tests) | validate one batch against its contract and write it to `landing/` | |
| `open_data_store.writer.batch` | `write_batch` | function | md, macro | the same function, at its defining module | |
| `open_data_store.writer.batch` | `batch_id_for` | function | cc | the batch id of a contract version and a rows hash | |
| `open_data_store.writer.batch` | `content_hash` | function | cc, md (tests), macro (tests) | order-independent hash of a batch's rows | |
| `open_data_store.publisher` | `publish_pending` | function | mcp (tests), md, cc (tests), macro | publish the batches pending under `landing/`; returns a `PublishReport` | |
| `open_data_store.publisher` | `approve_contract` | function | mcp (tests), md (tests), cc (tests), macro | register a contract version as publishable | |
| `open_data_store.publisher` | `PublishReport` | class | md, macro (tests) | the run report: published, quarantined, errors, exit code | |
| `open_data_store.publisher` | `PublishReport.exit_code` | property | mcp (tests), md, cc (tests), macro | 0 ok, 1 fatal or errors, 3 degraded | |
| `open_data_store.publisher` | `PublishReport.to_json` | method | mcp (tests), cc (tests), macro (tests) | the report as JSON | |
| `open_data_store.writer.batch` | `BatchRef` | class | md, macro | what `write_batch` returns | |
| `open_data_store.writer.batch` | `BatchRef.batch_id` | field | md, macro | the id of the written batch | |
| `open_data_store.writer.batch` | `BatchRef.rows` | field | md, macro | its row count | |
| `open_data_store.writer.batch` | `BatchRef.path` | field | — | its directory under `landing/` | |
| `open_data_store.writer.batch` | `BatchRef.created` | field | — | False when an identical batch was already waiting | |
| `open_data_store.lake` | `connect` | function | md (tests), macro | a DuckDB connection with the lake attached (read-only or the publisher's) | |

## Contracts

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store.contracts.base` | `Contract` | class | md, macro | a versioned dataset definition (producer-owned contracts build one) | |
| `open_data_store.contracts.base` | `Contract.table_name` | property | mcp, md, cc, macro | the table and landing-directory name (`prices_v1`) | |
| `open_data_store.contracts.base` | `Contract.major` | property | md, cc | the major version | |
| `open_data_store.contracts.base` | `Contract.schema` | property | mcp (tests), md, macro | the Arrow schema | |
| `open_data_store.contracts.base` | `Contract.column` | method | cc, macro | one column by name | |
| `open_data_store.contracts.base` | `Contract.fingerprint` | method | md, macro (tests) | the definition's fingerprint | |
| `open_data_store.contracts.base` | `Column` | class | macro | one column of a contract | |
| `open_data_store.contracts.standard._common` | `BITEMPORAL_COLUMNS` | constant | macro | the `valid_date`, `known_at`, `known_at_kind`, `source_code`, `source_doc_id` columns every fact contract ends with | private path |
| `open_data_store.contracts.rules` | `conform` | function | cc, md, macro | cast a table to a contract and run every row check | |
| `open_data_store.contracts.rules` | `BatchInvalid` | exception | cc, macro | a batch breaks its contract | |
| `open_data_store.contracts.rules` | `BatchInvalid.reasons` | attribute | cc, macro | the list of short machine-readable reasons | |
| `open_data_store.contracts.rules` | `validate_contract` | function | macro (tests) | check a contract against the common rules | |
| `open_data_store.contracts.registry` | `discover_contracts` | function | macro (tests) | every installed contract by (name, major) | |
| `open_data_store.contracts.standard` | `ENTITY_OBSERVATIONS` | contract | cc, mcp (tests) | issuer identity observations | |
| `open_data_store.contracts.standard` | `FUNDAMENTALS` | contract | cc, mcp | reported financial facts | |
| `open_data_store.contracts.standard` | `FILINGS` | contract | cc, mcp | one row per filing | |
| `open_data_store.contracts.standard` | `FILING_STATEMENTS` | contract | cc, mcp | statement positions of a filing | |
| `open_data_store.contracts.standard.sources` | `SOURCES` | contract | mcp (tests), md, macro | source declarations (licence, terms, flags) | |
| `open_data_store.contracts.standard.market` | `PRICES` | contract | mcp (tests), md | daily prices per provider series | |
| `open_data_store.contracts.standard.market` | `CORPORATE_ACTIONS` | contract | mcp (tests), md | splits, dividends and other actions | |
| `open_data_store.contracts.standard.market` | `VENDOR_TOTAL_RETURN` | contract | md | a vendor's own total-return series | |
| `open_data_store.contracts.standard.market` | `INDEX_SNAPSHOTS` | contract | md | dated index member lists | |
| `open_data_store.contracts.standard.market` | `INDEX_CHANGES` | contract | md | announced index additions and removals | |
| `open_data_store.contracts.standard.market` | `INDEX_CALENDAR` | contract | md | index review and rebalance dates | |
| `open_data_store.contracts.standard.market` | `INSTRUMENT_IDENTIFIERS` | contract | mcp, md | identifiers of an instrument over time | |
| `open_data_store.contracts.standard.market` | `FETCH_LOG` | contract | md | what each fetch returned, per series and session | |
| `open_data_store.contracts.standard.market` | `INSTRUMENT_PROFILES` | contract | md | type, legal form, asset class, exposure, issuer, inception, status per instrument and validity | |
| `open_data_store.contracts.standard.market` | `CATALOG_MEMBERS` | contract | md | instruments of a curated catalogue, with the dates added and removed | |
| `open_data_store.contracts.standard.market` | `MARKET_CONTRACTS` | constant | mcp (tests), md | every market contract | |
| `open_data_store.contracts.standard.market` | `ACTION_TYPES` | constant | md | values of `corporate_actions.action_type` | |
| `open_data_store.contracts.standard.market` | `PER_SHARE_BASES` | constant | md | values of the per-share basis of an action amount | |
| `open_data_store.contracts.standard.market` | `VOLUME_BASES` | constant | md | values of `prices.volume_basis` (`prices` 1.1.0) | |
| `open_data_store.contracts.standard.market` | `FETCH_STATUSES` | constant | md | values of `fetch_log.status` | |
| `open_data_store.contracts.standard.market` | `LINK_REASONS` | constant | md | why two instrument ids are linked | |
| `open_data_store.contracts.standard.market` | `MARKET_ID_SCHEMES` | constant | — | identifier schemes of `instrument_identifiers` (gained `sec_series_id`, `sec_class_id`, `lei` in 1.1.0) | |
| `open_data_store.contracts.standard.market` | `INSTRUMENT_TYPES` | constant | — | values of `instrument_profiles.instrument_type` | |
| `open_data_store.contracts.standard.market` | `LEGAL_FORMS` | constant | md | values of `instrument_profiles.legal_form` | |
| `open_data_store.contracts.standard.market` | `ASSET_CLASSES` | constant | md | values of `instrument_profiles.asset_class` | |
| `open_data_store.contracts.standard.market` | `PROFILE_STATUSES` | constant | — | values of `instrument_profiles.status` | |
| `open_data_store.contracts.standard.market` | `INCEPTION_BASES` | constant | — | how an inception date was established | |

## Sources

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store.sources` | `SourceInfo` | class | mcp (tests), md, macro | one source declaration | |
| `open_data_store.sources` | `discover_sources` | function | md | the declarations of every installed source | |
| `open_data_store.sources` | `sources_table` | function | mcp (tests), md, macro | declarations as a `sources` batch | |
| `open_data_store.sources` | `published_sources` | function | md, macro | the declarations stored in the `sources` dataset, as of a date | |
| `open_data_store.sources` | `describe_sources` | function | mcp, md | installed declarations overridden by the stored ones | |
| `open_data_store.sources` | `infos_from_table` | function | md | declarations from `sources` rows, latest per code | |
| `open_data_store.sources` | `parse_flag` | function | md | read a nullable licence flag (bool or text) | |
| `open_data_store.sources` | `SOURCE_CODE_PATTERN` | constant | md | the allowed form of a `source_code` | |
| `open_data_store.sources` | `ContractError` | exception | md | a declaration or contract breaks the common rules | |

## Market recipes

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store.market.store` | `load_market_inputs` | function | md | read the market inputs of a store as of a date | |
| `open_data_store.market.store` | `MarketInputs` | class | md (tests) | the tables `load_market_inputs` returns (prices, actions, snapshots, identifiers, fetch log, profiles, catalogue members) | |
| `open_data_store.market.asof` | `latest` | function | md | the latest known row per natural key | |
| `open_data_store.market.asof` | `asof` | function | md (tests) | the rows visible at a date | |
| `open_data_store.market.asof` | `sessions` | function | md | trading sessions of an exchange, with the close in UTC | |
| `open_data_store.market.returns` | `resolve_prices` | function | md | one price row per instrument and session, as of a date | |
| `open_data_store.market.returns` | `resolve_actions` | function | md | corporate actions per instrument and ex-date, as of a date | |
| `open_data_store.market.returns` | `total_return` | function | md | forward-cumulated total-return index | |
| `open_data_store.market.returns` | `RESOLVED_PRICES_SCHEMA` | constant | md (tests) | schema `resolve_prices` returns | |
| `open_data_store.market.returns` | `RESOLVED_ACTIONS_SCHEMA` | constant | md (tests) | schema `resolve_actions` returns | |
| `open_data_store.market.membership` | `membership_intervals` | function | md | index membership intervals as known at a date | |
| `open_data_store.market.membership` | `unresolved_members` | function | md | snapshot members whose symbol maps to no instrument | |
| `open_data_store.market.membership` | `DEFAULT_STALENESS_DAYS` | constant | md | default age after which a snapshot no longer extends an interval | |
| `open_data_store.market.catalog` | `catalog_intervals` | function | md | membership intervals of a curated catalogue | |
| `open_data_store.market.membership` | `INTERVALS_SCHEMA` | constant | — | schema `membership_intervals` and `catalog_intervals` return | |
| `open_data_store.market.coverage` | `coverage` | function | md | reason per expected (member, session) cell and missing share per session | |
| `open_data_store.market.coverage` | `delisting_exits` | function | md (tests) | one flagged exit per instrument with a `delisted` cell | |
| `open_data_store.market.coverage` | `CoverageResult` | class | md | `per_member`, `per_session`, `passed` | |
| `open_data_store.market.coverage` | `COVERAGE_PER_MEMBER_SCHEMA` | constant | md | schema of `CoverageResult.per_member` | |
| `open_data_store.market.coverage` | `COVERAGE_PER_SESSION_SCHEMA` | constant | md | schema of `CoverageResult.per_session` | |
| `open_data_store.market.coverage` | `FETCH_COVERAGE_SCHEMA` | constant | md | schema of the optional fetch-coverage input | |
| `open_data_store.market.coverage` | `DEFAULT_MAX_MISSING_SHARE` | constant | md | default missing share per session that still passes | |
| `open_data_store.market.coverage` | `DEFAULT_MIN_DELISTING_GAP_SESSIONS` | constant | md | default gap before a missing member counts as delisted | |
| `open_data_store.market.coverage` | `FAILED_FETCH_STATUSES` | constant | md | fetch statuses counted as a failed fetch | |
| `open_data_store.market.coverage` | `NO_DATA_STATUSES` | constant | md | fetch statuses counted as "no data" | |
| `open_data_store.market._mapping` | `symbol_mappings` | function | md | provider symbol → instrument intervals, read latest | private path |
| `open_data_store.market._mapping` | `resolve` | function | md | the instrument a symbol maps to on a date | private path |
| `open_data_store.market._mapping` | `symbol_token` | function | md | the `id_value` of a provider series (`<source_code>:<source_symbol>`) | private path |
| `open_data_store.market._mapping` | `MAX_LISTED` | constant | md | how many ambiguous candidates an error lists | private path |

## Entry points and CLI

| module | name | kind | used by | what for | flag |
|---|---|---|---|---|---|
| `open_data_store.contracts.registry` | `GROUP` | constant | md, macro | `"open_data_store.contracts"`: the entry-point group a producer package declares its contracts in | |
| `open_data_store.sources` | `GROUP` | constant | md, macro | `"open_data_store.sources"`: the entry-point group of source declarations | |
| `open_data_store.cli` | `main` | function | md (tests), macro (tests) | the `open-data-store` command: `contracts list`, `contracts approve`, `publish [--tables ...]` | |

## `catalog_intervals` call

```python
catalog_intervals(catalog_members, profiles, prices_resolved, *, catalog_code, as_of,
                  exits=None, profile_precedence=())
```

Returns `INTERVALS_SCHEMA` rows: the universe of a catalogue at a date.
