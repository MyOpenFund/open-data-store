# Migration: my-open-data → open-data-store

On 2026-11-22 the project was renamed from `my-open-data` to `open-data-store`, everywhere, with no
compatibility layer: code written for the old names fails at import until it is updated. The data is
not affected (see "What does not change").

## Names

| Before | After |
|---|---|
| repository `MyOpenFund/my-open-data` (GitHub redirects the old URL) | `MyOpenFund/open-data-store` |
| distribution `my-open-data` (`my-open-data[writer\|publisher\|reader]`) | `open-data-store` (`open-data-store[writer\|publisher\|reader]`) |
| import `myopendata` (`from myopendata.reader import Store`) | `open_data_store` (`from open_data_store.reader import Store`) |
| command `myopendata` (`myopendata publish`, `myopendata contracts list`) | `open-data-store` (`open-data-store publish`, …) |
| entry-point group `myopendata.contracts` | `open_data_store.contracts` |
| environment variables `MYOPENDATA_*` | `OPEN_DATA_STORE_*` (same suffix, list below) |
| reader schema metadata keys `myopendata.as_of`, `myopendata.snapshot`, `myopendata.recipe` | `open_data_store.as_of`, `open_data_store.snapshot`, `open_data_store.recipe` |
| contracts' `owner` field `my-open-data` (third column of `contracts list`; display only, not fingerprinted) | `open-data-store` |
| `deploy/nas/.env.example` store directory `/srv/my_open_data` | `/srv/open_data_store` (an example: keep your own path if you like) |

Environment variables, old suffix = new suffix after `MYOPENDATA_` / `OPEN_DATA_STORE_`:
library `DATA_ROOT`, `CATALOG`, `DATA_INLINING_ROW_LIMIT`, `KNOWN_AT_FUTURE_TOLERANCE_S`,
`RESOLVING_SCHEMES`, `SINGLE_VALUED_SCHEMES`; tests `TEST_PG`; stack (`deploy/nas/.env`) `REF`,
`HOST_DIR`, `UID_GID`, `PG_BIND`, `CATALOG_DB`, `ADMIN_PASSWORD`, `PUBLISHER_PASSWORD`,
`READER_PASSWORD`, `APPROVE`, `APPROVED_BY`.

## What does not change

- **Contract fingerprints.** They hash the contract fields only; `open-data-store contracts list`
  prints the same fingerprints as `myopendata contracts list` did. Existing approvals stay valid and
  batches written by either version publish identically.
- **Stores.** Catalogue tables, Parquet files, batch ids, the landing layout and the publisher
  reports carry no package name. Two cosmetic traces of the old name stay where they were written:
  the DuckLake snapshots committed before the rename have the commit author
  `my-open-data publisher` (new ones `open-data-store publisher`; nothing reads it), and files
  exported earlier with `export()` keep the `myopendata.*` schema metadata keys. The Postgres
  roles (`lake_publisher`, `lake_reader`) and the database name (`OPEN_DATA_STORE_CATALOG_DB`,
  e.g. `lake_catalog`) are unchanged.

## Upgrading

1. **Uninstall the old distribution first**, in every environment that had it:
   `pip uninstall -y my-open-data`, then install `myopenfund-open-data-store[...]` (see "PyPI distribution name" below). pip sees two different
   distributions; the old one would otherwise stay installed and importable.
2. Replace imports `myopendata` → `open_data_store`, the command `myopendata` →
   `open-data-store`, and the `MYOPENDATA_` prefix → `OPEN_DATA_STORE_` in environments, `.env`
   files and CI.
3. Producers that declare their own contracts register them under the entry-point group
   `open_data_store.contracts`. Under the old group they are no longer discovered.
