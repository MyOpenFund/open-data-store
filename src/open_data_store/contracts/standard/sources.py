"""Standard contract for the source registry: one declaration per data source.

A declaration is descriptive (licence terms, origin); it never gates reads or writes. The latest
declaration of a code wins, so a source's terms are revised by publishing a newer row. valid_date
is the date of the declaration's known_at. The licence flags are nullable: null means "not stated".
"""

import pyarrow as pa

from open_data_store.contracts.base import Column, Contract
from open_data_store.contracts.standard._common import BITEMPORAL_COLUMNS
from open_data_store.sources import ORIGINS

__all__ = ["SOURCES"]

# The declared terms are the owner's own; the registry itself carries no third-party data licence.
_LICENCE = "per-source; see the source registry"

SOURCES = Contract(
    name="sources",
    version="1.0.0",
    kind="fact",
    owner="open-data-store",
    licence=_LICENCE,
    doc=(
        "One row per declaration of a data source. source_code is the declared code; valid_date "
        "is the declaration's known_at date; the latest declaration of a code wins."
    ),
    columns=(
        Column("licence", pa.string(), nullable=False, doc="Licence terms, free text."),
        Column("terms_url", pa.string(), doc="Where the terms are published."),
        Column("attribution", pa.string(), doc="Attribution text the source asks for."),
        Column("redistribution", pa.bool_(), doc="Redistribution allowed; null: not stated."),
        Column("public_display", pa.bool_(), doc="Public display allowed; null: not stated."),
        Column("ml_training", pa.bool_(), doc="ML training allowed; null: not stated."),
        Column(
            "origin",
            pa.string(),
            nullable=False,
            allowed=ORIGINS,
            doc="How the declaration came in: adapter, file or operator.",
        ),
        *BITEMPORAL_COLUMNS,
    ),
    # validate_contract requires valid_date and source_code in every natural key.
    natural_key=("source_code", "valid_date"),
    entity_column_pair=None,
    partition_by=(),
    checks=("source_declaration",),
)
