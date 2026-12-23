"""Standard contracts for market data: prices, corporate actions, index snapshots, identifiers.

Prices attach to a provider series (source_code, source_symbol), not to an instrument; a dated
mapping in instrument_identifiers serves them per instrument. Only raw prices are stored: any
adjustment is a recipe over prices and corporate_actions.
"""

import pyarrow as pa

from open_data_store.contracts.base import Column, Contract
from open_data_store.contracts.standard._common import BITEMPORAL_COLUMNS

__all__ = [
    "ACTION_TYPES",
    "AMOUNT_BASES",
    "ASSET_CLASSES",
    "CALENDAR_EVENT_TYPES",
    "CALENDAR_STATUSES",
    "CATALOG_MEMBERS",
    "CORPORATE_ACTIONS",
    "FETCH_LOG",
    "FETCH_STATUSES",
    "INDEX_CALENDAR",
    "INDEX_CHANGES",
    "INDEX_CHANGE_KINDS",
    "INCEPTION_BASES",
    "INDEX_SNAPSHOTS",
    "INSTRUMENT_IDENTIFIERS",
    "INSTRUMENT_PROFILES",
    "INSTRUMENT_TYPES",
    "KNOWN_AT_BASES",
    "LEGAL_FORMS",
    "LINK_REASONS",
    "MARKET_CONTRACTS",
    "MARKET_ID_SCHEMES",
    "PER_SHARE_BASES",
    "PRICES",
    "PRICE_BASES",
    "PROFILE_STATUSES",
    "VENDOR_TOTAL_RETURN",
    "VOLUME_BASES",
]

PRICE_BASES = ("raw",)
# What a session's volume covers: the regular session, or Massive's 23-hour day (from 2026-12-07).
VOLUME_BASES = ("regular_session", "extended_23h")
KNOWN_AT_BASES = (
    "session_close",
    "fetch_time",
    "announce_date",
    "ex_date_assumed",
    "snapshot_date",
    "load_time",
    "effective_date",
)
ACTION_TYPES = (
    "cash_dividend_regular",
    "cash_dividend_special",
    "split",
    "stock_dividend",
    "spin_off",
    "return_of_capital",
    "rights",
)
AMOUNT_BASES = ("gross", "net")
PER_SHARE_BASES = ("old_share", "new_share")
# Own vocabulary: the shared ID_SCHEMES is not touched (it is part of every standard fingerprint).
MARKET_ID_SCHEMES = (
    "figi",
    "composite_figi",
    "share_class_figi",
    "isin",
    "cik",
    "ticker",
    "source_symbol",
    "export_member_id",
    "export_name",
    "successor_of",
    # 1.1.0 (MINOR, appended): fund identifiers for instrument profiles
    "sec_series_id",
    "sec_class_id",
    "lei",
)
FETCH_STATUSES = ("ok", "empty", "not_found", "partial", "error")
LINK_REASONS = ("successor", "venue_change", "manual")
CALENDAR_EVENT_TYPES = ("review", "rebalance")
CALENDAR_STATUSES = ("verified", "rule", "projected")
INSTRUMENT_TYPES = ("etf", "etn", "closed_end_fund", "common_stock", "adr", "other")
LEGAL_FORMS = ("open_end_fund", "uit", "grantor_trust", "commodity_pool", "other")
ASSET_CLASSES = ("equity", "fixed_income", "commodity", "currency", "real_estate", "multi_asset")
PROFILE_STATUSES = ("active", "closed", "merged", "no_daily_source")
INCEPTION_BASES = ("derived_first_price", "prospectus", "n_cen")
INDEX_CHANGE_KINDS = ("add", "remove")

_LICENCE = "per-source; see the source registry"
_CURRENCY_DOC = "ISO 4217, plus minor units as quoted: GBp, ZAc, ILA."

_SOURCE_SYMBOL = Column(
    "source_symbol",
    pa.string(),
    nullable=False,
    doc="The series' symbol at its source, as filed (opaque token for private sources).",
)
_KNOWN_AT_BASIS = Column(
    "known_at_basis",
    pa.string(),
    nullable=False,
    allowed=KNOWN_AT_BASES,
    doc="How known_at was derived (session close, fetch time, announce date, ...).",
)


