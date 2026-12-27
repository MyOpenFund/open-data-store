# Changelog

## 0.6.0 (2026-12-27)

Upgrading, from 0.5.0 or straight from 0.4.x: `docs/MIGRATION.md`, "0.6.0".

- A batch refused with `conflicting_republish` now shows its rows: `conflicts.json`, beside
  `reason.json` in `landing/_quarantine/<table>/<batch>/`, gives for the first conflicting rows the
  key, `known_at`, the published row's batch and the stored and sent value of each column in
  conflict. `OPEN_DATA_STORE_QUARANTINE_SAMPLE_ROWS` (`StoreConfig.quarantine_sample_rows`) sets how
  many, default 20, `0` for none. The file is as private as the batch: the run report, the command's
  output are unchanged, and `reason.json` only gains `conflicts_error` (an error type) when the file
  could not be made. What is refused, and why, is unchanged.

- `prices` 1.2.0 (MINOR): a nullable `volume_exact` (float64) appended, the volume as the source
  sent it, fractional shares kept; `volume` stays the integer the producer rounded (Marc,
  2026-12-02: not a decimal `volume`, which would be a MAJOR). New row check `volume_exact_range`:
  a stated value is finite and not negative (added now, the only release where it can come as a
  MINOR). `load_market_inputs` reads 1.1.0 tables with `volume_exact` null; the published table
  gains the column with the first new row a 1.2.0 batch writes. A publisher on 1.2.0 quarantines
  `prices` batches written under 1.1.0, and the reverse: producer pin and store move together.
  Dict rows through `from_pylist` get NULL; `pa.table(mapping, schema=PRICES.schema)` without the
  column fails. Migration: `docs/MIGRATION.md`.
- `entity_observations` 1.1.0 (MINOR): a nullable `sic` appended, the SEC SIC code as of
  `valid_date`. A stated code is four ASCII digits, never `0000`; NULL = not stated (before the
  producer's first fetch day, no code, or malformed at the source). The new row check `sic_code`
  refuses an empty or malformed value. The MINOR rule now admits row checks appended in a MINOR
  when they read only columns that this MINOR appends and accept NULL there. Migration:
  `docs/MIGRATION.md` (move producer pin and store together; fill the codes with a fresh
  submissions fetch).

- A per-batch error that is not a database error (an `OverflowError` on a bad value, say) no longer
  makes the whole run fatal: the batch's transaction is rolled back, the error is listed under
  `errors` with its batch id, the batch stays in `landing/`, and the other batches publish (exit 1).
  An identity or sources batch that fails this way defers its dependents, as for a database error.
  Only a failed ROLLBACK still stops the run. An error that recurs on every run (a bad value)
  needs the batch removed by hand.
- A re-emitted row that fills a MINOR-added column over a published NULL at the same `known_at` is
  still not written, but is no longer silent: the run report lists it under `dropped_enrichments`
  (`batch_id`, `contract`, `rows`, `columns`). `OPEN_DATA_STORE_DROPPED_ENRICHMENTS_DEGRADE=1`
  (`StoreConfig.dropped_enrichments_degrade`) makes such a run exit 3; the default (`0`) keeps the
  exit code, because a nightly full-history re-emission meets it on every run after the MINOR.
- NAS compose: the publisher passes the catalogue password as `PGPASSWORD`, no longer inside
  `OPEN_DATA_STORE_CATALOG` (where DuckDB lists it in `duckdb_databases()`). Same `.env` keys; the
  next deploy picks it up. Readers should do the same. New optional `.env` key
  `OPEN_DATA_STORE_PYTHON_IMAGE` (default `python:3.12-slim`) for the install and publish image.
- A batch committed to the lake whose directory then fails to move to `_published/` is now listed
  as published, with its dropped enrichments, and under `errors` as
  `published; move to _published/ failed: ...` (it used to stop the run).
- `docs/PUBLIC_API.md` now lists the whole public surface: every name myopenfund-mcp, market-data,
  company-corpus and macro-data import (read from their `main` on 2026-12-23), the members of
  public classes they read (`Contract.table_name`, `StoreConfig.from_env`, `BatchRef.batch_id`,
  `PublishReport.exit_code`...), the entry-point groups and CLI commands, the 0.5.0 profile and
  catalogue names, and the `Store` methods. `tests/test_public_api.py` fails CI when a listed
  name or member is removed or renamed, a member changes kind, a callable's parameters change
  incompatibly (a new parameter must come last with a default), a constant changes type, or an
  environment name, entry-point group or CLI command changes. Five names are imported from
  private modules (`market._mapping`, `contracts.standard._common`) and `Store.con` exposes the
  raw connection: public as used for now, flagged.

- `publish --tables` no longer quarantines fact batches whose entities may be in an identity batch
  the run leaves out: with an identity table outside `--tables` still holding a batch, a fact
  batch with an unresolved entity stays in `landing/`, reported under `errors` as
  `deferred: an identity batch is pending outside --tables; unknown_entity:<n>`. Such a run now
  exits 1 (deferral) where it exited 3 (quarantine), and no batch has to be moved back by hand.
  The first run that includes the identity table publishes them, or quarantines the real orphans.
- An identity batch left in `landing/` as `unknown_contract` (a major no installed package
  declares) now defers the fact batches with an unresolved entity, like an identity batch that
  failed on infrastructure, instead of letting them be quarantined as `unknown_entity`. An
  obsolete one therefore defers real orphans on every run until it is moved out by hand.
- A plain dataset name (`fundamentals`) reads the highest **published** major. Approving the next
  major, which comes before its first publish, no longer makes plain-name reads fail; the first
  batch of that major still makes it the one a plain name reads.
- Database errors raised by the methods of `Store` after the attach (a catalogue connection that
  drops) no longer carry the catalogue password: same exception type, text redacted, or withheld
  when the password's end is uncertain, as for attach errors. Queries run directly on `Store.con`
  are not covered.

## 0.5.0 (2026-12-20)

- New standard contracts `instrument_profiles` (what an instrument is: type, legal form, asset
  class, exposure, issuer, index tracked, leverage, inception, status) and `catalog_members`
  (curated catalogues such as a benchmark ETF list), both v1, read latest by
  `load_market_inputs` (`MarketInputs.profiles`, `.catalog_members`).
- `instrument_identifiers` 1.1.0: identifier schemes `sec_series_id`, `sec_class_id`, `lei`
  appended (a MINOR the publisher auto-approves).
- `prices` 1.1.0: nullable `volume_basis` (`regular_session`, `extended_23h`) appended (a MINOR
  the publisher auto-approves); `VOLUME_BASES`. Producers that build `prices` rows from
  `PRICES.schema` must give `volume_basis` (null when unknown): see `docs/MIGRATION.md`.
- New recipe `market.catalog.catalog_intervals`: a catalogue's universe at a date, each member
  from its first priced session, ended only on evidence (`INTERVALS_SCHEMA`).
- `docs/PUBLIC_API.md` (partial: the names above and the store binding).

- **Producer-owned contracts on the store stack.** The NAS compose installs the optional
  `OPEN_DATA_STORE_EXTRA_PACKAGES` (pip requirements) next to open-data-store, so the stack's
  publisher discovers, approves and publishes contracts that producer packages declare through
  the `open_data_store.contracts` entry point (first user: macro-data).
- **A batch of an unknown contract is no longer quarantined.** The publisher leaves it in
  `landing/` with an error `unknown_contract:<name>_v<major> (...)` in the run report (exit 1, as
  an undeclared source), and a later run with the declaring package installed publishes it.
  Before, it was moved to `landing/_quarantine/` and had to be moved back by hand.

- `load_market_inputs` reads a store published under an earlier MINOR of a market contract:
  nullable columns the library's contract appended since are filled with nulls (they raised
  `KeyError`); a missing required column raises a `ValueError` naming the table and column.
