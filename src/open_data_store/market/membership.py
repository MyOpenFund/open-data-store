"""Point-in-time index membership: who was in an index at date t, as known at t (spec §7.4).

``membership_intervals`` turns index snapshots into half-open instrument intervals
``[valid_from, valid_to)``. Snapshots are read as-of (``known_at <= as_of`` and
``valid_date <= as_of``); symbol mappings are read latest, as the per-input policy says.

Rules:

- A snapshot dated D (as filed, weekend allowed) is valid from D until the next snapshot date of
  the chosen series. A gap longer than ``staleness_days`` closes the interval at
  D + ``staleness_days``. The last snapshot stays open (``valid_to`` null) only while
  (UTC date of ``as_of`` - D) <= ``staleness_days``; otherwise it closes at D + ``staleness_days``.
- Source choice per snapshot date: the first source of ``precedence`` that has a snapshot that
  date (a source "has a snapshot" when it filed any row for the index that date, even rows with
  ``is_member = false``). Sources absent from a non-empty ``precedence`` are ignored. With an
  empty ``precedence``, more than one source for the index is ambiguous and raises.
- Members: rows with ``is_member = false`` are removed. A symbol maps to an instrument through
  ``instrument_identifiers`` rows with ``id_scheme = "source_symbol"`` and
  ``id_value = "<source_code>:<source_symbol>"`` covering D (``valid_date <= D`` and
  ``valid_to`` null or D < ``valid_to``), so a recycled symbol maps to different instruments on
  disjoint ranges. No covering row: the member is unresolved (``unresolved_members``), never in
  the intervals. Covering rows naming different instruments raise ``ValueError``.
- Only the chosen source of a date is resolved: when the preferred source's symbol is unmapped on
  a date, the instrument drops out for that date even if a lower-precedence source has it mapped,
  and the symbol appears in ``unresolved_members``. That is a universe hole the caller must check;
  symbols of a losing source are never reported.
- Several symbols of one snapshot mapping to one instrument count once. Adjacent intervals of one
  instrument from the same source are merged; a change of source splits the interval at the
  switch date (no gap), so each row keeps the source it came from.

Boundary dates (``calendar`` follows ``INDEX_CALENDAR``, ``changes`` follows ``INDEX_CHANGES``;
both are read latest, not as of: the latest vintage per natural key, whatever its ``known_at``):

- Calendar rows used: ``index_code`` of the call, ``event_type = "review"`` and ``is_active``
  (any ``status``). Change rows used: ``index_code`` of the call, ``snapshot_source_code`` = the
  source of the chosen snapshot the change is read against, and ``is_active``. ``valid_date`` is
  the effective date of both.
- For consecutive chosen snapshots P < D, each instrument in D only (an entry) or in P only (an
  exit) gets a boundary date b: its confirmed change of the matching kind (``add`` for an entry,
  ``remove`` for an exit) with effective date in (P, D]; the change's symbol maps to the
  instrument like a snapshot symbol, at D for an add (source of D) and at P for a remove (source
  of P). Several such changes (several symbols of one instrument): the earliest add, the latest
  remove. Otherwise the latest review effective date in (P, D]. Otherwise D, the strict rule.
- Exit: P's run ends at min(b, P + ``staleness_days``). Entry: D's run starts at b.
- A stale transition (D - P > ``staleness_days``) shifts nothing: entries start at D and exits
  end at min(D, P + ``staleness_days``), exactly the strict rule. A stale P is never extended,
  and nothing is valid in the hole [P + ``staleness_days``, D) of a stale transition.
- Members in both P and D are untouched, and a change of an instrument that does not make the
  matching transition in (P, D] is ignored. The first chosen snapshot has no P: no shift.
- Only valid time moves: D is still read as of ``as_of``, so before D is known nothing shifts.
- ``unresolved_members``: entries are not shifted (``first_seen`` stays the snapshot date);
  exits are: ``valid_to`` follows the exit rule for a symbol unresolved in P and not in D (same
  source and symbol). An unresolved symbol maps to no instrument, so no change row applies to
  it: b is the review, else D. Consequence: a symbol unresolved in P that resolves in D with a
  confirmed add dated E is counted both as mapped and as unmapped on [E, b). Conversely, a member
  that stays in the index but becomes unresolved between P and D (mapped in P, unmapped in D) is
  treated as an exit at b, while its unresolved row starts at D: on [b, D) it is in neither
  output, so coverage under-counts there (no such member in today's store).
- No calendar and no changes (or empty tables): the strict rules above, unchanged.

Precondition: ``asof`` selects per natural key (source, index, symbol, date), so a restated
snapshot that merely omits a symbol leaves the old row for that symbol visible. Ingestors must
emit an ``is_member = false`` row for every symbol a restatement removes.

``staleness_days`` defaults to ``DEFAULT_STALENESS_DAYS`` (45): a documented parameter, to be set
from measurements on real data (spec §11).
"""