def _contract(name, doc, columns, natural_key, checks=(), *, version="1.0.0", appended=()):
    return Contract(
        name=name,
        version=version,
        kind="fact",
        owner="open-data-store",
        licence=_LICENCE,
        doc=doc,
        # ``appended``: nullable columns a MINOR added, kept after the common ones (MINOR rule)
        columns=(*columns, _KNOWN_AT_BASIS, *BITEMPORAL_COLUMNS, *appended),
        natural_key=natural_key,
        entity_column_pair=None,
        partition_by=("source_code",),
        requires_declared_source=True,
        checks=checks,
    )


PRICES = _contract(
    "prices",
    "One row per provider series and session, raw (unadjusted) values as filed. valid_date is "
    "the session date. No adjusted value lives here.",
    (
        _SOURCE_SYMBOL,
        Column("open", pa.float64(), doc="Session open; null when the source has none."),
        Column("high", pa.float64(), doc="Session high; null when the source has none."),
        Column("low", pa.float64(), doc="Session low; null when the source has none."),
        Column("close", pa.float64(), nullable=False, doc="Session close, raw."),
        Column("volume", pa.int64(), doc="Shares traded; null when the source has none."),
        Column("currency", pa.string(), nullable=False, doc=_CURRENCY_DOC),
        Column(
            "price_basis",
            pa.string(),
            nullable=False,
            allowed=PRICE_BASES,
            doc="Only raw prices are stored.",
        ),
    ),
    ("source_code", "source_symbol", "valid_date"),
    version="1.2.0",
    appended=(
        Column(
            "volume_basis",
            pa.string(),
            allowed=VOLUME_BASES,
            doc="What volume covers: regular_session or extended_23h; null when unknown. "
            "Volumes of two bases do not compare: lag volume features at a basis change.",
        ),
        Column(
            "volume_exact",
            pa.float64(),
            doc="Shares traded as the source sent them, fractional shares kept (volume holds "
            "the producer's rounding of it); null when the producer does not give it. Finite "
            "and not negative (check volume_exact_range).",
        ),
    ),
    # 1.2.0 (MINOR): reads only the appended volume_exact and accepts NULL there
    checks=("volume_exact_range",),
)

CORPORATE_ACTIONS = _contract(
    "corporate_actions",
    "One row per corporate action on a provider series. valid_date is the ex-date.",
    (
        _SOURCE_SYMBOL,
        Column(
            "action_type",
            pa.string(),
            nullable=False,
            allowed=ACTION_TYPES,
            doc="Normalised action type; the source's own label is source_action_type.",
        ),
        Column(
            "action_seq",
            pa.int16(),
            nullable=False,
            doc="Discriminator for two actions of one type on one ex-date (0, 1, ...).",
        ),
        Column("source_action_type", pa.string(), doc="The action type verbatim at the source."),
        Column("announce_date", pa.date32(), doc="Date the action was announced, if known."),
        Column("record_date", pa.date32(), doc="Record date, if known."),
        Column("pay_date", pa.date32(), doc="Payment date, if known."),
        Column("amount", pa.float64(), doc="Cash amount per share; null for non-cash actions."),
        Column("currency", pa.string(), doc=_CURRENCY_DOC + " Null for non-cash actions."),
        Column(
            "amount_basis",
            pa.string(),
            allowed=AMOUNT_BASES,
            doc="Whether the amount is gross or net of withholding; null for non-cash actions.",
        ),
        Column(
            "per_share_basis",
            pa.string(),
            allowed=PER_SHARE_BASES,
            doc="Whether the amount is per old or per new share.",
        ),
        Column("ratio_old", pa.float64(), doc="Old shares in the ratio (split, stock dividend)."),
        Column("ratio_new", pa.float64(), doc="New shares in the ratio (split, stock dividend)."),
        Column("spinoff_symbol", pa.string(), doc="Symbol of the spun-off security."),
    ),
    ("source_code", "source_symbol", "valid_date", "action_type", "action_seq"),
)

VENDOR_TOTAL_RETURN = _contract(
    "vendor_total_return",
    "One row per provider series and session: the vendor's own total-return index. Control and "
    "fallback only; never mixed into prices.",
    (
        _SOURCE_SYMBOL,
        Column("tr_index", pa.float64(), nullable=False, doc="Vendor total-return index level."),
    ),
    ("source_code", "source_symbol", "valid_date"),
)