4. Code that reads the reader's schema metadata reads the `open_data_store.*` keys.
5. A running Compose stack (`deploy/nas/`): rename every `.env` key `MYOPENDATA_*` →
   `OPEN_DATA_STORE_*` (values unchanged), use the new `compose.yaml`, and set
   `OPEN_DATA_STORE_REF` to a commit at or after the rename (a commit from before it still
   installs as `my-open-data` and pip refuses the name mismatch). The catalogue lives in the
   stack's `pgdata` volume, whose name starts with the Compose project (stack) name: renaming the
   stack gives it a new, empty volume. Either keep the stack name, or move the catalogue:
   1. On the old stack, after its last publish, take a dump that holds it: start the stack once
      with an empty `landing/` (its `backup` runs after the previous publish), or run
      `docker compose run --rm backup`. The dump taken at the start of a publishing run does not
      hold that run. Stop the old stack; do not delete it or its volume yet.
   2. Create the new stack with the renamed `.env`. Keep `OPEN_DATA_STORE_HOST_DIR` pointing at
      the same files (move the directory first if you change it).
   3. Before its first full start, restore (`deploy/nas/README.md`, restore):
      `docker compose up -d --wait catalog`, `docker compose run --rm init`, then
      `docker compose run --rm backup sh -c 'pg_restore --exit-on-error -d "$PGDATABASE" /data/backups/<dump>'`.
   4. Start the new stack with an empty `landing/`: `contracts list` shows the same fingerprints,
      `publish` finds nothing to do, and a `lake_reader` read gives the same row counts as before.
   5. Only then delete the old stack, and its `pgdata` volume once you no longer need a way back.

## PyPI distribution name

From 0.1.0 the package is published on PyPI as `myopenfund-open-data-store` (the `myopenfund-`
prefix groups the MyOpenFund packages). Only the distribution name changes: the import name
(`open_data_store`), the command (`open-data-store`) and the entry-point group stay.

- In every environment that installed the earlier `open-data-store` distribution (from a git URL),
  run `pip uninstall -y open-data-store` first, then `pip install "myopenfund-open-data-store[reader]"`:
  both distributions own the same import package.
- The NAS stack (`deploy/nas/compose.yaml`) installs `myopenfund-open-data-store[publisher]` from the
  same git URL and `OPEN_DATA_STORE_REF` as before; pip refuses a direct reference whose name
  differs from the built metadata, so use a ref at or after this rename.

## 0.6.0: upgrading

Two contracts gain a nullable column, both approved by themselves on the first batch written under
them: `prices` 1.2.0 (`volume_exact`) and `entity_observations` 1.1.0 (`sic`). Each has its section
below; what they share is that **a publisher quarantines a batch written under any other version of
its contract**, so producers and store move together, from an empty `landing/`.

| Contract | 0.4.x | 0.5.0 | 0.6.0 |
|---|---|---|---|
| `prices` | 1.0.0 | 1.1.0 | 1.2.0 |
| `entity_observations` | 1.0.0 | 1.0.0 | 1.1.0 |
| `instrument_identifiers` | 1.0.0 | 1.1.0 | 1.1.0 |
| `instrument_profiles`, `catalog_members` | absent | 1.0.0 | 1.0.0 |

Every other contract keeps its version, its fingerprint and its approval.

**Straight from 0.4.x.** 0.5.0 can be skipped: a store whose `prices` is approved at 1.0.0 takes
1.2.0 as one MINOR, and its table gains `volume_basis` and `volume_exact` with the first new row.

1. Stop every producer. Publish `landing/` with the old version until it is empty, and move out of it
   what cannot publish. Dump the catalogue.
2. In the same step, set the store and every producer to 0.6.0:
   - the store stack: `OPEN_DATA_STORE_REF`, with the 0.6.0 `compose.yaml` (the older one still works, but
     keeps the password in the catalogue string and has no `OPEN_DATA_STORE_EXTRA_PACKAGES`);
   - **every package installed beside the store** (`OPEN_DATA_STORE_EXTRA_PACKAGES`, e.g. macro-data) at a
     version that accepts 0.6.0. One that still asks for `<0.6` makes `install` fail, and neither the
     approvals nor `publish` run: check it before you start;
   - the producers: market-data 0.3.0, and any other in an environment that holds open-data-store 0.6.0.
     company-corpus on an older one writes `entity_observations` 1.0.0: that batch is quarantined and
     the facts of its new issuers follow (`unknown_entity`).
3. From 0.4.x only: add `instrument_profiles:1 catalog_members:1` to `OPEN_DATA_STORE_APPROVE`, with
   `OPEN_DATA_STORE_APPROVED_BY`, before a producer lands them.
4. Start the store with an empty `landing/` first: `open-data-store contracts list` prints the versions
   of the table above. Then start the producers.
5. Upgrade the readers that ask for the contract's columns once a 1.2.0 `prices` batch has written a row
   (section below).

**Going back** needs no restore: from an empty `landing/`, an older version put back publishes again
under its own approved definition, on the table that gained the columns (null in its rows). Checked
0.4.1 → 0.6.0 → 0.4.1 → 0.6.0 on `prices`. Producers and store move back together, as they moved
forward. Restore the dump only to undo what was published since.