from __future__ import annotations

import bisect
import operator
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import pyarrow as pa
import pyarrow.compute as pc

from open_data_store.contracts.standard.market import (
    INDEX_CALENDAR,
    INDEX_CHANGES,
    INDEX_SNAPSHOTS,
)
from open_data_store.market._mapping import Mappings, resolve, symbol_mappings, symbol_token
from open_data_store.market.asof import asof, latest

__all__ = [
    "DEFAULT_STALENESS_DAYS",
    "INTERVALS_SCHEMA",
    "UNRESOLVED_SCHEMA",
    "membership_intervals",
    "unresolved_members",
]

DEFAULT_STALENESS_DAYS = 45

INTERVALS_SCHEMA = pa.schema(
    [
        ("instrument_id", pa.string()),
        ("index_code", pa.string()),
        ("valid_from", pa.date32()),
        ("valid_to", pa.date32()),
        ("source_code", pa.string()),
    ]
)
UNRESOLVED_SCHEMA = pa.schema(
    [
        ("source_code", pa.string()),
        ("source_symbol", pa.string()),
        ("first_seen", pa.date32()),
        ("last_seen", pa.date32()),
        ("valid_to", pa.date32()),
    ]
)


@dataclass(frozen=True)
class _Snapshot:
    valid_date: date
    source_code: str
    instruments: frozenset[str]
    unresolved: frozenset[str]  # source symbols


