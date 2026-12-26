"""Store side: audit landed batches and publish them atomically into DuckLake (spec §6).

The publisher is the only writer to the lake. Never trust a producer: every batch is re-read and
re-validated against the approved contract, its batch id and hashes are recomputed, and only then
published. A bad batch goes to landing/_quarantine/ with a reason.json, never into the lake, and
never stops the other batches of the run.
"""

from __future__ import annotations

import fcntl
import json
import re
import shutil
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from open_data_store.config import StoreConfig
from open_data_store.contracts.base import Contract
from open_data_store.contracts.registry import discover_contracts
from open_data_store.contracts.rules import (
    RESERVED,
    ROW_CHECKS,
    BatchInvalid,
    conform,
    validate_contract,
)
from open_data_store.contracts.standard.sources import SOURCES
from open_data_store.lake import (
    LAKE,
    connect,
    qualified,
    quote_ident,
    redact_secrets,
    registered,
)
from open_data_store.publisher.entities import (
    EntityConflict,
    UnresolvableSubject,
    load_links,
    rebuild_attributes,
    resolve_facts,
    resolve_observations,
)
from open_data_store.writer.batch import DATA, MANIFEST, batch_id_for, content_hash, file_sha256

EXIT_OK, EXIT_FATAL, EXIT_DEGRADED = 0, 1, 3  # silent-failure doctrine
BATCH_ID_RE = re.compile(r"[0-9a-f]{32}")
LOCK = ".publisher.lock"
REASON = "reason.json"
# Rows of a conflicting batch with their stored and sent values. In the quarantine directory only,
# next to the data file that already holds them; never in a report, an error text or a log.
CONFLICTS = "conflicts.json"
DEFERRED = "deferred: an identity batch failed in this run"
# A fact batch with unknown entities while `tables` leaves out an identity table holding batches:
# its entities may be in one of them, so it waits for a run that includes the identity table.
IDENTITY_PENDING = "deferred: an identity batch is pending outside --tables"
# A batch committed to the lake whose directory could not be moved to _published/ afterwards.
PUBLISHED_MOVE_FAILED = "published; move to _published/ failed"
# A market batch whose source_code is undeclared because a sources batch failed in this run.
SOURCES_DEFERRED = "deferred: sources batch failed in this run"
MANIFEST_KEYS = (
    "batch_id",
    "contract",
    "contract_version",
    "contract_fingerprint",
    "producer",
    "run_id",
    "rows",
    "content_sha256",
    "files",
    "written_at",
)


class RollbackFailed(Exception):
    """A publishing transaction could not be rolled back. Not a duckdb.Error on purpose: it is
    not caught per batch, so it ends the run as fatal instead of going on on that connection."""


@dataclass
class PublishReport:
    run_id: str
    started_at: str
    published: list[dict] = field(default_factory=list)
    skipped_duplicates: list[str] = field(default_factory=list)
    skipped_rows: int = 0  # audited rows already published with identical values
    quarantined: list[dict] = field(default_factory=list)
    # per-batch failures (infrastructure or any other error), fact batches deferred behind a
    # failed identity batch or one that `tables` leaves out (error text starting "deferred:"),
    # batches of an undeclared source ("undeclared_source:") or of a contract no installed
    # package declares ("unknown_contract:"); all of them stay in landing/ for a rerun
    errors: list[dict] = field(default_factory=list)
    # batches per landing table not selected by `tables`; {} when every table was selected
    left_pending: dict[str, int] = field(default_factory=dict)
    fatal: str | None = None
    finished_at: str | None = None
    # rows whose MINOR-added value over a published NULL was not written (same known_at):
    # {batch_id, contract, rows, columns}; degrades the run only with dropped_enrichments_degrade
    dropped_enrichments: list[dict] = field(default_factory=list)
    dropped_enrichments_degrade: bool = False

    @property
    def exit_code(self) -> int:
        if self.fatal or self.errors:
            return EXIT_FATAL
        if self.quarantined or (self.dropped_enrichments and self.dropped_enrichments_degrade):
            return EXIT_DEGRADED
        return EXIT_OK

    def to_json(self) -> str:
        d = dict(self.__dict__)
        d["exit_code"] = self.exit_code
        return json.dumps(d, indent=2, default=str)


def _definition(c: Contract) -> dict:
    return {
        "columns": [
            [col.name, str(col.type), col.nullable, list(col.allowed or ())] for col in c.columns
        ],
        "natural_key": list(c.natural_key),
        "kind": c.kind,
        "entity_column_pair": list(c.entity_column_pair or ()),
        "checks": list(c.checks),
        "partition_by": list(c.partition_by),
        "licence": c.licence,
        "resolves_entities": c.resolves_entities,
        # documentation travels with the approval so readers can describe a dataset without the
        # producer package installed; never compared (not part of the data definition)
        "docs": {"dataset": c.doc, "columns": {col.name: col.doc for col in c.columns}},
    }