**What an operator sees change:**

- A batch refused with `conflicting_republish` gets a `conflicts.json` beside its `reason.json`, with the
  key and the stored and sent values of the first rows in conflict. It is on by default (20 rows).
  `OPEN_DATA_STORE_QUARANTINE_SAMPLE_ROWS` in the publisher's environment sets another number, `0` writes
  no file; a value that is not a whole number of 0 or more stops the command. The compose recipe does
  not pass the variable: add it to the `publish` service to change the default. The file holds values
  of the store: keep `landing/_quarantine/` as private as the batches. Quarantined batches from before
  the upgrade get no file; one moved back to `landing/` and refused again does. A producer that
  publishes itself (the market-data job) reads the variable from its own environment.
- `publish --tables` leaves a fact batch pending (exit 1) instead of quarantining it (exit 3) when its
  entities may be in an identity batch the run leaves out.
- An error on one batch that is not a database error no longer ends the run: the batch stays in
  `landing/`, listed under `errors` (exit 1), and the others publish.
- The run report has a `dropped_enrichments` list. `OPEN_DATA_STORE_DROPPED_ENRICHMENTS_DEGRADE=1` makes
  such a run exit 3; the default keeps exit 0.
- From 0.4.x only: a batch of a contract no installed package declares stays in `landing/`
  (`unknown_contract`, exit 1) instead of being quarantined (exit 3).
- The compose recipe passes the publisher's password as `PGPASSWORD`, no longer inside
  `OPEN_DATA_STORE_CATALOG`. Same `.env` keys.

## 0.6.0: `prices` 1.2.0 (`volume_exact`)

The publisher approves 1.2.0 by itself on the first batch written under it (`auto-minor`). The new
row check `volume_exact_range` refuses a stated value that is not finite or is negative (NULL
passes).

**Readers.** `load_market_inputs` reads a table published under 1.1.0 with `volume_exact` null.
The published table itself gains the column only when a 1.2.0 batch writes a row: until then
`Store.read_asof("prices_v1")` has no `volume_exact`, and a reader that asks for
`PRICES.schema.names` fails (`table.select(...)`: `KeyError`; `read_asof(..., columns=...)`:
`ValueError`, unknown column). Publish one 1.2.0 `prices` batch before such
readers move to 1.2.0 (step 3 below). `volume` is unchanged; the recipe output
(`RESOLVED_PRICES_SCHEMA`) does not carry `volume_exact`.

**Producers.** Rows built from dicts with `pa.Table.from_pylist(rows, schema=PRICES.schema)` get
NULL for a missing `volume_exact` and keep working. A table built with
`pa.table(mapping, schema=PRICES.schema)`, or a table without the column, is refused (`KeyError`,
`missing_columns`): give `volume_exact` (`None` when unknown). A producer pinned to a release whose
`prices` is 1.1.0 (or 1.0.0) keeps writing batches of that version.

**Batches written under 1.1.0 or 1.0.0.** A publisher accepts only batches written under exactly its own
version of a contract, so a 1.2.0 publisher quarantines every `prices` batch written under an earlier one
(`batch_written_with_other_contract_definition`, exit 3), and a 1.1.0 publisher does the same to a
1.2.0 batch. On a store where a producer publishes with its own pinned open-data-store while the
store's own publisher runs another version over the same `landing/` (the NAS: the market-data
image and the store stack), a batch left pending by one is met by the other. So:

1. Stop the producers; publish `landing/` until it is empty, with the version that wrote it; dump
   the catalogue.
2. Move the producer's pin and the store's version to the 1.2.0 release together, then restart.
3. Let the producer publish a 1.2.0 `prices` batch that writes at least one new row (`rows` > 0 in
   the run report; re-emitted sessions write none) before upgrading readers that ask for the
   contract's columns from the published table.
4. To recover a lost catalogue, restore a dump; do not rebuild from `landing/_published/`: the
   1.1.0 batches there would be quarantined (as in the 0.5.0 steps below).

**Re-emitted sessions.** On a store whose `prices` was first approved before 1.2.0, a re-emitted
row that fills `volume_exact` over a published NULL at the same `known_at` is not written and is
listed under `dropped_enrichments` (exit 0 unless `OPEN_DATA_STORE_DROPPED_ENRICHMENTS_DEGRADE=1`):
only sessions published after the upgrade carry the value. On a store first approved at 1.2.0 the
column is strict: the same re-emission is `conflicting_republish` and its batch is quarantined
(exit 3). A producer that writes NULL there first and fills it later must not re-emit those
sessions.

