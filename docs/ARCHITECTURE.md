# Architecture

## Flow

```
producer ──writer──▶ landing/<table>/<batch_id>/{data.parquet, batch.json}
                         │
                         ▼  open-data-store publish   (the only writer to the lake; one run at a time)
             audit ─▶ landing/_quarantine/  (reason.json)    replays ─▶ landing/_duplicates/
               │
               ▼  one DuckLake transaction per batch, then the batch moves to landing/_published/
   lake.facts.<name>_v<major>   lake.ref.{contracts, batches, entity_identifiers, entity_attributes}
               │                commit message = "publish <table> <batch_id>"
               ▼
         reader (read-only, sandboxed): read_asof · assemble · export
```

* **Producers** use `open_data_store.writer` (pyarrow only). They never touch Postgres. A batch
  directory appears atomically (written under `.tmp-*`, fsynced, renamed); this needs the landing
  zone on one local or NFS filesystem.
* **The publisher** re-reads every batch and trusts nothing in its manifest: it checks the file
  checksum, re-validates the rows against the approved contract, recomputes the batch id and the
  row hash, then publishes. Failures are quarantined with a `reason.json` and never stop the other
  batches. Existing directories are never overwritten. A file lock (`landing/.publisher.lock`)
  refuses a second concurrent publisher. A batch of a contract no installed package declares
  (producer-owned contracts are discovered from installed packages) is not quarantined either: it
  stays in place with an `unknown_contract:` error until the package is installed. A batch that hit an infrastructure error (or any other per-batch error before its
  COMMIT: its transaction is rolled back, and only a failed ROLLBACK stops the run) stays in place
  and is retried by the next run. Once an identity batch has hit one, a fact batch with an
  unresolved entity is not quarantined (`unknown_entity`) for the rest of the run: it may need
  the entities of the failed batch, so it also stays in place, reported under `errors` as
  `deferred: an identity batch failed in this run`, and the next run retries it. This
  over-defers on purpose: a fact batch whose issuer nobody declared is deferred too, and while
  an identity batch keeps failing, such genuine orphans stay under `errors` on every run and are
  never quarantined; the first run without an identity failure quarantines them. The same holds
  when the entities are unknown for another reason outside the batch: an identity batch left in
  place as `unknown_contract` (a major no installed package declares) defers like a failed one
  (an obsolete one defers genuine orphans on every run until it is moved out by hand), and
  under `--tables` an identity table left out (any major) that still holds a batch defers the fact
  batches with an unresolved entity (`deferred: an identity batch is pending outside --tables;
  unknown_entity:<n>`); fact batches whose entities are all known publish. While such an identity
  batch stays pending, genuine orphans stay under `errors` on every `--tables` run; the first run
  that includes the identity table quarantines them. A failed
  COMMIT (a commit conflict with another writer) already ends the transaction, so the ROLLBACK
  that follows has nothing to undo and the batch is a per-batch error like any other. If the
  ROLLBACK of a failed batch fails for any other reason, the transaction may still be open: the
  run stops there as fatal; that batch and those not yet audited stay in place for the next run.
* **Row-level idempotence (fact contracts).** Producers may re-emit their whole history on every
  run. A replayed batch (same `batch_id`) is skipped through the `ref.batches` ledger. A new batch
  is anti-joined on `(natural_key, known_at)` against the published table, scoped to the batch's
  values of the key columns among the entity column pair and the partition columns (never on the
  resolved `entity_id`): identical rows are skipped and counted (`rows_skipped`), new rows are
  published, and a row with the same key and `known_at` but another value quarantines the batch
  (`conflicting_republish:<n>`).
  * Such a batch gets a `conflicts.json` beside its `reason.json`: for the first rows
    (`OPEN_DATA_STORE_QUARANTINE_SAMPLE_ROWS`, default 20) the key, the `known_at`, the published
    row's batch, and each column that makes the conflict with its stored and sent value, as text. It
    stays in the quarantine directory, as private as the batch: the run report, the command's
    output and `reason.json` never hold a key or a value. When the file cannot be made, the batch is
    refused all the same and `reason.json` says so under `conflicts_error` (an error type).
  * Values are compared exactly (null-safe): a producer must re-emit bit-identical values,
    floats included; a recomputed float that differs in its last bit is a conflict.
  * Columns of the major's *first approved definition* (lowest approved version in
    `ref.contracts`) are compared strictly. Columns added by a later MINOR are compared only where
    the published row holds a value: old rows holding NULL in them are still skipped, but changing
    a published value is a conflict. Enriching a NULL in a minor-added column at the same
    `known_at` is skipped and the new value is NOT written; it needs a later `known_at` (a
    restatement) to be recorded. If the first definition is unreadable, the current contract's
    columns are used.
  * `ref.batches.rows` is the number of rows the batch inserted; the batch's total is
    `rows + rows_skipped`. Every audited batch gets its `ref.batches` row, even when it adds no
    row (`rows = 0`): the ledger is the trail of what each producer run submitted and changed.
    Such a batch writes no data file.
