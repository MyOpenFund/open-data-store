# open-data-store

Created and maintained by [Marc Jeulin](https://github.com/jeulinmarc), part of [MyOpenFund](https://github.com/MyOpenFund).

Bitemporal open-data store for MyOpenFund: dataset **contracts**, a light **writer** for producers,
a **publisher** (the only writer to the lake) and a **reader** for analyses, the MCP and strategies.
Facts are DuckLake tables (Parquet + a Postgres catalogue), read through DuckDB. Every fact carries
`valid_date` (what it is about) and `known_at` (when it became knowable): reads are look-ahead-free.

> This library is a tool. It manages nobody's money and gives no investment advice.

Renamed on 2026-11-22 (package, import, command and environment variables): see
[docs/MIGRATION.md](https://github.com/MyOpenFund/open-data-store/blob/main/docs/MIGRATION.md).

## Install

```
pip install "myopenfund-open-data-store[writer]"     # producers: pyarrow only
pip install "myopenfund-open-data-store[publisher]"  # store operator: DuckDB + DuckLake
pip install "myopenfund-open-data-store[reader]"     # analyses, MCP, strategies
pip install "myopenfund-open-data-store[recipes]"    # market-data recipes (exchange calendars)
```

If this environment installed the old distribution (`open-data-store`, from a git URL), run
`pip uninstall -y open-data-store` before installing `myopenfund-open-data-store`: both own the same import package.

To try the latest `main` before a release (dependencies still come from PyPI):

```
pip install "myopenfund-open-data-store[reader] @ git+https://github.com/MyOpenFund/open-data-store"
```

**Working across repos**

Clone the repos side by side and install this package editable over the PyPI version in the
consumer's environment: `pip install -e ../open-data-store`. A consumer change that needs an
unreleased version waits for this package's release before the consumer's PR merges.

**How to release**

Bump `__version__` in `src/open_data_store/__init__.py` in a PR (the version is read from there). Run `pip install -e .` again locally so the installed metadata follows. After the PR merges, go to Actions, then release, then Run workflow: pick the `main` branch and target `pypi`. Approve the `pypi` deployment. The workflow builds the package, checks it, publishes it, then creates the tag `v<version>` and the GitHub Release itself.
It fails before publishing if it is not run on the default branch, if that tag already exists, or if the repository secret `RELEASE_TOKEN` is missing or cannot read the repository. Target `testpypi` is a rehearsal: it publishes to TestPyPI and creates no tag and no release.
The tag push and the GitHub Release use `RELEASE_TOKEN`, a fine-grained personal access token with Contents and Workflows read/write on this repository: the workflow's own token may not create a tag once `main` changed a file under `.github/workflows/` (an automated GitHub Actions bump, for instance). There is no fallback to the workflow's token. A tag pushed with that token starts the workflow again; the release writes a mark in the tag annotation and that second run skips every job.
Pushing a tag `v<version>` by hand still works: the workflow checks that the tag equals the package version and is on the default branch, then publishes and attaches the files to the Release.
If PyPI got the package but the tag is missing, re-run the failed job from Actions, or run the workflow again: the PyPI upload skips files already there, so the run goes on to the tag and the Release. If the tag exists but the Release is missing, re-run only the failed `github-release` job (a new run stops at the existing tag).

## Configuration

| Variable | Meaning |
|---|---|
| `OPEN_DATA_STORE_DATA_ROOT` | Holds `landing/` (batches), `lake/` (Parquet), `reports/` |
| `OPEN_DATA_STORE_CATALOG` | DuckLake catalogue: `postgres:dbname=... host=... user=...`, or a file path (tests, single user). Keep the password out of it: set `PGPASSWORD` (or a pgpass file), which libpq reads; a password in the string is redacted from errors but stays readable through `duckdb_databases()` |
| `OPEN_DATA_STORE_DATA_INLINING_ROW_LIMIT` | Default `0`: every batch becomes a Parquet file |
| `OPEN_DATA_STORE_KNOWN_AT_FUTURE_TOLERANCE_S` | Clock-skew tolerance, default `300` |
| `OPEN_DATA_STORE_RESOLVING_SCHEMES` | Identifier schemes that may merge entities, default `cik,lei,isin,figi,cb_code,national_id` |
| `OPEN_DATA_STORE_SINGLE_VALUED_SCHEMES` | Schemes an entity holds one value of, default `cik,lei,cb_code` |
| `OPEN_DATA_STORE_DROPPED_ENRICHMENTS_DEGRADE` | `1` makes a publish run that drops a MINOR enrichment (see below) exit 3; default `0`: listed in the report only |
| `OPEN_DATA_STORE_QUARANTINE_SAMPLE_ROWS` | rows of a refused `conflicting_republish` batch written with their stored and sent values to `conflicts.json`, in its quarantine directory (default 20; `0`: no file) |

## Reader interface (stable for v0.x)

The full public surface, with the guard that keeps it, is [docs/PUBLIC_API.md](https://github.com/MyOpenFund/open-data-store/blob/main/docs/PUBLIC_API.md).

```python
from datetime import datetime, timezone
from open_data_store.reader import Recipe, Store, export

store = Store.open()                                   # config from env (or `with Store.open() as store:`)
store.datasets()                                       # name, major, version, kind, licence, table
t = store.read_asof("fundamentals", datetime(2025, 12, 1, tzinfo=timezone.utc),
                    where="original_tag = 'us-gaap:Revenues'")  # pyarrow.Table, latest known per key
t1 = store.read_asof("fundamentals", filters={"source_code": ["sec"]},
                     columns=["entity_id", "original_tag", "value"], limit=100)  # bound, safe for servers
store.read_asof("fundamentals", filters={"entity_value": ["0000320193"]}, vintages=True)  # every vintage
store.freshness()                                      # last published_at, batch count
store.describe("fundamentals")                         # columns, docs, natural key, licence
t0 = store.read_asof("fundamentals", snapshot=42)      # what the store held at DuckLake version 42
r = Recipe("debt_by_source", "1.0.0", {"f": "fundamentals"},
           "SELECT source_code, sum(value) AS debt FROM f GROUP BY 1")
out = store.assemble(r, as_of=datetime.now(timezone.utc))  # save=True arrives with metrics
# {"f": "fundamentals:vintages"} gives every row knowable at the date, not the latest per key
export(out, "debt.xlsx")                               # .csv | .xlsx | .parquet
```

**Time zone.** The reader's sessions are pinned to UTC: timestamps come back as UTC, and `where`
and recipe SQL evaluate in UTC whatever the process `TZ`. Under a non-UTC `TZ`, earlier versions
evaluated them in local time, so a naive literal (`known_at < '2025-07-31'`) or a date cast can
select other rows now; write explicit offsets (`TIMESTAMPTZ '2025-07-31 00:00:00+02'`).

**Performance.** Filters on natural-key columns (e.g. `entity_value`) are always pushed explicitly
before the as-of window, so DuckLake reads only the matching files: on a 20-issuer test store a
filter on `entity_value` read 1 fundamentals data file (5 kB) instead of 60 files (139 kB). DuckDB
already pushes a filter on the as-of window's partition key (the natural key) through the window by
itself (filtering `entity_value` outside the window also read 1 file / 5 kB); the explicit push in
`read_asof` guarantees that pruning whatever the optimizer version. Filters on other columns read
the whole table. Keep one batch per issuer, and do not merge data files
(`ducklake_merge_adjacent_files`) without measuring: merging issuers into one file defeats the
pruning.

## Market data

Six standard contracts (v1, all `fact`, partitioned by `source_code`): `prices` (raw OHLCV per
provider series and session), `corporate_actions` (splits, dividends, spin-offs, as filed),
`vendor_total_return` (a vendor's own total-return series: a control, and the documented fallback
where corporate actions are missing; never mixed into `prices`),
`index_snapshots` (index membership per snapshot date), `instrument_identifiers` (dated mappings
of provider symbols and FIGI/ISIN/CIK to an opaque `mof:` instrument id) and `fetch_log` (what was
fetched, with its status). Approve them, and the `sources` contract, on a store before producers
publish; on a store upgraded from 0.2.0, publish the declarations of the codes it already holds
before landing new market batches (`docs/MIGRATION.md`, 0.3.0).

Two more (v1, `fact`) date the membership boundaries: `index_calendar` (one row per index review
or rebalance event: `event_type` `review`/`rebalance`, `last_old_session`, `status`
`verified`/`rule`/`projected`, `is_active`) and `index_changes` (one row per constituent change:
`snapshot_source_code`, `source_symbol`, `change` `add`/`remove`, `evidence_source`, `is_active`).
In both, `valid_date` is the effective date, and `is_active = false` retires a moved, corrected or
cancelled row. Approve them with the others.

Two more (v1, `fact`, since 0.5.0) describe instruments and curated catalogues:
`instrument_profiles` (one row per instrument and validity: `instrument_type`, `legal_form`,
`asset_class`, `exposure_group`, `region`, issuer, `benchmark_name`, `leverage_factor`,
`futures_based`, `inception_date`, `status` `active`/`closed`/`merged`/`no_daily_source`,
`closed_date`, `evidence`) and `catalog_members` (one row per instrument of a catalogue such as a
benchmark ETF list: `catalog_code`, `valid_date` = date added, `valid_to` = date removed). Both are
read latest, like the identifier mappings. `instrument_identifiers` 1.1.0 adds the identifier
schemes `sec_series_id`, `sec_class_id` and `lei` (a MINOR the publisher approves by itself).

`prices` 1.1.0 appends a nullable `volume_basis` (`regular_session` or `extended_23h`; null when
unknown), also a MINOR the publisher approves by itself. Volumes of two bases do not compare:
Massive counts a 23-hour day from 2026-12-07, a regular-session history does not. A consumer lags
volume features at a basis change. `prices` 1.2.0 appends a nullable `volume_exact` (float64): the
volume as the source sent it, fractional shares kept, next to the integer `volume` the producer
rounded; null when the producer does not give it (finite, not negative). The price recipes do
not carry it. Prices keep `known_at` = the session close, so a close is
usable from the next session by default: an availability rule, not a shifted `known_at`.

**Sources: declared, never enforced.** One install has one owner, and everything in the owner's
base is readable by the owner: licences are the owner's responsibility, so the tools record them
and never enforce them. A declaration is stored in the `sources` dataset (contract `sources`, one
row per code and vintage) and arrives through the `open_data_store.sources` entry-point group
(adapters) or from a file (`sources_table`). The publisher does not publish market rows whose
`source_code` is not declared: the batch stays pending in `landing/` with an
`undeclared_source:[...]` error in the run report, and a later run publishes it once the code is
declared. Readers (`Store.read_asof`, `load_market_inputs`) filter nothing.
`published_sources(store, *, as_of=None)` reads the declarations (a stored row that is not a valid
declaration is skipped with a warning); `describe_sources(store=None, *, present=())` merges them
with installed adapters' and gives `None` for undeclared codes.

| Field | Type | Meaning |
|---|---|---|
| `code` | str, `[a-z][a-z0-9_]{0,62}` | Chosen by the declarer |
| `licence` | str, required | What the declarer says the terms are |
| `terms_url`, `attribution` | str, may be empty | |
| `redistribution` | bool or null | Allowed to share the data; null = not stated |
| `public_display` | bool or null | Allowed to show it publicly |
| `ml_training` | bool or null | Allowed to train models on it |
| `origin` | `adapter`, `file` or `operator` | Which door declared it |

**Recipes** are pure functions over Arrow tables (extra `pip install "myopenfund-open-data-store[recipes]"`).
Signatures, from the submodules `market.membership`, `market.returns`, `market.coverage`,
`market.catalog`, `market.asof` (`asof`, `latest`, `sessions`) and `market.store`:

```python
membership_intervals(snapshots, identifiers, *, index_code, as_of, staleness_days=45, precedence=(),
                     calendar=None, changes=None)
unresolved_members(snapshots, identifiers, *, index_code, as_of, staleness_days=45, precedence=(),
                   calendar=None, changes=None)
resolve_prices(prices, identifiers, *, as_of, precedence)
resolve_actions(actions, identifiers, *, as_of, precedence)
total_return(prices, actions, sessions, *, reinvest_at="ex_date_close")      # resolved inputs
coverage(intervals, prices_resolved, sessions, fetch_coverage=None, *, unresolved=None,
         max_missing_share=0.02, min_delisting_gap_sessions=5)               # -> CoverageResult
delisting_exits(intervals, prices_resolved, sessions, *, rule="last_close", fixed_return=None,
                post_prices=None, fetch_coverage=None, min_delisting_gap_sessions=5)
catalog_intervals(catalog_members, profiles, prices_resolved, *, catalog_code, as_of,
                  exits=None, profile_precedence=())                       # INTERVALS_SCHEMA
load_market_inputs(store, *, as_of, identifiers_as_of=None)                 # -> MarketInputs
```

**Catalogues are an ex-post choice.** A curated catalogue (e.g. benchmark ETFs chosen today) is
read latest, and `catalog_intervals` starts each member at its first resolved session on or
before `as_of`, never at the date it was added. A backtest over a catalogue therefore carries a
selection bias: state it with the results. A member ends only on evidence (removal from the
catalogue, a `closed`/`merged` profile with `closed_date`, or the caller's `exits`); an end after
`as_of` is not known yet and the interval stays open. Stale prices never end a membership: pass
`fetch_coverage` to `coverage`, or do not read its `delisted` label as an exit for catalogue
rows. The intervals have the shape of `membership_intervals`', one row per member, so they
concatenate with index intervals.

`load_market_inputs` (`open_data_store.market.store`) reads each contract at its own major
(`prices_v1`, ...), prices, actions, snapshots and the fetch log as-of and the identifiers latest,
filters no row by source and drops `entity_id`/`batch_id`. `identifiers_as_of` (default now, UTC)
pins the identifier read to reproduce a load. A dataset approved but not published yet, or not
approved, gives an empty table with its contract schema. Only the latest vintage knowable at `as_of`
is kept per key: call the recipes with the same `as_of` as the load. The index calendar and the
index changes, the instrument profiles and the catalogue members are read latest like the
identifiers (`MarketInputs.calendar`, `.changes`, `.profiles`, `.catalog_members`), whatever
their `known_at`.

**Dated boundaries.** Pass `calendar=` and `changes=` to `membership_intervals` and
`unresolved_members` to move an entry or exit off the snapshot date. For consecutive snapshots
P < D, an instrument entering or leaving gets a boundary b, taken in this order: its confirmed
change (`add` for an entry, `remove` for an exit) effective in (P, D]; else the latest active
`review` of the calendar effective in (P, D]; else D. The exit is at min(b, P + `staleness_days`)
and the entry at b. A stale transition (D - P > `staleness_days`) shifts nothing: it is exactly
the strict rule (entry at D, exit at min(D, P + `staleness_days`)), so nothing is valid in the
hole. With neither table (the default `None`) the strict rule applies: every change happens at
the snapshot date D. `unresolved_members` does not shift entrants: `first_seen` stays the
snapshot date; only exits follow the exit rule, and since an unresolved symbol has no change
row, its boundary is the review, or else D. The full rules are in the docstring of
`market.membership`.

Recipe outputs name instruments by `instrument_id` only: `resolve_prices` and `resolve_actions`
keep `source_code` (provenance) but no provider symbol (`source_symbol`, `spinoff_symbol`).

Coverage reasons: `ok`, `price_invalid`, `not_fetched`, `unmapped`, `source_has_no_data`,
`recycled_at_source`, `delisted`, `session_not_published`. Total-return flags: `currency_mismatch`,
`currency_change`, `spin_off_unvalued`, `rights_unvalued`, `action_invalid`, `gap`,
`price_invalid`.

Caller contracts:

- **Pass `unresolved=unresolved_members(...)` to `coverage`.** Without it, coverage ignores
  unmapped index members and can pass on a universe with holes. With it, each unresolved symbol
  counts as a missing member (`per_session.unmapped`) on every session of
  `[first_seen, valid_to)`.
- `fetch_coverage` callers must drop superseded `error`/`partial` fetch rows: a failed row vetoes
  a delisting whatever its order.
- A restated snapshot that omits a symbol leaves the old row visible: producers emit
  `is_member = false` on restatement.
- Adapters must fill the currency of every cash action, or the cash is dropped (flagged
  `currency_mismatch`).
- Two symbols of one source mapped to one instrument on one date (overlapping mapping windows,
  e.g. a venue change): `resolve_prices` / `resolve_actions` keep their rows once when every
  value is identical, and raise otherwise. Make each source's mapping windows disjoint.

## Producers

```python
from open_data_store.writer import write_batch
ref = write_batch(contract, table, landing_root=data_root / "landing",
                  run_id=run_id, producer="company-corpus", source_inputs=[...])
```

The writer validates the table against its contract and drops an atomic, idempotent batch in
`landing/`. It never touches Postgres. A producer declares its own contracts through the
`open_data_store.contracts` entry-point group; thirteen standard contracts ship with this library
(`fundamentals`, `entity_observations`, `filing_statements`, `filings`, `sources`, and the eight market
contracts of "Market data").

## Operator

```
open-data-store contracts list
open-data-store contracts approve fundamentals 3 --by <name>        # reviewed step; refuses conflicting definitions
open-data-store contracts approve filing_statements 1 --by <name>   # likewise, for a store that publishes it
open-data-store contracts approve filings 1 --by <name>             # likewise
open-data-store publish                                             # exit 0 ok · 1 fatal · 3 degraded
open-data-store publish --tables prices_v1 ...                      # only these landing tables
```

`publish` audits every landed batch again (file checksum, contract, recomputed batch id),
quarantines failures in `landing/_quarantine/` with a `reason.json`, publishes the rest atomically
(one DuckLake snapshot per batch, commit message = batch id) and writes a run report under
`reports/publisher/`. A batch that hits an infrastructure error, or any other error while it is
audited or published before its COMMIT (its transaction is rolled back; listed under `errors`,
exit 1; an error that recurs on every run, such as a bad value, needs the batch removed by hand),
stays in `landing/` for the next run, and so do the fact batches behind a failed identity batch
(or one left in `landing/` as `unknown_contract`, or one in a table `--tables` leaves out),
instead of being quarantined as `unknown_entity`. Those deferrals are `errors` entries too (no
separate field): their `error` text starts with `deferred:`. A batch of an undeclared source
(`undeclared_source:`) or of a contract no installed package declares (`unknown_contract:`, e.g. a
producer package missing where the publisher runs) also stays in `landing/` with an `errors` entry
(exit 1) until a later run can publish it; an obsolete one is moved out by hand.
`--tables NAME ...` (`publish_pending(cfg, tables=[...])`) publishes only the named landing tables, by
contract table name with major (`prices_v1`); an unknown name is fatal. Batches of the other tables
stay in `landing/` and are counted per table in `left_pending` of the report (`{}` without
`--tables`). Design, security model and gotchas: [docs/ARCHITECTURE.md](https://github.com/MyOpenFund/open-data-store/blob/main/docs/ARCHITECTURE.md).

Producers may re-emit full history: rows already published with the same values (compared
exactly, so re-emit bit-identical floats) are skipped and counted (`skipped_rows` in the report,
`rows_skipped` in `ref.batches`, where `rows` counts only the inserted rows); the same key and
`known_at` with another value quarantines the batch (`conflicting_republish`; `conflicts.json` in its
quarantine directory shows the first rows, stored value against sent value). Columns of the
major's first approved definition are compared strictly; columns added by a later minor are compared
only where the published row holds a value (changing it is a conflict), and filling a NULL in one
needs a later `known_at` to be recorded. Such a fill at the same `known_at` is not written: the report
lists it under `dropped_enrichments` (`batch_id`, `contract`, `rows`, `columns`); the run exits 3 for
it only with `OPEN_DATA_STORE_DROPPED_ENRICHMENTS_DEGRADE=1`, because a nightly full-history
re-emission meets it on every run after the MINOR (the same rows are listed again each night). A
batch committed to the lake whose directory then fails to move to `_published/` is listed both as
published and under `errors` (`published; move to _published/ failed: ...`); the next run files it
under `_duplicates/`.

## Licence

MIT (code). Each dataset carries its own data licence in its contract.