INDEX_SNAPSHOTS = _contract(
    "index_snapshots",
    "One row per index member and snapshot. valid_date is the snapshot date as filed.",
    (
        Column(
            "index_code", pa.string(), nullable=False, doc="Index code, as the source names it."
        ),
        _SOURCE_SYMBOL,
        Column("snapshot_size", pa.int32(), nullable=False, doc="Members in this snapshot."),
        Column("weight", pa.float64(), doc="Member weight; null when the source has none."),
        Column(
            "is_member",
            pa.bool_(),
            nullable=False,
            doc="True by default; false only for an explicit correction.",
        ),
    ),
    ("source_code", "index_code", "source_symbol", "valid_date"),
)

INSTRUMENT_IDENTIFIERS = _contract(
    "instrument_identifiers",
    "One row per identifier observation of an instrument. valid_date is the start of validity; "
    "a correction is a later known_at.",
    (
        Column(
            "instrument_id",
            pa.string(),
            nullable=False,
            doc="Opaque id minted by the mapping: 'mof:' + UUID4 hex.",
        ),
        Column(
            "id_scheme",
            pa.string(),
            nullable=False,
            allowed=MARKET_ID_SCHEMES,
            doc="Identifier kind; a vocabulary of its own, not the shared ID_SCHEMES.",
        ),
        Column(
            "id_value",
            pa.string(),
            nullable=False,
            doc="The identifier. For id_scheme source_symbol: '<source_code>:<symbol>', "
            "e.g. 'massive:AAPL'.",
        ),
        Column("valid_to", pa.date32(), doc="End of validity; null while open."),
        Column(
            "link_reason",
            pa.string(),
            allowed=LINK_REASONS,
            doc="Why the link exists, if not a plain observation.",
        ),
    ),
    ("source_code", "instrument_id", "id_scheme", "id_value", "valid_date"),
    version="1.1.0",
)

FETCH_LOG = _contract(
    "fetch_log",
    "One row per fetch of one provider series: the coverage ledger. valid_date is the fetch date.",
    (
        _SOURCE_SYMBOL,
        Column("fetch_id", pa.string(), nullable=False, doc="Identifier of the fetch run."),
        Column("requested_from", pa.date32(), doc="Start of the requested range; null when none."),
        Column("requested_to", pa.date32(), doc="End of the requested range; null when none."),
        Column("returned_from", pa.date32(), doc="Null when nothing was returned."),
        Column("returned_to", pa.date32(), doc="Null when nothing was returned."),
        Column(
            "status",
            pa.string(),
            nullable=False,
            allowed=FETCH_STATUSES,
            doc="Outcome of the fetch.",
        ),
        Column("row_count", pa.int64(), nullable=False, doc="Rows the source returned."),
        Column("archive_ref", pa.string(), doc="Reference to the raw archive of the response."),
    ),
    ("source_code", "source_symbol", "fetch_id", "valid_date"),
)

INDEX_CALENDAR = _contract(
    "index_calendar",
    "One row per index review or rebalance event. valid_date is the effective date.",
    (
        Column(
            "index_code", pa.string(), nullable=False, doc="Index code, as the source names it."
        ),
        Column(
            "event_type",
            pa.string(),
            nullable=False,
            allowed=CALENDAR_EVENT_TYPES,
            doc="Kind of event: review or rebalance.",
        ),
        Column(
            "last_old_session",
            pa.date32(),
            nullable=False,
            doc="Last session under the old composition.",
        ),
        Column("announce_date", pa.date32(), doc="Date the event was announced, if known."),
        Column(
            "status",
            pa.string(),
            nullable=False,
            allowed=CALENDAR_STATUSES,
            doc="How the event date is known: verified, derived from a rule, or projected.",
        ),
        Column("reference", pa.string(), doc="Reference to the evidence for the event."),
        Column(
            "is_active",
            pa.bool_(),
            nullable=False,
            doc="True for a current row; false retires a moved or cancelled event.",
        ),
    ),
    ("source_code", "index_code", "event_type", "valid_date"),
    checks=("calendar_session_order",),
)

INDEX_CHANGES = _contract(
    "index_changes",
    "One row per index constituent change. valid_date is the effective date.",
    (
        Column(
            "index_code", pa.string(), nullable=False, doc="Index code, as the source names it."
        ),
        Column(
            "snapshot_source_code",
            pa.string(),
            nullable=False,
            doc="The index_snapshots source the symbol belongs to.",
        ),
        _SOURCE_SYMBOL,
        Column(
            "change",
            pa.string(),
            nullable=False,
            allowed=INDEX_CHANGE_KINDS,
            doc="Whether the symbol is added to or removed from the index.",
        ),
        Column("reason", pa.string(), doc="Reason for the change, if stated."),
        Column("reference", pa.string(), doc="Reference to the evidence for the change."),
        Column(
            "evidence_source",
            pa.string(),
            nullable=False,
            doc="Where the change was evidenced.",
        ),
        Column(
            "is_active",
            pa.bool_(),
            nullable=False,
            doc="True for a current row; false retires a corrected or cancelled change.",
        ),
    ),
    (
        "source_code",
        "index_code",
        "snapshot_source_code",
        "source_symbol",
        "change",
        "valid_date",
    ),
)

