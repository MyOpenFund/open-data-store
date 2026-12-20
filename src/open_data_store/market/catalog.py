"""Catalogue universe: the members of a curated catalogue at a date (market-data chantier 6).

A catalogue (``catalog_members``) is an **ex-post choice**: a benchmark ETF list chosen today. Its
universe recipe therefore follows two rules that differ from an index composition:

- **Read latest.** ``catalog_members`` and ``instrument_profiles`` are read latest (the latest
  ``known_at`` per natural key, whatever ``as_of``), like the identifier mappings. This is the
  documented selection bias of a curated catalogue, and the one exemption from the truncation
  test: only prices bound what an ``as_of`` read sees.
- **Entry at the first price.** A member starts at its first resolved session on or before
  ``as_of``, never earlier and never at the date it was added to the catalogue (``valid_date``
  only records that date). A member with no price yet is not in the universe.

A member ends only on evidence, at the earliest of:

- ``catalog_members.valid_to`` (removed from the catalogue);
- the day after ``closed_date`` of its profile, when its latest profile row (the latest
  ``valid_date``, read latest) has status ``closed`` or ``merged``; with profiles from several
  sources, ``profile_precedence`` picks the source;
- ``exits[instrument_id]``: an end date the caller holds from provider evidence (e.g. a delisting
  list), exclusive like ``valid_to``.

A member listed by several ``catalog_members`` rows (removed then re-added, or two sources)
gives one interval: open if any row is open, else ended at the latest ``valid_to``.

An end after ``as_of`` is not known yet: the interval stays open. Stale prices alone never end a
membership; a missing price is a coverage gap, for the caller to report.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta

import pyarrow as pa
import pyarrow.compute as pc

from open_data_store.contracts.standard.market import CATALOG_MEMBERS, INSTRUMENT_PROFILES
from open_data_store.market.asof import latest
from open_data_store.market.membership import INTERVALS_SCHEMA

__all__ = ["CLOSED_STATUSES", "catalog_intervals"]

CLOSED_STATUSES = ("closed", "merged")


def _first_sessions(prices_resolved: pa.Table, as_of_date: date) -> dict[str, date]:
    rows = prices_resolved.filter(pc.less_equal(prices_resolved["session_date"], as_of_date))
    if rows.num_rows == 0:
        return {}
    firsts = rows.group_by("instrument_id").aggregate([("session_date", "min")])
    return dict(
        zip(
            firsts["instrument_id"].to_pylist(),
            firsts["session_date_min"].to_pylist(),
            strict=True,
        )
    )


def _profile_ends(profiles: pa.Table, precedence: Sequence[str]) -> dict[str, date]:
    rows = latest(profiles, INSTRUMENT_PROFILES.natural_key)
    by_instrument: dict[str, dict[str, list[dict]]] = {}
    for r in rows.select(
        ["instrument_id", "source_code", "valid_date", "status", "closed_date"]
    ).to_pylist():
        by_instrument.setdefault(r["instrument_id"], {}).setdefault(r["source_code"], []).append(r)
    in_force: dict[str, dict] = {}
    for inst, sources in by_instrument.items():
        if precedence:
            chosen = next((src for src in precedence if src in sources), None)
            if chosen is None:
                continue
        elif len(sources) > 1:
            raise ValueError(
                f"profiles of {inst} come from several sources {sorted(sources)}: "
                "pass profile_precedence"
            )
        else:
            chosen = next(iter(sources))
        in_force[inst] = max(sources[chosen], key=lambda r: r["valid_date"])
    return {
        i: r["closed_date"] + timedelta(days=1)
        for i, r in in_force.items()
        if r["status"] in CLOSED_STATUSES and r["closed_date"] is not None
    }


def _precedence_check(precedence: Sequence[str]) -> Sequence[str]:
    if isinstance(precedence, str) or len(set(precedence)) != len(precedence):
        raise ValueError("profile_precedence must be a sequence of distinct source codes")
    return precedence


def catalog_intervals(
    catalog_members: pa.Table,
    profiles: pa.Table,
    prices_resolved: pa.Table,
    *,
    catalog_code: str,
    as_of: datetime,
    exits: Mapping[str, date] | None = None,
    profile_precedence: Sequence[str] = (),
) -> pa.Table:
    """Half-open membership intervals of ``catalog_code`` as known at ``as_of`` (tz-aware).

    ``catalog_members`` follows ``CATALOG_MEMBERS``, ``profiles`` follows
    ``INSTRUMENT_PROFILES`` (both read latest), ``prices_resolved`` follows
    ``RESOLVED_PRICES_SCHEMA`` (the caller resolves it as of ``as_of``). ``exits`` maps an
    instrument_id to an exclusive end date from provider evidence. ``profile_precedence`` orders
    profile sources (required when an instrument has profiles from several sources). Returns
    ``INTERVALS_SCHEMA`` rows, one per member (``index_code`` = ``catalog_code``, ``source_code``
    = its latest member row's), sorted by instrument_id; ``valid_to`` null means a member as known
    at ``as_of``. An unknown ``catalog_code`` gives an empty table. See the module docstring for
    the rules and the ex-post bias.

    The coverage recipe's gap heuristic reads a trailing price gap as ``delisted`` when no
    ``fetch_coverage`` is passed: a caller checking a catalogue must pass it, or must not read
    that label as an exit (a stale member stays a member here)."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be a timezone-aware datetime")
    as_of_date = as_of.astimezone(UTC).date()
    members = latest(catalog_members, CATALOG_MEMBERS.natural_key)
    members = members.filter(pc.equal(members["catalog_code"], catalog_code))
    if members.num_rows == 0:
        return INTERVALS_SCHEMA.empty_table()
    firsts = _first_sessions(prices_resolved, as_of_date)
    closures = _profile_ends(profiles, tuple(_precedence_check(profile_precedence)))
    exits = exits or {}
    grouped: dict[str, list[dict]] = {}
    for r in members.select(["instrument_id", "valid_date", "valid_to", "source_code"]).to_pylist():
        grouped.setdefault(r["instrument_id"], []).append(r)
    out = []
    for inst, rows in grouped.items():
        start = firsts.get(inst)
        if start is None:
            continue
        removed = (
            None if any(r["valid_to"] is None for r in rows) else max(r["valid_to"] for r in rows)
        )
        source = max(rows, key=lambda r: (r["valid_date"], r["source_code"]))["source_code"]
        ends = [e for e in (removed, closures.get(inst), exits.get(inst)) if e is not None]
        end = min(ends) if ends else None
        if end is not None and end > as_of_date:
            end = None  # not known at as_of
        if end is not None and end <= start:
            continue
        out.append(
            dict(
                instrument_id=inst,
                index_code=catalog_code,
                valid_from=start,
                valid_to=end,
                source_code=source,
            )
        )
    out.sort(key=lambda x: (x["instrument_id"], x["valid_from"]))
    return pa.Table.from_pylist(out, schema=INTERVALS_SCHEMA)