def _semver(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


class ApprovalRefused(ValueError):
    pass


def approve_contract(
    cfg: StoreConfig, contract: Contract, approved_by: str, *, force: bool = False
) -> str:
    """The reviewed step (spec §6.1): register a contract version as publishable.

    Returns "approved" (new row) or "already_approved" (no-op). A definition that is neither
    approved nor an additive MINOR of the approved one is refused unless force=True: a major's
    table already holds rows of the approved shape.
    """
    validate_contract(contract)
    con = connect(cfg, read_only=False)
    try:
        state = _approval_state(con, contract)
        if state == "approved":
            return "already_approved"
        if state == "fingerprint_mismatch" and not force:
            raise ApprovalRefused(
                f"{contract.table_name} {contract.version} is not an additive change of the "
                "approved definition; publish it as a new major (or force)"
            )
        con.execute(
            "INSERT INTO lake.ref.contracts VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                contract.name,
                contract.major,
                contract.version,
                contract.fingerprint(),
                json.dumps(_definition(contract)),
                approved_by,
                datetime.now(UTC),
            ],
        )
        return "approved"
    finally:
        con.close()


def _same_or_widened(old: list, new: list) -> bool:
    """A column is unchanged, or its non-empty vocabulary only gained values at the end."""
    if old[:3] != new[:3]:
        return False
    return old[3] == new[3] or (bool(old[3]) and new[3][: len(old[3])] == old[3])


def _additive(old: dict, new: dict) -> bool:
    """MINOR rule (D6): everything else equal; new columns appended and nullable; an existing
    non-empty vocabulary may gain values after its current ones (never removed/reordered).
    Row checks may be appended too, but only checks that read nothing but columns appended in
    this MINOR and that accept NULL there (run here on one all-NULL row): old rows hold NULL in
    those columns and a producer unaware of them writes NULL, so no published row is judged again
    and no older producer's batch is refused by the new rule."""
    if any(old.get(k) != new.get(k) for k in new if k not in ("columns", "docs", "checks")):
        return False
    n = len(old["columns"])
    kept, added = new["columns"][:n], new["columns"][n:]
    if not (
        len(kept) == n
        and all(_same_or_widened(o, c) for o, c in zip(old["columns"], kept, strict=True))
        and all(c[2] for c in added)
    ):
        return False
    old_checks, new_checks = list(old.get("checks") or []), list(new.get("checks") or [])
    if new_checks[: len(old_checks)] != old_checks:
        return False  # a check removed or reordered
    appended = {c[0]: c[1] for c in added}
    for chk in new_checks[len(old_checks) :]:
        if chk not in ROW_CHECKS:
            return False  # unknown here: cannot tell what it reads
        needs, check = ROW_CHECKS[chk]
        if not needs or not set(needs) <= set(appended):
            return False  # reads no declared column, or one the major already had
        if not _passes_on_null(check, {n: appended[n] for n in needs}):
            return False  # would refuse NULL: old rows and unaware producers
    return True


def _passes_on_null(check, columns: dict[str, str]) -> bool:
    """The check accepts one row holding NULL in every column it reads."""
    try:
        fields = [pa.field(n, _arrow_type(t)) for n, t in columns.items()]
        return check(pa.table({f.name: pa.nulls(1, f.type) for f in fields})) == []
    except Exception:  # noqa: BLE001 — a check that cannot judge NULL is not a safe MINOR
        return False


def _arrow_type(name: str) -> pa.DataType:
    """The Arrow type of a stored definition's type string (`str(pa type)`). Parametrised types
    (timestamps with a zone, decimals) fall back to null: a check that cannot judge a null-typed
    column then refuses the MINOR, the safe side (approve it by hand after review)."""
    try:
        return pa.type_for_alias(name)
    except (ValueError, KeyError):
        return pa.null()


def _approval_state(con, c: Contract) -> str:
    rows = con.execute(
        "SELECT fingerprint, definition_json, version FROM lake.ref.contracts "
        "WHERE name = ? AND major = ? ORDER BY approved_at",
        [c.name, c.major],
    ).fetchall()
    if not rows:
        return "not_approved"
    if any(fp == c.fingerprint() for fp, _, _ in rows):
        return "approved"
    latest = max(rows, key=lambda r: _semver(r[2]))
    if _semver(c.version) > _semver(latest[2]) and _additive(json.loads(latest[1]), _definition(c)):
        return "auto_minor"
    return "fingerprint_mismatch"


def _schema(c: Contract) -> str:
    return "facts" if c.kind == "fact" else "derived"


def _fq(c: Contract) -> str:
    """The contract's table as quoted SQL (names go through quote_ident, never raw)."""
    return qualified(LAKE, _schema(c), c.table_name)


