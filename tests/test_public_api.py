"""docs/PUBLIC_API.md names only importable names, and the catalogue recipe keeps its signature."""

import importlib
import inspect
import re
from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "docs" / "PUBLIC_API.md"
NAME = re.compile(r"^- `(open_data_store(?:\.\w+)+)`", re.M)


def _names() -> list[str]:
    return NAME.findall(DOC.read_text(encoding="utf-8"))


def test_every_listed_name_imports():
    names = _names()
    assert names, "no name listed"
    for dotted in names:
        module, _, attr = dotted.rpartition(".")
        assert hasattr(importlib.import_module(module), attr), dotted


def test_chantier_6_names_listed():
    names = set(_names())
    assert {
        "open_data_store.contracts.standard.market.INSTRUMENT_PROFILES",
        "open_data_store.contracts.standard.market.CATALOG_MEMBERS",
        "open_data_store.market.catalog.catalog_intervals",
        "open_data_store.market.store.MarketInputs",
        "open_data_store.market.store.load_market_inputs",
    } <= names


def test_catalog_intervals_signature():
    from open_data_store.market.catalog import catalog_intervals

    params = inspect.signature(catalog_intervals).parameters
    assert list(params) == [
        "catalog_members",
        "profiles",
        "prices_resolved",
        "catalog_code",
        "as_of",
        "exits",
        "profile_precedence",
    ]
    assert all(params[p].kind is inspect.Parameter.KEYWORD_ONLY for p in list(params)[3:])