_INSTRUMENT_ID = Column(
    "instrument_id",
    pa.string(),
    nullable=False,
    doc="Opaque instrument id ('mof:' + UUID4 hex), as in instrument_identifiers.",
)

INSTRUMENT_PROFILES = _contract(
    "instrument_profiles",
    "One row per instrument and validity: what the instrument is (type, legal form, asset "
    "class, exposure, issuer, index tracked, leverage, inception, status). valid_date is the start "
    "of validity; a later fact is a new row, a correction a later known_at. Read latest, like the "
    "identifier mappings: a profile describes the instrument, it does not date when it was known.",
    (
        _INSTRUMENT_ID,
        Column(
            "instrument_type",
            pa.string(),
            nullable=False,
            allowed=INSTRUMENT_TYPES,
            doc="What the instrument is.",
        ),
        Column("legal_form", pa.string(), allowed=LEGAL_FORMS, doc="Fund legal form, if a fund."),
        Column("asset_class", pa.string(), allowed=ASSET_CLASSES, doc="Main asset class."),
        Column(
            "exposure_group",
            pa.string(),
            doc="Groups equivalent instruments across issuers, e.g. 'us_large_cap_blend'.",
        ),
        Column(
            "region",
            pa.string(),
            doc="'us', 'global', 'developed_ex_us', 'emerging', 'europe', 'eurozone' or an "
            "ISO 3166 alpha-2 country.",
        ),
        Column("issuer_name", pa.string(), doc="Issuer or sponsor name."),
        Column("issuer_lei", pa.string(), doc="LEI of the fund or issuer, when known."),
        Column("benchmark_name", pa.string(), doc="Index tracked, as stated by its source."),
        Column("is_index_fund", pa.bool_(), doc="True for an index-tracking fund."),
        Column(
            "leverage_factor",
            pa.float64(),
            doc="1.0 for a plain product; -1, 2, -3 ... for inverse and leveraged ones.",
        ),
        Column("futures_based", pa.bool_(), doc="Exposure through futures (roll cost)."),
        Column("inception_date", pa.date32(), doc="Inception (see inception_basis)."),
        Column(
            "inception_basis",
            pa.string(),
            allowed=INCEPTION_BASES,
            doc="Where inception_date comes from.",
        ),
        Column(
            "status",
            pa.string(),
            nullable=False,
            allowed=PROFILE_STATUSES,
            doc="active, closed, merged, or no_daily_source (stored without a daily source).",
        ),
        Column("closed_date", pa.date32(), doc="Last session, when closed or merged."),
        Column("evidence", pa.string(), doc="What confirmed the row, e.g. 'n_cen:2026q2'."),
    ),
    ("source_code", "instrument_id", "valid_date"),
)

CATALOG_MEMBERS = _contract(
    "catalog_members",
    "One row per instrument in a curated catalogue (e.g. a benchmark ETF list). valid_date is "
    "the date the instrument was added to the catalogue, valid_to the date it was removed. A "
    "catalogue is an ex-post choice: it is read latest, and its universe recipe starts each member "
    "at its first priced session, not at valid_date.",
    (
        Column(
            "catalog_code", pa.string(), nullable=False, doc="The catalogue, e.g. 'mof_etf_v1'."
        ),
        _INSTRUMENT_ID,
        Column("valid_to", pa.date32(), doc="Date removed from the catalogue; null while in it."),
    ),
    ("source_code", "catalog_code", "instrument_id", "valid_date"),
)

MARKET_CONTRACTS = (
    PRICES,
    CORPORATE_ACTIONS,
    VENDOR_TOTAL_RETURN,
    INDEX_SNAPSHOTS,
    INSTRUMENT_IDENTIFIERS,
    FETCH_LOG,
    INDEX_CALENDAR,
    INDEX_CHANGES,
    INSTRUMENT_PROFILES,
    CATALOG_MEMBERS,
)