- Catalogue password redaction. Errors from attaching the DuckLake catalogue (and the publisher's
  run report and CLI output) carry the catalogue string with its password replaced by `***`,
  including fragments libpq echoes. When the password's end in a key/value catalogue string is
  uncertain (an unquoted space or tab inside it, an SQL-doubled quote `''`, a following option
  that is not a libpq connection keyword, whitespace or control characters libpq does not split
  on such as NBSP, or anything else not followed by `keyword=value` options), the whole message
  is withheld instead.
- `repr(StoreConfig)` no longer shows `catalog`.
- `open-data-store contracts approve` reports a DuckDB error after the attach as a redacted
  `error: ...` line with exit code 1 instead of a traceback.

## 0.4.1 (2026-12-02)

- `publish_pending(..., tables=None)` and `open-data-store publish --tables NAME ...` publish only
  the named landing tables (contract table names with major, e.g. `prices_v1`); None keeps the
  behaviour of publishing everything. Batches of the other tables are not touched and are counted
  in the new `PublishReport.left_pending` (`{}` when `tables` is None; also in the JSON report).
  A name that matches no contract's landing name is fatal before the store is opened.

## 0.4.0

- New standard contracts `index_calendar` (index review and rebalance events) and `index_changes`
  (dated constituent adds and removes), both v1. `index_calendar` refuses a row whose
  `last_old_session` is not before its `valid_date` (row check `calendar_session_order`).
- `load_market_inputs` reads both latest, like the identifiers (`MarketInputs.calendar`,
  `MarketInputs.changes`).
- `membership_intervals` and `unresolved_members` take `calendar=None` and `changes=None`. The
  boundary of an entry or exit is, in order: a confirmed change, the latest active review in
  (P, D], then D. Exit at min(b, P + `staleness_days`); entry at b. A stale transition
  (D - P > `staleness_days`) shifts nothing: it is exactly the strict rule. Strict default
  without the tables. `unresolved_members` does not shift entrants
  (`first_seen` stays the snapshot date); its exits follow the exit rule, with the review or D as
  boundary.
- Fingerprints: the two new contracts add two new fingerprints (pinned in
  `tests/test_market_contracts.py`); the six existing ones are unchanged. No migration for
  existing callers.

## 0.3.0

User-declared sources; see `docs/MIGRATION.md`.