## 0.6.0: `entity_observations` 1.1.0 (`sic`)

`entity_observations` 1.1.0 appends a nullable `sic` (the SEC SIC code, four ASCII digits, never
`0000`; NULL = not stated) and the row check `sic_code` that refuses an empty or malformed code.
It is an auto-MINOR: the publisher approves it by itself on the first batch, and a table published
under 1.0.0 reads with `sic` NULL. A producer that does not know the column, building its table from
the installed schema, writes NULL. company-corpus emits `sic` only when the installed contract
declares it (company-corpus#48).

**Move the producer pin and the store together**, as for every earlier MINOR (see "Batches written
before 0.5.0" below). A batch written under 1.0.0 that meets a 1.1.0 publisher is quarantined
(`batch_written_with_other_contract_definition`); so is a 1.1.0 batch met by a 1.0.0 publisher.
`entity_observations` is the identity table, so the facts of issuers that batch would have
declared are then quarantined as `unknown_entity` in the same run (not deferred). The way out is
the same: drain `landing/` with the old version before the upgrade (steps below), or have the
upgraded producer emit the identity rows and those facts again.

**Filling the codes.** Re-publishing archives the store already holds does not write `sic` on
rows already published at the same `known_at`: the run report lists them under
`dropped_enrichments`. Fill the codes with a fresh submissions fetch, which adds one row per issuer
at the fetch day: company-corpus `store-batches --refresh-submissions --write`.

## 0.5.0: instrument profiles and catalogues

No migration for existing callers. `MarketInputs` gains `profiles` and `catalog_members`, optional
fields with empty defaults; a store without them reads them empty. The new recipe
`market.catalog.catalog_intervals` is additive.

Operators (for example the NAS stack): set `OPEN_DATA_STORE_REF` to the 0.5.0 release, add
`instrument_profiles:1 catalog_members:1` to `OPEN_DATA_STORE_APPROVE` (with
`OPEN_DATA_STORE_APPROVED_BY`) and redeploy. `instrument_identifiers` 1.1.0 is a vocabulary MINOR
of 1.0.0 (three identifier schemes appended): the publisher approves it by itself on the first
batch written under it (`auto-minor` in the run report). `prices` 1.1.0
(nullable `volume_basis` appended) is the same kind of MINOR: approved by itself, and a table
published under 1.0.0 reads with `volume_basis` null. The other market contracts keep their
fingerprints and approvals.

**Batches written before 0.5.0.** A publisher accepts only batches written under exactly its own
version of a contract. A 0.5.0 publisher therefore quarantines every `prices` and
`instrument_identifiers` batch written under 1.0.0 (`batch_written_with_other_contract_definition`,
exit 3): those still in `landing/` at the upgrade, and those moved back from `landing/_published/`
to rebuild a store. Rows already published stay readable. So:

1. Before the upgrade, stop the producers and publish `landing/` with the old version until it is
   empty (move out of it what cannot publish), then dump the catalogue.
2. Upgrade the producers together with the store.
3. To recover a lost catalogue, restore a dump; do not rebuild from `landing/_published/`
   (`deploy/nas/README.md`, restore).

If such a batch was quarantined, its rows are not in the store: have the upgraded producer emit
them again (rows already published are skipped).

**Producers:** a producer that builds `prices` rows from `PRICES.schema` (for example
`pa.Table.from_pylist(rows, schema=PRICES.schema)` with dict rows) must now give `volume_basis`
(`None` when unknown), or pyarrow refuses the rows. market-data before 0.3.0 pins
`open-data-store<0.5` and keeps writing 1.0.0 batches, which a 0.5.0 publisher quarantines:
upgrade it together with the store.

## 0.4.0: index calendar and dated changes

No migration for existing callers. `membership_intervals` and `unresolved_members` take the new
keywords `calendar=None` and `changes=None`; without them the result is the strict rule, as
before. The two new standard contracts `index_calendar` and `index_changes` must be approved on a
store before producers publish them. `load_market_inputs` now also returns them
(`MarketInputs.calendar`, `.changes`), as optional fields with empty defaults.

Operators (for example the NAS stack): set `OPEN_DATA_STORE_REF` to the 0.4.0 release, add
`index_calendar:1 index_changes:1` to `OPEN_DATA_STORE_APPROVE` (with
`OPEN_DATA_STORE_APPROVED_BY`) and redeploy. The six existing market contracts keep their
fingerprints and approvals.

## 0.3.0: user sources

**Breaking API** (`open_data_store.sources` and `open_data_store.market.store`):

- `filter_sources`, `restricted_codes`, `ml_forbidden_codes` and `SYMBOL_SCHEME` are removed from
  `open_data_store.sources`: no reader filters rows by source any more.
- `SourceInfo` loses `access`, `no_public_display` and `no_ml_training`, and its positional order
  changes to `(code, licence, terms_url, attribution, redistribution, public_display,
  ml_training, origin)`; `terms_url` and `attribution` default to `""`, the three flags are
  `True`, `False` or `None` ("not stated"), `origin` is `adapter`, `file` or `operator`. A 0.2.0
  positional call such as `SourceInfo("x", "lic", "url", "attr", "restricted")` is refused with
  a `ContractError` naming `redistribution`: pass keywords.
- `load_market_inputs` loses `allowed_restricted`.

**New contract `sources`** (`sources:1`), and a publisher rule: a batch of a market contract
(`prices`, `corporate_actions`, `index_snapshots`, `vendor_total_return`,
`instrument_identifiers`, `fetch_log`) whose `source_code` has no row in the published `sources`
dataset is **not published**. It is not quarantined either: it stays pending in `landing/`, the
run report carries an error `{"batch_id": ..., "error": "undeclared_source:[...]"}` (exit status
1, errors in the run report, not a fatal stop), and a later run publishes it once the declaration
is published. Within one run the `sources` batches publish first, so a declaration landed with its rows is enough. company-corpus's
contracts are not checked. The six market contracts keep their fingerprints and approvals.

**Upgrading an existing 0.2.0 store** (for example the NAS stack):

1. Rows *published* before 0.3.0 stay readable as they are: nothing is republished, no fingerprint
   changes. Market batches landed under 0.2.0 but still pending (in `landing/<table>/`) stay
   pending until their codes are declared.
2. In `.env`, set `OPEN_DATA_STORE_REF` to the 0.3.0 release and add `sources:1` to
   `OPEN_DATA_STORE_APPROVE` (with `OPEN_DATA_STORE_APPROVED_BY`).
3. Start the stack once with **only** the `sources` declarations in `landing/`: one declaration per
   market `source_code` already in the store (`SELECT DISTINCT source_code` on each market table
   lists them), written with `sources_table` and `write_batch` or with the producer's own tooling
   (market-data). The run approves `sources` and publishes the declarations.
4. Only then land new market batches (and start again for any batches left pending).

Otherwise (market batches landed before their declarations, or `sources` not approved yet): the
run exits with status 1 (errors in the run report), not a fatal stop, and quarantines nothing;
each such batch stays in `landing/` with an `undeclared_source:[...]` error in the run report. To recover, approve `sources`, land and publish
the missing declarations, and start again: the pending batches publish. If a `sources` batch
fails on infrastructure in a run, its dependents are deferred the same way, with an error starting
`deferred: sources batch failed in this run`; the next run publishes both.

**Restoring or rebuilding a store** (`deploy/nas/README.md`, restore): republishing
`landing/_published/` needs the `sources` batches too. They are in `landing/_published/sources_v1/`
like any other batch: move them back with the market batches (a run publishes them first). A
market batch already published (its `batch_id` in the ledger) is skipped as a duplicate, declared
or not.

## 0.2.0: market data

No migration. Existing contracts, fingerprints, approvals and batches are unchanged. The six new
market contracts (`prices`, `corporate_actions`, `vendor_total_return`, `index_snapshots`,
`instrument_identifiers`, `fetch_log`) must be approved on a store before producers publish them
(`open-data-store contracts list` shows them). The recipes need the new optional extra
`myopenfund-open-data-store[recipes]`.

Two behaviour changes outside market data:

- `conform` (the writer's and the publisher's validation): a null now passes the vocabulary
  check of a nullable column with allowed values; it used to be refused
  (`value_not_allowed`). Required columns still refuse nulls (`nulls_in_required`). No
  fingerprint changes; a batch refused before only for such nulls is accepted now.
- `Store.is_published(dataset)` is new: true when the dataset is approved and a first batch was
  published (its table exists); `UnknownDataset` when it is not approved.
