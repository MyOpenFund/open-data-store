"""Store configuration. Nothing host-specific in code: everything comes from env or arguments."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ENV_DATA_ROOT = "OPEN_DATA_STORE_DATA_ROOT"
ENV_CATALOG = "OPEN_DATA_STORE_CATALOG"
ENV_INLINING = "OPEN_DATA_STORE_DATA_INLINING_ROW_LIMIT"
ENV_FUTURE_TOLERANCE = "OPEN_DATA_STORE_KNOWN_AT_FUTURE_TOLERANCE_S"
ENV_RESOLVING = "OPEN_DATA_STORE_RESOLVING_SCHEMES"
ENV_SINGLE_VALUED = "OPEN_DATA_STORE_SINGLE_VALUED_SCHEMES"
ENV_DROPPED_ENRICHMENTS_DEGRADE = "OPEN_DATA_STORE_DROPPED_ENRICHMENTS_DEGRADE"
ENV_QUARANTINE_SAMPLE_ROWS = "OPEN_DATA_STORE_QUARANTINE_SAMPLE_ROWS"

# Schemes trusted to merge identifiers into one entity (decision D3). Tickers are reused over
# time, so they are not in the default and never merge entities.
DEFAULT_RESOLVING_SCHEMES = ("cik", "lei", "isin", "figi", "cb_code", "national_id")
# Schemes an entity holds at most one value of (an issuer has several ISINs/FIGIs, one CIK/LEI).
DEFAULT_SINGLE_VALUED_SCHEMES = ("cik", "lei", "cb_code")


@dataclass(frozen=True)
class StoreConfig:
    """Where the store lives.

    data_root: holds landing/ (producer batches) and lake/ (DuckLake Parquet files).
    catalog: a DuckLake catalogue spec without the "ducklake:" prefix, e.g.
        "postgres:dbname=lake_catalog host=... user=..." or a file path "/x/meta.ducklake".
        A file catalogue admits one process at a time (no reader while the publisher runs): use it
        for tests and single-user local work only; production uses Postgres.
    data_inlining_row_limit: DuckLake inlines small inserts into the catalogue; 0 forces Parquet
        so every published batch is a file under data_root (auditable, portable).
    known_at_future_tolerance_s: clock-skew tolerance when rejecting known_at in the future.
    resolving_schemes / single_valued_schemes: entity-resolution policy, see the defaults above.
    dropped_enrichments_degrade: when a re-emitted row fills a MINOR-added column that the
        published row holds as NULL, the value is not written (it needs a later known_at) and the
        run report lists it under `dropped_enrichments`. False (default): reported only, the exit
        code is unchanged, so a nightly full-history re-emission is not degraded. True: such a run
        exits 3 (degraded).
    quarantine_sample_rows: how many entries (a sent row against a published one)
        of a `conflicting_republish` batch are written, with the
        stored and the sent values, to `conflicts.json` in its quarantine directory (private like
        the batch itself; the run report never holds them). 0 writes no file.
    """

    data_root: Path
    # Out of repr: a Postgres catalogue string may hold the password.
    catalog: str = field(repr=False)
    data_inlining_row_limit: int = 0
    known_at_future_tolerance_s: int = 300
    resolving_schemes: tuple[str, ...] = DEFAULT_RESOLVING_SCHEMES
    single_valued_schemes: tuple[str, ...] = DEFAULT_SINGLE_VALUED_SCHEMES
    dropped_enrichments_degrade: bool = False
    quarantine_sample_rows: int = 20

    def __post_init__(self) -> None:
        if self.quarantine_sample_rows < 0:
            raise ValueError("quarantine_sample_rows must be 0 or more")

    @property
    def landing(self) -> Path:
        return self.data_root / "landing"

    @property
    def lake_data(self) -> Path:
        return self.data_root / "lake"

    @classmethod
    def from_env(cls) -> StoreConfig:
        missing = [k for k in (ENV_DATA_ROOT, ENV_CATALOG) if not os.environ.get(k)]
        if missing:
            raise RuntimeError(f"missing environment variables: {', '.join(missing)}")
        return cls(
            data_root=Path(os.environ[ENV_DATA_ROOT]),
            catalog=os.environ[ENV_CATALOG],
            data_inlining_row_limit=_int(ENV_INLINING, 0),
            known_at_future_tolerance_s=_int(ENV_FUTURE_TOLERANCE, 300),
            resolving_schemes=_schemes(ENV_RESOLVING, DEFAULT_RESOLVING_SCHEMES),
            single_valued_schemes=_schemes(ENV_SINGLE_VALUED, DEFAULT_SINGLE_VALUED_SCHEMES),
            dropped_enrichments_degrade=_bool(ENV_DROPPED_ENRICHMENTS_DEGRADE, False),
            quarantine_sample_rows=_count(ENV_QUARANTINE_SAMPLE_ROWS, 20),
        )


def _int(var: str, default: int) -> int:
    raw = os.environ.get(var, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise RuntimeError(f"{var} must be an integer, got {raw!r}") from None


def _count(var: str, default: int) -> int:
    n = _int(var, default)
    if n < 0:
        raise RuntimeError(f"{var} must be 0 or more, got {n}")
    return n


def _bool(var: str, default: bool) -> bool:
    raw = os.environ.get(var, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes"):
        return True
    if raw in ("0", "false", "no"):
        return False
    raise RuntimeError(f"{var} must be 1/true/yes or 0/false/no, got {raw!r}")


def _schemes(var: str, default: tuple[str, ...]) -> tuple[str, ...]:
    from open_data_store.contracts.rules import ID_SCHEMES

    raw = os.environ.get(var, "").strip()
    if not raw:
        return default
    out = tuple(x.strip() for x in raw.split(",") if x.strip())
    unknown = sorted(set(out) - set(ID_SCHEMES))
    if not out or unknown:
        raise RuntimeError(
            f"{var}: unknown or empty schemes {unknown or raw!r}; known {ID_SCHEMES}"
        )
    return out