* **Recovering a quarantined batch:** fix the cause (approve the contract, fix the producer and
  land a new batch, or for an identity conflict correct the source data), then either land a new
  batch or move the directory back from `_quarantine/<table>/` to `landing/<table>/` and delete
  its `reason.json` (the publisher removes a `conflicts.json` of an earlier refusal itself). The publisher audits it again from scratch.
* A writer killed mid-write leaves a `landing/<table>/.tmp-*` directory; the publisher ignores
  these, and they can be deleted when no writer is running.
* **The reader** attaches the lake read-only, pins every session (each query's cursor too) to UTC,
  so `known_at` and other TIMESTAMPTZ values come back as `timestamp[us, tz=UTC]` whatever the
  process `TZ`, forbids file access outside the lake, attaching databases and changing settings,
  and accepts only single-statement filters and recipes. Filters and recipe SQL are still trusted
  caller code: a server exposing the reader to untrusted input must pass structured filters.
* **Caller SQL runs in UTC.** `where` and recipe SQL evaluate in the UTC session, whatever the
  process time zone. Until the pin reached every cursor they evaluated in the process time
  zone, so under a non-UTC `TZ` a naive timestamp literal or a date cast can now
  select other rows. Measured under `TZ=Europe/Paris` with `known_at` 2025-07-30 20:00 and 23:00
  UTC: `where="known_at < '2025-07-31'"` returned 1 row before and 2 now;
  `CAST(known_at AS DATE) = DATE '2025-07-31'` returned 1 before and 0 now. Write explicit
  offsets (`known_at < TIMESTAMPTZ '2025-07-31 00:00:00+02'`): they mean the same instant under
  any time zone.

## Two clocks

`valid_date` / `known_at` are the business truth: `read_asof(t)` returns, per natural key, the
latest row with `known_at <= t`. The same key cannot hold two values at one `known_at`: the
publisher quarantines such a batch (`conflicting_republish`), so a correction always carries a
later `known_at`. (The reader still orders ties by publication time, for rows published before
this rule.) DuckLake snapshots are the audit trail: `read_asof(..., snapshot=n)` shows what the store held at version `n`. Every
result carries `open_data_store.as_of` (and snapshot / recipe) in its schema metadata.

A recipe input named `name:vintages` (or `name_vN:vintages`) gets every row knowable at the date
instead of the latest per key, for a recipe that compares a value with the one it replaced
(restatements).

## Contracts

* Common rules (in `contracts/rules.py`): bitemporal columns, provenance (`source_code`,
  `source_doc_id`), natural key containing `valid_date` and `source_code` and never `known_at`,
  mandatory licence and owner, identifier schemes, reserved columns `entity_id` / `batch_id`.
* Standard contracts ship with the library, thirteen in all (`fundamentals`, `entity_observations`,
  `filing_statements`, `filings`, `sources`, and the eight market contracts `prices`, `corporate_actions`,
  `vendor_total_return`, `index_snapshots`, `instrument_identifiers`, `fetch_log`, `index_calendar`,
  `index_changes`); producers declare
  their own through the `open_data_store.contracts` entry-point group (the spec's working name was
  `myopenfund.datasets`).
* `fundamentals` (3 is the major, 3.1.0 the current version) keeps facts as filed, keyed by tag:
  the natural key uses `original_tag` (`ns:Tag`, required), and `filing_ref` (nullable) carries
  the filing's identifier. `frequency` is `quarterly`, `semiannual`, `annual` or `ytd9`
  (durations; `ytd9` = the ~9-month year-to-date, used to derive an unreported fourth quarter)
  or `instant` (balance-sheet values, `period_start` null); the row check `instant_period`
  enforces that pairing. The earlier majors were never published to production and no longer
  ship.
* `filing_statements` 1.0.0 records which tag a filing placed on which primary statement
  (`BS`, `IS`, `CF`), one row per tag per statement per filing, keyed by entity, `filing_ref`,
  `statement`, `tag`, `valid_date` and `source_code`; a tag of that filing absent here was filed in the notes
  only. `known_at` is the filing's own.
* `filings` 1.0.0 records what each filing is: one row per filing with its `form` as filed
  (`10-K`, `10-K/A`, `10-KT`…) and `report_date`, the period it reports on as the source states
  it; `valid_date` is the filing date. Keyed by entity, `filing_ref`, `valid_date` and
  `source_code`. Facts join it on the entity and `filing_ref` (fiscal year-ends, amendments);
  `filing_ref` alone would duplicate rows, as co-registrants share an accession. A filing
  re-listed under another filing date is a second row (the key includes `valid_date`) and readers
  see both; another `form` or `report_date` for the same key and `known_at` quarantines the batch
  (`conflicting_republish`).
* A contract version is publishable once approved (`open-data-store contracts approve NAME MAJOR`).
  A strictly additive MINOR (new nullable columns appended and/or new values appended after the
  existing ones of a column's non-empty vocabulary, everything else equal, higher version) is
  auto-approved; a vocabulary cannot be created, narrowed, renamed or reordered in a MINOR. A
  MINOR may also append row checks that read only the columns it appends and accept NULL there
  (checked on an all-NULL row: old rows and producers unaware of the column hold NULL, so nothing
  published is judged again); a check on an existing column, a check declaring no column, or a
  removed or reordered check, is not a MINOR. Any
  other change within a major is refused (`contract_fingerprint_mismatch`).
  The fingerprint covers columns, types, nullability, vocabularies, natural key, checks,
  partitioning, licence and the identity flag. Documentation is stored with the first approval
  of a definition; a doc-only patch does not refresh it in v0.

## Entities (decisions D3, D4)

* Merges happen only on resolving schemes (`cik, lei, isin, figi, cb_code, national_id`,
  configurable). Tickers never merge entities and never key a link; they stay visible in
  `entity_observations`. A subject without a resolving identifier is quarantined.
* Resolution groups all identifiers of a batch first (union-find), so it does not depend on row
  order. It never merges automatically: a group touching two existing entities, or an entity that
  would hold two values of a single-valued scheme (`cik, lei, cb_code`, configurable), is an
  `entity_conflict`.
* `ref.entity_attributes` (name, country) is SCD2, rebuilt from every published observation of
  the touched entities, so a backfill lands in the right interval. It is **current knowledge**,
  not as-of: joining it in a historical read can show a name learnt later. For look-ahead-free
  identity, read `entity_observations` with `read_asof` (an as-of entity reader comes later).
* The policy is configuration: `OPEN_DATA_STORE_RESOLVING_SCHEMES` and
  `OPEN_DATA_STORE_SINGLE_VALUED_SCHEMES` (comma-separated). Extending the identifier vocabulary
  itself changes the standard contracts' fingerprint; appending a scheme is a vocabulary MINOR
  (see `rules.py`), so it ships as a new minor of them.
* **Market data** (prices, corporate actions, index snapshots, identifiers, fetch log, index
  calendar, index changes) is eight standard contracts plus pure recipes over Arrow tables in
  `open_data_store.market`; the market identifier schemes are a vocabulary of their own, so the
  shared one is untouched. See the "Market data" section of the README.
* **Source declarations** (`sources` dataset, `sources.published_sources`). A source's licence
  terms are descriptive and stored in the `sources` standard contract (one row per code and
  vintage); no reader enforces them: `Store.read_asof` and `market.store.load_market_inputs`
  return every source. The publisher only checks that the `source_code` of a market contract's
  rows is declared (`Contract.requires_declared_source`, outside the fingerprint); company-corpus
  contracts are not checked. `sources.describe_sources` merges installed adapters' declarations
  with the stored ones and flags undeclared codes.
* A contract marks itself as an identity dataset with `resolves_entities=True`; it is published
  before other data in each run.

## Exit codes (silent-failure doctrine)

`0` everything published or nothing to do · `3` degraded: some batches quarantined (or a MINOR
enrichment dropped, with `OPEN_DATA_STORE_DROPPED_ENRICHMENTS_DEGRADE=1`) · `1` fatal:
the run could not start, crashed, or a batch hit an error (or was deferred
behind an identity batch that did, or behind one that `--tables` leaves out or that waits as
`unknown_contract`; all are listed under `errors` and stay in `landing/`).
Every run writes `reports/publisher/<started_at>-<run_id>.json`.

## Gotchas

* DuckDB 2.0: a result read with `fetchone()` blocks the connection; use `fetchall()`.
  `execute(...).arrow()` is gone; use `con.sql(q).to_arrow_table()`.
* DuckDB needs `pytz` to return TIMESTAMPTZ values.
* DuckLake inlines small inserts into the catalogue by default; the store sets
  `DATA_INLINING_ROW_LIMIT 0` so every batch is a Parquet file under `DATA_ROOT`.
* A file catalogue admits one process at a time: no reader while the publisher runs. Use Postgres
  for anything shared.
* pyarrow `and_` / `or_` propagate nulls; row checks use the Kleene variants.
* Names (`NAME_RE`: lowercase, digits, `_`) may be SQL keywords: a column can be called `order`
  or `group`. Every schema, table, column and view name the library takes from a contract, the
  catalogue (names read back never passed `NAME_RE`) or a caller goes through `lake.quote_ident`
  (double quotes, an embedded `"` doubled). Only the library's own constant names stay raw: the
  attach alias `lake`, the schemas and `lake.ref.*` tables and their columns, and internal
  registrations such as `_batch`. Quoting stores nothing differently: tables written
  before it read and grow unchanged. Free SQL (`where`, recipe SQL) is the caller's: quote such
  columns there yourself (`where='"order" = 1'`).

## Reader for servers (MCP)

Use `read_asof(dataset, as_of, filters={col: value | [values]}, columns=[...], limit=n)`: column
names are checked against the dataset, values are bound as query parameters. `describe(dataset)`
returns the columns with types, vocabularies and documentation, the natural key and the licence.
Never forward free text into `where` or a recipe. `vintages=True` returns every vintage knowable at
the date instead of the latest per key; `freshness()` gives the last publication time and batch count.
Filters on natural-key columns are applied before the as-of window, so a filter on `entity_value`
reads only that issuer's files (one batch per issuer = one file). DuckDB 2 already pushes a filter
on the window's partition key, the natural key, by itself; the explicit push guarantees it whatever
the optimizer version. Do not merge data files without measuring.

A reader may see the lake's files under another path than the publisher (a publisher on a
server, a reader on a mounted share): set its `OPEN_DATA_STORE_DATA_ROOT` to where it sees them.
Read-only sessions attach with DuckLake's `OVERRIDE_DATA_PATH`; the publisher never does, so a
misconfigured publisher fails instead of writing files elsewhere. To run a store on a server (Postgres
catalogue, publisher, backups), see `deploy/nas/README.md`.

## CI

`push` runs on every branch so a branch is tested before its PR exists; `pull_request` runs on
PRs to `main` (a PR from a branch of this repo therefore runs twice). Each run lints, tests on
Python 3.11–3.13 with a Postgres catalogue, builds the package and checks its metadata.

## Not in v0

`assemble(save=True)` and the metrics recipes (consolidated fundamentals, leverage, TTM) arrive
with the metrics step. ntfy notification of degraded or fatal runs belongs to the job runner, as
for the producers. Production topology is decided before the first production publish.
