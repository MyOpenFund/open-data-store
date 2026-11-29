# Changelog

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