def _published_columns(con, c: Contract) -> set[str] | None:
    """Column names of the contract's published table, or None if it does not exist yet."""
    schema = _schema(c)
    exists = con.execute(
        "SELECT count(*) FROM duckdb_tables() WHERE database_name = 'lake' AND schema_name = ? "
        "AND table_name = ?",
        [schema, c.table_name],
    ).fetchall()[0][0]
    if not exists:
        return None
    return {r[0] for r in con.execute(f"DESCRIBE {_fq(c)}").fetchall()}


def _first_columns(con, c: Contract) -> list[str]:
    """Column names of the first approved definition of the contract's major.

    The lowest approved version recorded in ref.contracts; columns that later MINORs added are not
    in it. Falls back to the contract's own columns if the major has no approval row yet or the
    first row's definition is unreadable (NULL, malformed JSON, no `columns`).
    """
    rows = con.execute(
        "SELECT version, definition_json FROM lake.ref.contracts WHERE name = ? AND major = ?",
        [c.name, c.major],
    ).fetchall()
    if not rows:
        return [col.name for col in c.columns]
    first = min(rows, key=lambda r: _semver(r[0]))
    try:
        return [col[0] for col in json.loads(first[1])["columns"]]
    except (TypeError, ValueError, KeyError, IndexError):
        return [col.name for col in c.columns]


@dataclass(frozen=True)
class _Comparison:
    """How a batch's rows are compared with the published ones of the same (key, known_at).

    `where` scopes the published side (alias t) and `on` joins it to `_incoming` (alias i)."""

    key: list[str]
    strict: list[str]  # columns of the major's first approved definition
    added: list[str]  # columns a later MINOR added
    where: str
    on: str

    def differs(self, name: str) -> str:
        """SQL: this column makes the row a conflict (strictly, or over a published value)."""
        n = quote_ident(name)
        sql = f"t.{n} IS DISTINCT FROM i.{n}"
        return sql if name in self.strict else f"(t.{n} IS NOT NULL AND {sql})"

    @property
    def same(self) -> str:
        parts = [f"NOT {self.differs(n)}" for n in (*self.strict, *self.added)]
        return " AND ".join(parts) or "TRUE"


def _comparison(con, c: Contract, out: pa.Table, have: set[str]) -> _Comparison:
    key = [*c.natural_key, "known_at"]
    first = _first_columns(con, c)
    comparable = [n for n in out.column_names if n not in key and n not in RESERVED and n in have]
    scoped = [
        s
        for s in dict.fromkeys([*(c.entity_column_pair or ()), *c.partition_by])
        if s in c.natural_key
    ]
    qi = quote_ident
    where = " AND ".join(
        f"EXISTS (SELECT 1 FROM _incoming AS x WHERE x.{qi(s)} IS NOT DISTINCT FROM t.{qi(s)})"
        for s in scoped
    )
    return _Comparison(
        key=key,
        strict=[n for n in comparable if n in first],
        added=[n for n in comparable if n not in first],
        where=where or "TRUE",
        on=" AND ".join(f"t.{qi(k)} = i.{qi(k)}" for k in key),
    )


@dataclass(frozen=True)
class _Known:
    """What `_split_known` found: rows to insert, rows skipped, positions of the conflicting rows,
    rows with a dropped enrichment and the columns concerned."""

    new: pa.Table
    skipped: int = 0
    conflicts: tuple[int, ...] = ()
    lost: int = 0
    lost_columns: tuple[str, ...] = ()


