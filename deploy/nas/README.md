# Running an open-data-store (Docker Compose / Dockge)

One stack holds a whole store: its Postgres catalogue, the Parquet files, the dumps and the
publisher. It runs the same on a laptop, a NAS or a rented server.

1. Copy `.env.example` to `.env` next to `compose.yaml` and fill it (the store directory, passwords,
   where the catalogue port is published, the open-data-store commit). Passwords take effect only
   when the catalogue and roles are first created; to change one later, run `ALTER ROLE ...
   PASSWORD` by hand (for the admin, inside Postgres) and update `.env` to match.
   `OPEN_DATA_STORE_PG_BIND` must include a private address (`127.0.0.1:5433`, or a VPN address); a
   bare port publishes on all interfaces.
2. `docker compose up -d` (in Dockge: Démarrer). `catalog` stays up; `init` creates the roles and
   the database; `install` installs open-data-store; `backup` dumps the catalogue to `backups/`;
   `publish` publishes what is in `landing/`, never without a successful dump.
   `install` and `publish` need outbound internet (pip and git; DuckDB downloads its extensions at
   each start). `docker compose up -d` (Dockge: Démarrer) returns success even if `publish` fails:
   read `docker compose logs publish` (Dockge: the publish container's log) for the JSON report and
   the exit status. After a failed backup the `publish` container still shows its previous run's
   exit status: check `backup`'s status and the timestamps first.
3. Approve each contract once, before its first publish: set `OPEN_DATA_STORE_APPROVE` and
   `OPEN_DATA_STORE_APPROVED_BY` in `.env`, start again. Approving again is a no-op. Do it before
   the first batches land (or start the stack once with an empty `landing/` and the approvals set).
   A batch published without an approved contract is quarantined and moved to
   `landing/_quarantine/`; `push_landing.py` will not copy it again, so move it back into
   `landing/<table>/` by hand once the contract is approved.
   A batch refused because it contradicts published rows (`conflicting_republish`) shows the first
   of them in `conflicts.json` there: stored and sent values, so keep that folder private.
   Market data needs the `sources` contract approved too (`sources:1`), and a published
   declaration for each `source_code` before its market batches publish: a market batch of an
   undeclared code is not quarantined, it stays in `landing/` with an `undeclared_source` error in
   the report until a later run finds its declaration. Upgrading a store from 0.2.0: follow
   `docs/MIGRATION.md` (0.3.0) — approve `sources:1`, start once with only the declarations of
   the codes already in the store, then land new market batches. From 0.4.0, also approve
   `index_calendar:1 index_changes:1` (space-separated, like the other approvals in
   `OPEN_DATA_STORE_APPROVE`) before their first batches land.
   Producer-owned contracts (a producer package that declares its own contracts, e.g.
   macro-data): list the package in `OPEN_DATA_STORE_EXTRA_PACKAGES`, pinned to the exact version
   the producer writes with, start the stack (`install` then shows its contracts in
   `contracts list`), then approve them like the others. Install and approve before the
   producer's first batches land. A batch of a contract the publisher does not know is not
   quarantined: it stays in `landing/` with an `unknown_contract` error in the report until a run
   with the package installed. When the producer upgrades its contracts, update the pin here in
   the same step, or its batches are quarantined as written with another contract definition.
   The package's own open-data-store requirement must accept the version at `OPEN_DATA_STORE_REF`:
   pip installs both in one run and fails otherwise, and then nothing publishes (standard
   contracts included) until the two pins agree. Move `OPEN_DATA_STORE_REF` and the producer pin
   together. An `unknown_contract` batch that will never become known (an old major after a
   contract moved on, a retired producer, a corrupt manifest) fails every run with exit 1 until
   it is moved out of `landing/<table>/` by hand. A producer-owned identity contract (one that
   resolves entities) must be installed before facts that need its entities land, or those facts
   are quarantined as `unknown_entity`.
4. To publish again, put new batches in `landing/` and start the stack again. The market-data
   job publishes the market tables itself (`publish --tables`); this stack's `publish` still
   publishes everything else left in `landing/`.
5. Before moving `OPEN_DATA_STORE_REF` to a release with a new MINOR of a contract
   (`docs/MIGRATION.md` names them): the new publisher quarantines the batches written under the
   earlier version. So stop the producers, start the stack until `landing/` holds no batch (move
   out what cannot publish), and dump the catalogue (`docker compose run --rm backup`). Then move
   `OPEN_DATA_STORE_REF` and the producers' open-data-store together. If a batch was quarantined
   all the same (`batch_written_with_other_contract_definition`), have the upgraded producer emit
   its rows again; rows already published are skipped.

Producers on the same machine write into `<OPEN_DATA_STORE_HOST_DIR>/landing`. Producers elsewhere
write to a local landing and copy it with `push_landing.py SRC DEST` (for example to an SMB mount):
one atomic rename per batch, so the publisher never sees half a batch.

Readers elsewhere connect as `lake_reader` on `OPEN_DATA_STORE_PG_BIND` and set
`OPEN_DATA_STORE_DATA_ROOT` to where they see the same files; read-only sessions accept a data path
that differs from the publisher's.

Backups: the catalogue's Postgres data lives in the Docker volume `<project>_pgdata`, outside
`OPEN_DATA_STORE_HOST_DIR`, because Postgres must `chmod 0700` its data directory and datasets with
NFSv4 ACLs (typical of SMB shares, e.g. TrueNAS) refuse it; a bind mount to a POSIX directory would
also work. Your machine's snapshots of `OPEN_DATA_STORE_HOST_DIR` therefore cover the files and the
dumps, not the live catalogue: the dump in `backups/` is the catalogue's backup. `backup` runs
before `publish`, so the newest dump never holds the latest publish. Dumps accumulate, one per
start; prune `backups/` yourself.

**The volume is the catalogue.** `docker compose down -v`, `docker volume prune`, deleting the
stack in Dockge, or starting it under another project name (Dockge: another stack name) loses
the catalogue or leaves it in a volume the stack no longer uses: the store then starts empty.

To restore a dump, do it before the stack publishes into the new catalogue (otherwise the
`ducklake_*` tables already exist and `pg_restore` fails):

```sh
docker compose up -d --wait catalog
docker compose run --rm init
docker compose run --rm backup sh -c 'pg_restore --exit-on-error -d "$PGDATABASE" /data/backups/<file>.dump'
```

then republish the batches of `landing/_published/` newer than the dump (move them back into
`landing/<table>/`), and start the stack. Include the `sources` batches
(`landing/_published/sources_v1/`): market batches publish only once their codes are declared,
and a run publishes the `sources` batches first.

Restore a dump rather than rebuild the store from `landing/_published/`: the publisher quarantines
every batch written under an earlier version of its contract (all `prices` and
`instrument_identifiers` batches from before 0.5.0), and their rows are then missing from the
rebuilt store. The same holds for such batches newer than the dump. Without any dump, first
publish the older batches alone with an open-data-store commit that has their contract version
(`contract_version` in each `batch.json`), then move `OPEN_DATA_STORE_REF` forward and publish the
rest.

`roles.sql` is the same SQL as `init`, for a store on a Postgres you already run.
