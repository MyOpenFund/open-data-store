# Public API

The names consumers may import, at their current paths. Everything else is internal and may
change without notice. Changes are additive first: a name is deprecated before it is removed
within 0.x.

**Partial list.** This file starts with the names added in 0.5.0 (instrument profiles and
catalogues) and the store binding they extend. The full public surface of the package is still to
be declared; until then, the README's "Reader interface" and "Market data" sections describe what
is stable. `tests/test_public_api.py` imports every name listed here.

## Contracts (`open_data_store.contracts.standard.market`)

- `open_data_store.contracts.standard.market.INSTRUMENT_PROFILES` — one row per instrument and
  validity: type, legal form, asset class, exposure, issuer, index tracked, leverage, inception,
  status.
- `open_data_store.contracts.standard.market.CATALOG_MEMBERS` — one row per instrument in a curated
  catalogue (`catalog_code`), with the dates it was added and removed.
- `open_data_store.contracts.standard.market.INSTRUMENT_TYPES`
- `open_data_store.contracts.standard.market.LEGAL_FORMS`
- `open_data_store.contracts.standard.market.ASSET_CLASSES`
- `open_data_store.contracts.standard.market.PROFILE_STATUSES`
- `open_data_store.contracts.standard.market.INCEPTION_BASES`
- `open_data_store.contracts.standard.market.VOLUME_BASES` — values of `prices.volume_basis`
  (`prices` 1.1.0).
- `open_data_store.contracts.standard.market.MARKET_ID_SCHEMES` — gained `sec_series_id`,
  `sec_class_id`, `lei` (`instrument_identifiers` 1.1.0).

## Store binding (`open_data_store.market.store`)

- `open_data_store.market.store.MarketInputs` — gained `profiles` and `catalog_members` (read
  latest, empty defaults).
- `open_data_store.market.store.load_market_inputs`

## Recipes

- `open_data_store.market.catalog.catalog_intervals` — the universe of a catalogue at a date,
  `INTERVALS_SCHEMA` rows:

```python
catalog_intervals(catalog_members, profiles, prices_resolved, *, catalog_code, as_of,
                  exits=None, profile_precedence=())
```