def _split_known(con, c: Contract, out: pa.Table) -> _Known:
    """Row-level idempotence for fact contracts (chantier 8, spec §2).

    A row whose (natural_key, known_at) is already published is skipped when an identical row
    exists, and counted as a conflict otherwise: a value cannot change without a later known_at.
    Values are compared exactly (null-safe), so a producer must re-emit bit-identical values,
    floats included. Columns of the major's first approved definition are compared strictly
    (intersected with the published table). Columns added by a later MINOR are compared only
    where the published row holds a value: old rows holding NULL in them are still skipped, but
    changing a published value is a conflict. Enriching a NULL in such a column at the same
    known_at is skipped and the new value is NOT written; it needs a later known_at to be
    recorded; such rows are counted, with their columns, in `lost`. The lookup is scoped
    to the batch's values of the natural-key columns among the entity column pair and the
    partition columns, so its cost follows the batch, not the table, and it depends neither on
    entity resolution nor on columns outside the key.
    """
    if c.kind != "fact" or out.num_rows == 0:
        return _Known(out)
    have = _published_columns(con, c)
    if have is None:
        return _Known(out)
    cmp = _comparison(con, c, out, have)
    qi, same = quote_ident, cmp.same
    # per MINOR-added column: an identical match whose published value is NULL where the
    # incoming row holds one (the enrichment that is skipped, not written). A column of the batch
    # that the table does not have yet (the first batches after the MINOR) is NULL in every
    # published row.
    missing = [
        n for n in out.column_names if n not in cmp.key and n not in RESERVED and n not in have
    ]
    dropped = "".join(
        f", bool_or(({same}) AND t.{qi(n)} IS NULL AND i.{qi(n)} IS NOT NULL)" for n in cmp.added
    ) + "".join(f", bool_or(({same}) AND i.{qi(n)} IS NOT NULL)" for n in missing)
    enrichable = [*cmp.added, *missing]
    incoming = out.append_column("_row", pa.array(range(out.num_rows), pa.int64()))
    with registered(con, "_incoming", incoming):
        matched = con.execute(
            f"SELECT i._row, bool_or({same}){dropped} FROM _incoming AS i JOIN "
            f"(SELECT * FROM {_fq(c)} AS t WHERE {cmp.where}) AS t ON {cmp.on} "
            "GROUP BY i._row"
        ).fetchall()
    if not matched:
        return _Known(out)
    lost = [r for r in matched if r[1] and any(r[2:])]
    known = pa.array(sorted(r[0] for r in matched), pa.int64())
    keep = pc.invert(pc.is_in(pa.array(range(out.num_rows), pa.int64()), value_set=known))
    return _Known(
        new=out.filter(keep),
        skipped=sum(1 for r in matched if r[1]),
        conflicts=tuple(sorted(r[0] for r in matched if not r[1])),
        lost=len(lost),
        lost_columns=tuple(n for j, n in enumerate(enrichable) if any(r[2 + j] for r in lost)),
    )


def _as_text(alias: str, name: str, type_: pa.DataType) -> str:
    """SQL: the value as text. A double prints so that it reads back identical; an instant in UTC
    whatever the session's time zone (the publisher's is not pinned)."""
    col = f"{alias}.{quote_ident(name)}"
    if pa.types.is_timestamp(type_) and type_.tz is not None:
        return f"strftime({col} AT TIME ZONE 'UTC', '%Y-%m-%dT%H:%M:%S.%fZ')"
    return f"CAST({col} AS VARCHAR)"


def _conflict_sample(
    con, c: Contract, out: pa.Table, conflicts: Sequence[int], limit: int
) -> list[dict]:
    """The first `limit` conflicting rows of `out` against the published row they contradict:
    key, known_at, the published row's batch and, per column that makes the conflict (the rule of
    `_split_known`), the stored and the sent value as text. One entry per published row met."""
    have = _published_columns(con, c)
    if have is None or not conflicts or limit < 1:
        return []
    cmp = _comparison(con, c, out, have)
    columns = [*cmp.strict, *cmp.added]
    types = {f.name: f.type for f in out.schema}
    select = ["t.batch_id", *(_as_text("i", k, types[k]) for k in cmp.key)]
    for n in columns:
        select += [cmp.differs(n), _as_text("t", n, types[n]), _as_text("i", n, types[n])]
    rows = pa.array(conflicts[:limit], pa.int64())
    incoming = out.take(rows).append_column("_row", rows)
    with registered(con, "_incoming", incoming):
        found = con.execute(
            f"SELECT {', '.join(select)} FROM _incoming AS i JOIN "
            f"(SELECT * FROM {_fq(c)} AS t WHERE {cmp.where}) AS t ON {cmp.on} "
            f"ORDER BY i._row, t.batch_id LIMIT {int(limit)}"
        ).fetchall()
    sample = []
    for batch_id, *rest in found:
        key = dict(zip(cmp.key, rest, strict=False))
        known_at = key.pop("known_at")
        values = rest[len(cmp.key) :]
        changed = {
            n: {"stored": values[3 * j + 1], "sent": values[3 * j + 2]}
            for j, n in enumerate(columns)
            if values[3 * j]
        }
        sample.append(
            {"key": key, "known_at": known_at, "stored_batch_id": batch_id, "changed": changed}
        )
    return sample


def _ensure_table(con, c: Contract, sample: pa.Table) -> None:
    have = _published_columns(con, c)
    with registered(con, "_sample", sample):
        if have is None:
            con.execute(f"CREATE TABLE {_fq(c)} AS SELECT * FROM _sample LIMIT 0")
            if c.partition_by:
                cols = ", ".join(quote_ident(k) for k in c.partition_by)
                con.execute(f"ALTER TABLE {_fq(c)} SET PARTITIONED BY ({cols})")
            return
        types = {r[0]: r[1] for r in con.execute("DESCRIBE _sample").fetchall()}
        for name in sample.column_names:
            if name not in have:  # additive MINOR change
                con.execute(f"ALTER TABLE {_fq(c)} ADD COLUMN {quote_ident(name)} {types[name]}")