def _validate(as_of: datetime, staleness_days: int, precedence: Sequence[str]) -> int:
    """Check the parameters; return ``staleness_days`` as a plain int."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be a timezone-aware datetime")
    if isinstance(staleness_days, bool):
        raise TypeError("staleness_days must be an integral number of days, not a bool")
    try:
        days = operator.index(staleness_days)
    except TypeError:
        raise TypeError(
            f"staleness_days must be an integral number of days, got {staleness_days!r}"
        ) from None
    if days <= 0:
        raise ValueError(f"staleness_days must be > 0, got {days}")
    if isinstance(precedence, str):
        raise TypeError("precedence must be a sequence of source codes, not a string")
    return days


def _chosen_snapshots(
    snapshots: pa.Table,
    identifiers: pa.Table,
    index_code: str,
    as_of: datetime,
    precedence: Sequence[str],
) -> list[_Snapshot]:
    visible = asof(snapshots, INDEX_SNAPSHOTS.natural_key, as_of)
    visible = visible.filter(pc.equal(visible["index_code"], index_code))
    cols = visible.select(["valid_date", "source_code", "source_symbol", "is_member"]).to_pydict()

    by_date: dict[date, dict[str, list[tuple[str, bool]]]] = defaultdict(lambda: defaultdict(list))
    for d, src, sym, member in zip(
        cols["valid_date"],
        cols["source_code"],
        cols["source_symbol"],
        cols["is_member"],
        strict=True,
    ):
        by_date[d][src].append((sym, member))

    sources = {src for per_source in by_date.values() for src in per_source}
    order = list(precedence)
    if not order:
        if len(sources) > 1:
            raise ValueError(
                f"index {index_code!r} has snapshots from several sources {sorted(sources)}; "
                "pass a source precedence"
            )
        order = sorted(sources)

    mappings = symbol_mappings(identifiers)
    chosen: list[_Snapshot] = []
    for d in sorted(by_date):
        src = next((s for s in order if s in by_date[d]), None)
        if src is None:
            continue
        instruments: set[str] = set()
        unresolved: set[str] = set()
        for sym, member in by_date[d][src]:
            if not member:
                continue
            instrument = resolve(mappings, symbol_token(src, sym), d)
            if instrument is None:
                unresolved.add(sym)
            else:
                instruments.add(instrument)
        chosen.append(_Snapshot(d, src, frozenset(instruments), frozenset(unresolved)))
    return chosen


def _snapshot_end(chosen: list[_Snapshot], i: int, cap: timedelta, as_of_date: date) -> date | None:
    """End (exclusive) of the validity of snapshot ``i``; None while open."""
    d = chosen[i].valid_date
    if i + 1 < len(chosen):
        return min(chosen[i + 1].valid_date, d + cap)
    return None if (as_of_date - d) <= cap else d + cap


@dataclass(frozen=True)
class _Boundaries:
    """Review effective dates and confirmed changes of one index, ready for lookups."""

    reviews: list[date]  # sorted
    # (snapshot_source_code, change) -> [(effective_date, source_symbol)] sorted
    changes: dict[tuple[str, str], list[tuple[date, str]]]
    mappings: Mappings | None  # built only when there are change rows

    def review(self, p: date, d: date) -> date | None:
        """Latest review effective date in (p, d]."""
        i = bisect.bisect_right(self.reviews, d)
        return self.reviews[i - 1] if i and self.reviews[i - 1] > p else None

    def changed(
        self, kind: str, source: str, at: date, p: date, d: date, wanted: frozenset[str]
    ) -> dict[str, date]:
        """Instrument -> boundary from changes of ``kind`` dated in (p, d], symbols of ``source``
        resolved at ``at``, for instruments in ``wanted``: earliest add, latest remove."""
        rows = self.changes.get((source, kind))
        if not rows or not wanted or self.mappings is None:
            return {}
        lo = bisect.bisect_right(rows, p, key=operator.itemgetter(0))
        hi = bisect.bisect_right(rows, d, key=operator.itemgetter(0))
        pick = min if kind == "add" else max
        out: dict[str, date] = {}
        for eff, sym in rows[lo:hi]:
            instrument = resolve(self.mappings, symbol_token(source, sym), at)
            if instrument in wanted:
                out[instrument] = pick(out[instrument], eff) if instrument in out else eff
        return out


def _boundaries(
    calendar: pa.Table | None,
    changes: pa.Table | None,
    identifiers: pa.Table,
    index_code: str,
) -> _Boundaries | None:
    """Usable calendar and change rows of ``index_code`` (latest vintage); None if none."""
    reviews: list[date] = []
    if calendar is not None and calendar.num_rows:
        cal = latest(calendar, INDEX_CALENDAR.natural_key)
        cols = cal.select(["index_code", "event_type", "is_active", "valid_date"]).to_pydict()
        reviews = sorted(
            {
                d
                for code, kind, active, d in zip(
                    cols["index_code"],
                    cols["event_type"],
                    cols["is_active"],
                    cols["valid_date"],
                    strict=True,
                )
                if code == index_code and kind == "review" and active
            }
        )
    by_key: dict[tuple[str, str], list[tuple[date, str]]] = defaultdict(list)
    if changes is not None and changes.num_rows:
        chg = latest(changes, INDEX_CHANGES.natural_key)
        names = ["index_code", "snapshot_source_code", "source_symbol", "change", "is_active"]
        cols = chg.select([*names, "valid_date"]).to_pydict()
        for code, src, sym, kind, active, d in zip(
            *(cols[n] for n in (*names, "valid_date")), strict=True
        ):
            if code == index_code and active:
                by_key[(src, kind)].append((d, sym))
    if not reviews and not by_key:
        return None
    for rows in by_key.values():
        rows.sort()
    mappings = symbol_mappings(identifiers) if by_key else None
    return _Boundaries(reviews, dict(by_key), mappings)


def _entries_exits(
    chosen: list[_Snapshot], bounds: _Boundaries | None, cap: timedelta
) -> tuple[list[dict[str, date]], list[dict[str, date]], list[date | None]]:
    """Per snapshot i: entry boundary of each instrument entering at i (from i - 1), exit
    boundary of each instrument leaving after i (to i + 1), and the review boundary of the
    transition i -> i + 1 (for unresolved symbols). Instruments absent take the strict rule.
    A stale transition (D - P > cap) shifts nothing: entries and exits keep the strict rule."""
    n = len(chosen)
    entries: list[dict[str, date]] = [{} for _ in range(n)]
    exits: list[dict[str, date]] = [{} for _ in range(n)]
    reviews: list[date | None] = [None] * n
    if bounds is None:
        return entries, exits, reviews
    for i in range(n - 1):
        prev, nxt = chosen[i], chosen[i + 1]
        p, d = prev.valid_date, nxt.valid_date
        if d - p > cap:
            continue  # stale transition: nothing shifts, exactly the strict rule
        review = bounds.review(p, d)
        reviews[i] = review
        entering = nxt.instruments - prev.instruments
        leaving = prev.instruments - nxt.instruments
        added = bounds.changed("add", nxt.source_code, d, p, d, entering)
        removed = bounds.changed("remove", prev.source_code, p, p, d, leaving)
        for instrument in entering:
            b = added.get(instrument, review)
            if b is not None:
                entries[i + 1][instrument] = b
        for instrument in leaving:
            b = removed.get(instrument, review)
            if b is not None:
                exits[i][instrument] = b
    return entries, exits, reviews


def membership_intervals(
    snapshots: pa.Table,
    identifiers: pa.Table,
    *,
    index_code: str,
    as_of: datetime,
    staleness_days: int = DEFAULT_STALENESS_DAYS,
    precedence: Sequence[str] = (),
    calendar: pa.Table | None = None,
    changes: pa.Table | None = None,
) -> pa.Table:
    """Half-open membership intervals of ``index_code`` as known at ``as_of`` (tz-aware).

    ``snapshots`` follows ``INDEX_SNAPSHOTS``, ``identifiers`` follows ``INSTRUMENT_IDENTIFIERS``.
    Returns ``INTERVALS_SCHEMA`` rows sorted by (instrument_id, valid_from); ``valid_to`` null
    means still a member at the last snapshot. See the module docstring for the rules.

    ``staleness_days`` accepts any integral value (``operator.index``) > 0. With several sources
    in ``precedence``, rows are not one per membership spell: a source switch splits a spell into
    contiguous rows. Coalesce contiguous rows of an instrument before deriving entries, exits or
    turnover.

    ``calendar`` (``INDEX_CALENDAR``) and ``changes`` (``INDEX_CHANGES``) date each entry and
    exit between two snapshots (module docstring, "Boundary dates"); None keeps the strict
    rules."""
    days = _validate(as_of, staleness_days, precedence)
    chosen = _chosen_snapshots(snapshots, identifiers, index_code, as_of, precedence)
    cap = timedelta(days=days)
    as_of_date = as_of.astimezone(UTC).date()
    bounds = _boundaries(calendar, changes, identifiers, index_code) if chosen else None
    entries, exits, _ = _entries_exits(chosen, bounds, cap)

    # instrument -> [(valid_from, valid_to, source_code)] in date order, merged on the fly.
    spans: dict[str, list[tuple[date, date | None, str]]] = defaultdict(list)
    for i, snap in enumerate(chosen):
        d = snap.valid_date
        end = _snapshot_end(chosen, i, cap, as_of_date)
        for instrument in snap.instruments:
            start = entries[i].get(instrument, d)
            stop = end
            if instrument in exits[i]:
                stop = min(exits[i][instrument], d + cap)
            runs = spans[instrument]
            if runs and runs[-1][1] == start and runs[-1][2] == snap.source_code:
                runs[-1] = (runs[-1][0], stop, snap.source_code)
            else:
                runs.append((start, stop, snap.source_code))

    rows = [
        (instrument, start, end, src)
        for instrument in sorted(spans)
        for start, end, src in spans[instrument]
    ]
    return pa.table(
        {
            "instrument_id": pa.array([r[0] for r in rows], pa.string()),
            "index_code": pa.array([index_code] * len(rows), pa.string()),
            "valid_from": pa.array([r[1] for r in rows], pa.date32()),
            "valid_to": pa.array([r[2] for r in rows], pa.date32()),
            "source_code": pa.array([r[3] for r in rows], pa.string()),
        },
        schema=INTERVALS_SCHEMA,
    )


def unresolved_members(
    snapshots: pa.Table,
    identifiers: pa.Table,
    *,
    index_code: str,
    as_of: datetime,
    staleness_days: int = DEFAULT_STALENESS_DAYS,
    precedence: Sequence[str] = (),
    calendar: pa.Table | None = None,
    changes: pa.Table | None = None,
) -> pa.Table:
    """Members of the chosen snapshots whose symbol maps to no instrument on the snapshot date.

    Same snapshot selection and parameters as ``membership_intervals``. Returns
    ``UNRESOLVED_SCHEMA`` rows sorted by (source_code, source_symbol): the first and last snapshot
    dates where the symbol was an unresolved member, and ``valid_to``, the end (exclusive) of the
    last one's validity under the interval rules (next snapshot date, capped at
    ``staleness_days``; null while open). ``coverage(..., unresolved=...)`` counts the symbol as
    an unmapped member on every session of ``[first_seen, valid_to)``.

    With ``calendar``, ``first_seen`` stays the snapshot date and ``valid_to`` follows the exit
    rule (module docstring, "Boundary dates"). ``changes`` is accepted so that both readers take
    the same arguments; an unresolved symbol maps to no instrument, so no change applies to it."""
    days = _validate(as_of, staleness_days, precedence)
    cap = timedelta(days=days)
    as_of_date = as_of.astimezone(UTC).date()
    chosen = _chosen_snapshots(snapshots, identifiers, index_code, as_of, precedence)
    bounds = _boundaries(calendar, None, identifiers, index_code) if chosen else None
    _, _, reviews = _entries_exits(chosen, bounds, cap)
    seen: dict[tuple[str, str], tuple[date, date, date | None]] = {}
    for i, snap in enumerate(chosen):
        end = _snapshot_end(chosen, i, cap, as_of_date)
        nxt = chosen[i + 1] if i + 1 < len(chosen) else None
        for sym in snap.unresolved:
            key = (snap.source_code, sym)
            stop = end
            leaves = nxt is not None and (nxt.source_code != key[0] or sym not in nxt.unresolved)
            if leaves and reviews[i] is not None:
                stop = min(reviews[i], snap.valid_date + cap)
            first = seen[key][0] if key in seen else snap.valid_date
            seen[key] = (first, snap.valid_date, stop)
    keys = sorted(seen)
    return pa.table(
        {
            "source_code": pa.array([k[0] for k in keys], pa.string()),
            "source_symbol": pa.array([k[1] for k in keys], pa.string()),
            "first_seen": pa.array([seen[k][0] for k in keys], pa.date32()),
            "last_seen": pa.array([seen[k][1] for k in keys], pa.date32()),
            "valid_to": pa.array([seen[k][2] for k in keys], pa.date32()),
        },
        schema=UNRESOLVED_SCHEMA,
    )