def _move(src: Path, root: Path, bucket: str, table: str, name: str, run_id: str) -> Path:
    """Move a batch directory; never overwrite an existing one (audit copies are kept)."""
    dest = root / bucket / table / name
    if dest.exists():
        dest = dest.with_name(f"{name}-{run_id}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), dest)
    return dest


def _table_dirs(landing: Path) -> list[Path]:
    """Landing table directories: landing/<table>, outside _buckets and dot dirs."""
    if not landing.exists():
        return []
    return [
        t for t in sorted(landing.iterdir()) if t.is_dir() and not t.name.startswith(("_", "."))
    ]


def _batch_dirs(table: Path) -> list[Path]:
    return [p for p in sorted(table.iterdir()) if p.is_dir() and not p.name.startswith(".tmp-")]


def _pending(landing: Path, tables: Collection[str] | None = None) -> list[Path]:
    """Every candidate batch dir: landing/<table>/<name> outside _buckets and .tmp dirs.

    `tables` (landing directory names) restricts the scan to those tables; None scans all."""
    out: list[Path] = []
    for table in _table_dirs(landing):
        if tables is None or table.name in tables:
            out += _batch_dirs(table)
    return out


def _left_pending(landing: Path, tables: Collection[str] | None) -> dict[str, int]:
    """Batches per landing table that `tables` leaves out (same rules as _pending)."""
    if tables is None:
        return {}
    left = {t.name: len(_batch_dirs(t)) for t in _table_dirs(landing) if t.name not in tables}
    return {name: n for name, n in left.items() if n}


def _contract_name(table: str) -> str:
    """Contract name of a landing directory: `entity_observations_v2` → `entity_observations`."""
    m = re.fullmatch(r"(.+)_v[0-9]+", table)
    return m.group(1) if m else table


def _read_manifest(path: Path) -> dict | None:
    try:
        m = json.loads((path / MANIFEST).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict) or any(k not in m for k in MANIFEST_KEYS):
        return None
    strings = (
        "batch_id",
        "contract",
        "contract_version",
        "contract_fingerprint",
        "producer",
        "run_id",
        "content_sha256",
        "written_at",
    )
    if any(not isinstance(m[k], str) for k in strings) or not isinstance(m["files"], dict):
        return None
    if isinstance(m["rows"], bool) or not isinstance(m["rows"], int):
        return None
    return m


def publish_pending(
    cfg: StoreConfig,
    *,
    run_id: str | None = None,
    resolving_schemes: tuple[str, ...] | None = None,
    single_valued_schemes: tuple[str, ...] | None = None,
    contracts: dict[tuple[str, int], Contract] | None = None,
    now: datetime | None = None,
    tables: Collection[str] | None = None,
) -> PublishReport:
    """Publish the batches pending under landing/.

    `tables` are landing directory names (contract table names with major, e.g. `prices_v1`);
    None publishes every table. Batches of the other tables stay untouched and are counted in
    `left_pending`. A name matching no contract's landing name is fatal before connecting.
    """
    rep = PublishReport(
        run_id=run_id or uuid.uuid4().hex,
        started_at=datetime.now(UTC).isoformat(),
        dropped_enrichments_degrade=cfg.dropped_enrichments_degrade,
    )
    cfg.landing.mkdir(parents=True, exist_ok=True)
    lock = open(cfg.landing / LOCK, "w")  # noqa: SIM115 — held for the whole run
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            rep.fatal = "another publisher is running on this landing zone"
            return _finish(cfg, rep)
        try:
            if contracts is None:
                contracts = discover_contracts()
            for c in contracts.values():
                validate_contract(c)
            if tables is not None:
                known = {c.table_name for c in contracts.values()}
                unknown = sorted(set(tables) - known)
                if unknown:
                    rep.fatal = f"unknown table(s) in tables: {', '.join(unknown)}"
                    return _finish(cfg, rep)
            con = connect(cfg, read_only=False)
        except Exception as exc:  # noqa: BLE001 — any failure here is fatal and must be reported
            rep.fatal = f"{type(exc).__name__}: {exc}"
            return _finish(cfg, rep)
        try:
            run = _Run(
                cfg,
                con,
                contracts,
                rep,
                cfg.resolving_schemes if resolving_schemes is None else resolving_schemes,
                cfg.single_valued_schemes
                if single_valued_schemes is None
                else single_valued_schemes,
                now,
                tables,
            )
            run.all()
            rep.left_pending = _left_pending(cfg.landing, tables)
        except Exception as exc:  # noqa: BLE001 — doctrine: a crash becomes a fatal run report
            rep.fatal = f"{type(exc).__name__}: {exc}"
        finally:
            con.close()
        return _finish(cfg, rep)
    finally:
        lock.close()


class _Run:
    def __init__(
        self, cfg, con, contracts, rep, resolving_schemes, single_valued_schemes, now, tables=None
    ):
        self.tables = tables
        self.cfg, self.con, self.contracts, self.rep = cfg, con, contracts, rep
        self.resolving, self.single_valued, self.now = resolving_schemes, single_valued_schemes, now
        self.links = load_links(con)
        self.identity = {c.name for c in contracts.values() if c.resolves_entities}
        # declarations are published before the facts that need them (like identity batches)
        self.first = self.identity | {SOURCES.name}
        # Set once an identity batch fails on infrastructure, or is left pending because no
        # installed package declares its major: the entities it carried are unknown for the rest
        # of the run, so an unresolved fact batch is deferred, not quarantined.
        self.identity_failed = False
        # Same for a sources batch: the declarations it carried are unknown for the rest of the run.
        self.sources_failed = False

    def all(self) -> None:
        batches = []
        for path in _pending(self.cfg.landing, self.tables):
            if not BATCH_ID_RE.fullmatch(path.name):
                self.quarantine(path, None, ["bad_batch_dir_name"])
                continue
            m = _read_manifest(path)
            if m is None:
                self.quarantine(path, None, ["manifest_invalid"])
                continue
            first = 0 if m["contract"] in self.first else 1  # entities, sources before their users
            batches.append((first, str(m["written_at"]), path, m))
        for _, _, path, m in sorted(batches, key=lambda b: b[:2] + (b[2].name,)):
            try:
                self.one(path, m)
            except RollbackFailed:
                raise  # the transaction may still be open: the run stops (fatal)
            except Exception as exc:  # noqa: BLE001 — a bad batch never stops the others
                # Infrastructure (duckdb.Error) or anything else raised while auditing or
                # publishing this batch, before or inside its transaction (rolled back): report,
                # leave it in landing/, go on. A deterministic error recurs on every run until
                # the batch is removed by hand.
                self.rep.errors.append(
                    {"batch_id": path.name, "error": f"{type(exc).__name__}: {exc}"}
                )
                if m["contract"] in self.identity:
                    self.identity_failed = True
                if m["contract"] == SOURCES.name:
                    self.sources_failed = True

    def _identity_left_out(self) -> bool:
        """True when `tables` leaves out a landing table of an identity contract that holds a batch
        (same counting rules as left_pending). Matched by contract name, any major, so a major no
        installed package declares counts too. Read at check time: a batch landed during the run
        counts."""
        if self.tables is None:
            return False
        left = _left_pending(self.cfg.landing, self.tables)
        return any(_contract_name(table) in self.identity for table in left)

    def _declared_sources(self) -> set[str]:
        """source_code values of the published sources table (any vintage), read at check time
        so declarations committed earlier in this run count; empty before the first one."""
        if _published_columns(self.con, SOURCES) is None:
            return set()
        rows = self.con.execute(f"SELECT DISTINCT source_code FROM {_fq(SOURCES)}").fetchall()
        return {r[0] for r in rows}

    def quarantine(
        self,
        path: Path,
        m: dict | None,
        reasons: list[str],
        *,
        conflicts: dict | None = None,
        conflicts_error: str | None = None,
    ) -> None:
        try:
            # a batch moved back from quarantine may still hold the rows of its last refusal
            (path / CONFLICTS).unlink(missing_ok=True)
            if conflicts is not None:
                (path / CONFLICTS).write_text(json.dumps(conflicts, indent=2))
        except OSError as exc:  # a help to the operator, never the outcome
            conflicts_error = type(exc).__name__
        reason = {"reasons": reasons, "run_id": self.rep.run_id}
        if conflicts_error is not None:
            reason["conflicts_error"] = conflicts_error
        (path / REASON).write_text(json.dumps(reason))
        _move(path, self.cfg.landing, "_quarantine", path.parent.name, path.name, self.rep.run_id)
        self.rep.quarantined.append(
            {"batch_id": path.name, "contract": (m or {}).get("contract"), "reasons": reasons}
        )

    def quarantine_conflicts(self, path: Path, m: dict, c, out: pa.Table, known: _Known) -> None:
        """Refuse a batch that contradicts published rows, and show the first of them."""
        n, limit = len(known.conflicts), self.cfg.quarantine_sample_rows
        sample, error = None, None
        if limit:
            try:
                rows = _conflict_sample(self.con, c, out, known.conflicts, limit)
                sample = {
                    "run_id": self.rep.run_id,
                    "conflicts": n,
                    "shown": len(rows),
                    "rows": rows,
                }
            except Exception as exc:  # noqa: BLE001 — a help to the operator, never the outcome
                error = type(exc).__name__  # the type only: a message may quote a value
        self.quarantine(
            path, m, [f"conflicting_republish:{n}"], conflicts=sample, conflicts_error=error
        )

    def one(self, path: Path, m: dict) -> None:
        bid = path.name
        try:
            major = _semver(str(m["contract_version"]))[0]
        except ValueError:
            return self.quarantine(path, m, ["manifest_invalid"])
        c = self.contracts.get((m["contract"], major))
        if c is None:
            # A producer-owned contract whose package is not installed where the publisher runs
            # (e.g. the NAS stack before OPEN_DATA_STORE_EXTRA_PACKAGES lists it): the batch is
            # left in landing/ with an error, as for an undeclared source, never quarantined; a
            # later run with the package installed publishes it.
            if m["contract"] in self.identity:  # its entities stay unknown: defer their facts
                self.identity_failed = True
            self.rep.errors.append(
                {
                    "batch_id": bid,
                    "error": f"unknown_contract:{m['contract']}_v{major} (no installed package "
                    "declares it: install its producer package where the publisher runs, or move "
                    "the batch out of landing/ by hand if it is obsolete)",
                }
            )
            return None
        if c.fingerprint() != m["contract_fingerprint"] or c.version != m["contract_version"]:
            return self.quarantine(path, m, ["batch_written_with_other_contract_definition"])
        state = _approval_state(self.con, c)
        if state in ("not_approved", "fingerprint_mismatch"):
            return self.quarantine(path, m, [f"contract_{state}"])
        try:
            expected_sha = m["files"][DATA]["sha256"]
            if file_sha256(path / DATA) != expected_sha:
                return self.quarantine(path, m, ["manifest_mismatch:file_sha256"])
            raw = pq.read_table(path / DATA)
        except (OSError, KeyError, TypeError, pa.ArrowException):
            return self.quarantine(path, m, ["data_unreadable"])
        try:
            t = conform(
                c, raw, now=self.now, future_tolerance_s=self.cfg.known_at_future_tolerance_s
            )
        except BatchInvalid as exc:
            return self.quarantine(path, m, exc.reasons)
        rows_hash = content_hash(t)
        if batch_id_for(c, rows_hash) != bid or m["batch_id"] != bid:
            return self.quarantine(path, m, ["batch_id_mismatch"])
        if m["rows"] != t.num_rows or m["content_sha256"] != rows_hash:
            return self.quarantine(path, m, ["manifest_mismatch:rows_or_content"])
        if self.con.execute(
            "SELECT count(*) FROM lake.ref.batches WHERE batch_id = ?", [bid]
        ).fetchall()[0][0]:
            self.rep.skipped_duplicates.append(bid)
            _move(path, self.cfg.landing, "_duplicates", path.parent.name, bid, self.rep.run_id)
            return None
        if c.requires_declared_source:
            undeclared = sorted(set(t["source_code"].to_pylist()) - self._declared_sources())
            if undeclared:
                # Never quarantined: left pending, a later run publishes it once its codes are
                # declared (stores upgraded from 0.2.0 hold market batches of undeclared codes).
                error = f"undeclared_source:{undeclared}"
                if self.sources_failed:
                    error = f"{SOURCES_DEFERRED}; {error}"
                self.rep.errors.append({"batch_id": bid, "error": error})
                return None
        new_links: list[tuple] = []
        if c.resolves_entities:
            try:
                eids, new_links = resolve_observations(
                    t, self.links, self.resolving, self.single_valued
                )
            except EntityConflict as exc:
                return self.quarantine(path, m, [f"entity_conflict:{exc}"])
            except UnresolvableSubject as exc:
                return self.quarantine(path, m, [f"subject_not_resolvable:{exc}"])
        elif c.entity_column_pair:
            eids, missing = resolve_facts(t, c.entity_column_pair, self.links)
            if missing and self.identity_failed:  # its entities may be in the failed batch
                self.rep.errors.append({"batch_id": bid, "error": DEFERRED})
                return None  # left pending: the rerun audits it again
            if missing and self._identity_left_out():  # or in one this run does not publish
                self.rep.errors.append(
                    {"batch_id": bid, "error": f"{IDENTITY_PENDING}; unknown_entity:{missing}"}
                )
                return None
            if missing:
                return self.quarantine(path, m, [f"unknown_entity:{missing}"])
        else:
            eids = [None] * t.num_rows
        out = t.add_column(0, "entity_id", pa.array(eids, pa.string()))
        out = out.append_column("batch_id", pa.array([bid] * t.num_rows, pa.string()))
        known = _split_known(self.con, c, out)
        if known.conflicts:
            return self.quarantine_conflicts(path, m, c, out, known)
        new, skipped = known.new, known.skipped
        self.commit(c, m, bid, new, new_links, state, rows_hash, skipped)
        for eid, scheme, value, _, _ in new_links:
            self.links[(scheme, value)] = eid
        # Committed: report it as published before the move, so a failed move cannot hide it.
        self.rep.skipped_rows += skipped
        if known.lost:
            self.rep.dropped_enrichments.append(
                {
                    "batch_id": bid,
                    "contract": c.table_name,
                    "rows": known.lost,
                    "columns": list(known.lost_columns),
                }
            )
        self.rep.published.append(
            {
                "batch_id": bid,
                "contract": c.table_name,
                "rows": new.num_rows,
                "rows_skipped": skipped,
            }
        )
        try:
            (path / CONFLICTS).unlink(missing_ok=True)  # of an earlier refusal, moved back
            _move(path, self.cfg.landing, "_published", path.parent.name, bid, self.rep.run_id)
        except OSError as exc:
            # Not a batch failure (its rows are in the lake): the next run files it under
            # _duplicates/; move it to _published/ by hand to keep the audit copy in its place.
            self.rep.errors.append(
                {
                    "batch_id": bid,
                    "error": f"{PUBLISHED_MOVE_FAILED}: {type(exc).__name__}: {exc}",
                }
            )
        return None

    def commit(self, c, m, bid, out, new_links, state, rows_hash, skipped) -> None:
        """One DuckLake transaction: new rows (if any), links, attributes, ledger row.

        A batch whose rows are all already published inserts nothing into the fact table:
        the transaction carries only its ref.batches row (audit trail of every producer run).
        """
        con = self.con
        con.execute("BEGIN")
        try:
            if out.num_rows:
                _ensure_table(con, c, out)
                cols = ", ".join(quote_ident(n) for n in out.column_names)
                with registered(con, "_batch", out):
                    con.execute(f"INSERT INTO {_fq(c)} ({cols}) SELECT {cols} FROM _batch")
            if new_links:
                con.executemany(
                    "INSERT INTO lake.ref.entity_identifiers VALUES (?, ?, ?, ?, ?, ?)",
                    [(*lk, bid) for lk in new_links],
                )
            if c.resolves_entities and out.num_rows:
                rebuild_attributes(con, set(out["entity_id"].to_pylist()), _fq(c))
            if state == "auto_minor":
                con.execute(
                    "INSERT INTO lake.ref.contracts VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        c.name,
                        c.major,
                        c.version,
                        c.fingerprint(),
                        json.dumps(_definition(c)),
                        "auto-minor",
                        datetime.now(UTC),
                    ],
                )
            con.execute(
                "INSERT INTO lake.ref.batches (batch_id, contract, major, version, producer, "
                "run_id, rows, content_sha256, published_at, rows_skipped) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    bid,
                    c.name,
                    c.major,
                    c.version,
                    m["producer"],
                    m["run_id"],
                    out.num_rows,
                    rows_hash,
                    datetime.now(UTC),
                    skipped,
                ],
            )
            con.execute(
                "CALL lake.set_commit_message('open-data-store publisher', ?, extra_info => ?)",
                [
                    f"publish {c.table_name} {bid}",
                    json.dumps({"batch_id": bid, "run_id": self.rep.run_id}),
                ],
            )
            con.execute("COMMIT")
        except BaseException as exc:
            try:
                con.execute("ROLLBACK")
            except duckdb.Error as rb:
                if _nothing_to_roll_back(rb):
                    # A failed COMMIT (a commit conflict, the commonest case) already ended the
                    # transaction: the connection is clean and the original error is per batch.
                    raise exc from None
                if not isinstance(exc, Exception):
                    raise exc from rb  # an interrupt stays an interrupt
                # The transaction may still be open: not a per-batch error, the run must stop.
                raise RollbackFailed(
                    f"ROLLBACK failed after {type(exc).__name__}: {exc} (batch {bid}): "
                    f"{type(rb).__name__}: {rb}"
                ) from exc
            raise


def _nothing_to_roll_back(exc: duckdb.Error) -> bool:
    """ROLLBACK refused because no transaction is open (DuckDB ends it when COMMIT fails)."""
    return isinstance(exc, duckdb.TransactionException) and "no transaction is active" in str(exc)


def _finish(cfg: StoreConfig, rep: PublishReport) -> PublishReport:
    rep.finished_at = datetime.now(UTC).isoformat()
    # Defensive: error texts come from arbitrary exceptions; a catalogue password in one of them
    # must reach neither the report file nor the CLI output, which prints this same report.
    if rep.fatal:
        rep.fatal = redact_secrets(rep.fatal)
    for e in rep.errors:
        if isinstance(e.get("error"), str):
            e["error"] = redact_secrets(e["error"])
    out = cfg.data_root / "reports" / "publisher"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{rep.started_at[:19].replace(':', '')}-{rep.run_id}.json").write_text(rep.to_json())
    return rep
