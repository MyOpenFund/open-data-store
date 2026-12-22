"""DuckLake connection shared by publisher (read-write) and reader (read-only)."""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import unquote

import duckdb

from open_data_store.config import StoreConfig

LAKE = "lake"
REF_DDL = (
    "CREATE SCHEMA IF NOT EXISTS lake.ref",
    "CREATE SCHEMA IF NOT EXISTS lake.facts",
    "CREATE SCHEMA IF NOT EXISTS lake.derived",
    """CREATE TABLE IF NOT EXISTS lake.ref.contracts (
        name VARCHAR, major INTEGER, version VARCHAR, fingerprint VARCHAR,
        definition_json VARCHAR, approved_by VARCHAR, approved_at TIMESTAMPTZ)""",
    """CREATE TABLE IF NOT EXISTS lake.ref.batches (
        batch_id VARCHAR, contract VARCHAR, major INTEGER, version VARCHAR, producer VARCHAR,
        run_id VARCHAR, rows BIGINT, content_sha256 VARCHAR, published_at TIMESTAMPTZ)""",
    # Additive ledger column (chantier 8): rows the audit found already published. Added by
    # ALTER, never in the CREATE, so new and migrated catalogues share one column order; a
    # no-op ALTER commits no snapshot.
    "ALTER TABLE lake.ref.batches ADD COLUMN IF NOT EXISTS rows_skipped BIGINT",
    """CREATE TABLE IF NOT EXISTS lake.ref.entity_identifiers (
        entity_id VARCHAR, scheme VARCHAR, value VARCHAR, source_code VARCHAR,
        first_known_at TIMESTAMPTZ, batch_id VARCHAR)""",
    """CREATE TABLE IF NOT EXISTS lake.ref.entity_attributes (
        entity_id VARCHAR, name VARCHAR, country VARCHAR, valid_from DATE, valid_to DATE,
        known_at TIMESTAMPTZ, source_code VARCHAR, batch_id VARCHAR)""",
)


def quote_ident(name: str) -> str:
    """One identifier (schema, table, column, view) as DuckDB SQL: always double-quoted, an
    embedded double quote doubled. Every name taken from a contract, the catalogue or a caller
    reaches SQL text through it; only the library's own constants stay raw (the attach alias
    LAKE, the ref schema's tables and columns in REF_DDL, internal registrations like _batch).

    Contract names already pass NAME_RE, which still admits SQL keywords (`order`, `group`);
    names read back from a catalogue were never checked. Quoting makes any string name exactly
    that identifier and nothing else, so it can neither break the statement nor inject into it.
    Quoting does not change what is stored: DuckDB matches identifiers case-insensitively
    whether quoted or not, and the names here are lowercase.
    """
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError(f"not an identifier: {name!r}")
    return '"' + name.replace('"', '""') + '"'


def qualified(*parts: str) -> str:
    """A dotted name, every part quoted: qualified("lake", "facts", "t") -> "lake"."facts"."t"."""
    return ".".join(quote_ident(p) for p in parts)


# libpq key/value `password=...` / `sslpassword=...`: a single-quoted value (backslash escapes),
# else everything up to the next unescaped libpq whitespace (space, \t, \n, \r, \f, \v only: an
# NBSP or U+3000 does not end a libpq value), quotes included (over-redacting is fine, a partial
# leak is not). And the `postgres[ql]://user:password@host` URI form, user possibly empty,
# up to the last `@` before whitespace; other URLs are left alone.
_PASSWORD_KV = re.compile(
    r"(\b(?:ssl)?password[ \t\n\r\f\v]*=[ \t\n\r\f\v]*)"
    r"""('(?:[^'\\]|\\.)*'|(?:\\.|[^ \t\n\r\f\v\\])+)""",
    re.IGNORECASE,
)
_PASSWORD_URI = re.compile(r"(\bpostgres(?:ql)?://[^:/@\s\"']*:)\S*@", re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """`text` with every catalogue password replaced by `***`. DuckDB echoes the whole ATTACH
    string in its errors, so any error text that may reach a log or a report goes through it."""
    return _PASSWORD_URI.sub(r"\1***@", _PASSWORD_KV.sub(r"\1***", text))


# Second layer, where the catalogue string is known. libpq re-parses it and echoes fragments
# ("could not translate host name ...", "invalid integer value ... for option port") that no
# regex over the error text can recognise, so the secret values themselves are removed, together
# with every fragment of them libpq may cut at a separator.
_SECRET_KEY = re.compile(r"\b(?:ssl)?password\s*=\s*", re.IGNORECASE)
_URI_START = re.compile(r"\bpostgres(?:ql)?://", re.IGNORECASE)
_FRAGMENT_SPLIT = re.compile(r"""[@/:"'\\\s]+""")
MIN_SECRET_LEN = 3  # a shorter secret or fragment cannot be removed without mangling the text


_LIBPQ_SPACE = " \t\n\r\f\v"  # isspace() in libpq's C locale; Python's str.isspace() is wider
# libpq connection keywords (PostgreSQL 16, PQconninfoOptions; case-sensitive). An unknown one
# fails the parse and libpq echoes it ("invalid connection option "word"").
_LIBPQ_KEYWORDS = (
    "application_name channel_binding client_encoding connect_timeout dbname "
    "fallback_application_name gssdelegation gssencmode gsslib host hostaddr keepalives "
    "keepalives_count keepalives_idle keepalives_interval krbsrvname load_balance_hosts options "
    "passfile password port replication require_auth requirepeer service ssl_max_protocol_version "
    "ssl_min_protocol_version sslcert sslcertmode sslcompression sslcrl sslcrldir sslkey sslmode "
    "sslpassword sslrootcert sslsni target_session_attrs tcp_user_timeout user"
).split()


def _foreign_char(c: str) -> bool:
    """Whitespace or a control/format character that libpq does not treat as whitespace."""
    return c not in _LIBPQ_SPACE and (c.isspace() or unicodedata.category(c) in ("Cc", "Cf"))


def _kv_value(rest: str) -> str:
    """The value at the start of `rest`, libpq style: single-quoted (to the end when
    unterminated) or bare up to unescaped libpq whitespace; backslash escapes kept as written."""
    quoted = rest.startswith("'")
    i = 1 if quoted else 0
    while i < len(rest):
        c = rest[i]
        if c == "\\":
            i += 2
            continue
        if (quoted and c == "'") or (not quoted and c in _LIBPQ_SPACE):
            break
        i += 1
    return rest[1 if quoted else 0 : i]


# What may follow a key/value password value: nothing, or libpq-whitespace-separated options
# `keyword=value` with a known libpq keyword (value single-quoted or bare). Anything else
# (`password=ab cd`, a tab, the SQL-doubled quote of `password='ab''cd'`, an unknown keyword
# `password=ab word=cd`) means libpq may end the value elsewhere than _kv_value does, or reject
# the next token, and echo it ("missing "=" after "cd"", "invalid connection option "word""), so
# the message is withheld. Known residual, accepted: a known option with a bad value
# (`port=abc`, `sslmode=xyz`) passes this check and libpq echoes that value; it is not part of
# the password.
_KV_TAIL = re.compile(
    r"(?:[ \t\n\r\f\v]+(?:"
    + "|".join(_LIBPQ_KEYWORDS)
    + r""")[ \t\n\r\f\v]*=[ \t\n\r\f\v]*(?:'(?:[^'\\]|\\.)*'|(?:\\.|[^ \t\n\r\f\v\\])+))*"""
    + r"[ \t\n\r\f\v]*\Z"
)


def _catalog_secrets(catalog: str) -> list[str] | None:
    """Password values and URI userinfo found in `catalog`; None when it mentions a password
    whose value cannot be extracted, whose end is uncertain (see _KV_TAIL; any whitespace or
    control character libpq does not split on), or one too short to remove safely."""
    secrets = []
    for m in _SECRET_KEY.finditer(catalog):
        if any(_foreign_char(c) for c in catalog[m.start() :]):
            return None
        rest = catalog[m.end() :]
        value = _kv_value(rest)
        end = len(value) + (2 if rest.startswith("'") else 0)
        if not _KV_TAIL.match(rest, min(end, len(rest))):
            return None
        secrets.append(value)
    if "password" in catalog.lower() and not any(secrets):
        return None
    for m in _URI_START.finditer(catalog):
        rest = re.split(r"\s", catalog[m.end() :], maxsplit=1)[0]
        at = rest.rfind("@")
        if at > 0:
            secrets.append(rest[:at])
    secrets += [unquote(x) for x in secrets if "%" in x]
    secrets = [x for x in secrets if x]
    if any(len(x) < MIN_SECRET_LEN for x in secrets):
        return None
    return secrets


def redact_catalog(text: str, catalog: str) -> str | None:
    """`text` without any secret of the catalogue string `catalog`, whole or in fragments, and
    with the generic redaction of `redact_secrets`. None when the secrets cannot be identified
    with confidence: the caller must then withhold the text."""
    secrets = _catalog_secrets(catalog)
    if secrets is None:
        return None
    parts = set(secrets)
    for x in secrets:
        parts.update(f for f in _FRAGMENT_SPLIT.split(x) if len(f) >= MIN_SECRET_LEN)
    for x in sorted(parts, key=len, reverse=True):
        text = text.replace(x, "***")
    return redact_secrets(text)


def redacted_errors(method):
    """Decorator for a method of an object whose `cfg` is a StoreConfig: a duckdb.Error it raises
    keeps its type, but its text goes through redact_catalog and is withheld when unsure. `connect`
    covers the attach only: DuckLake opens catalogue connections on demand after it, and one that
    fails (server restarted, network gone) echoes the whole connection string."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except duckdb.Error as exc:
            text = redact_catalog(str(exc), self.cfg.catalog)
            if text is None:
                text = f"{type(exc).__name__}; message withheld because it may contain credentials"
            failed = type(exc)(text)
        # Outside the except block, as in connect: the original error is not chained.
        raise failed

    return wrapper


def connect(cfg: StoreConfig, *, read_only: bool) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("INSTALL ducklake")
    con.execute("LOAD ducklake")
    data_path = cfg.lake_data.as_posix().replace("'", "''")
    opts = [f"DATA_PATH '{data_path}/'"]
    if read_only:
        # A reader may see the files under another path than the publisher did (a NAS
        # publisher, a reader on a mounted share). DuckLake records data files relative to its
        # data path, so a read-only session may point elsewhere; the catalogue keeps its own
        # path. A writer never overrides: a wrong data path must fail, not split the lake.
        opts += ["READ_ONLY", "OVERRIDE_DATA_PATH true"]
    else:
        cfg.lake_data.mkdir(parents=True, exist_ok=True)
        opts.append(f"DATA_INLINING_ROW_LIMIT {int(cfg.data_inlining_row_limit)}")
    catalog = cfg.catalog.replace("'", "''")
    failed: duckdb.Error | None = None
    try:
        con.execute(f"ATTACH 'ducklake:{catalog}' AS {LAKE} ({', '.join(opts)})")
    except duckdb.Error as exc:
        text = redact_catalog(str(exc), cfg.catalog)
        if text is None:
            text = (
                f"catalogue attach failed ({type(exc).__name__}); "
                "message withheld because it may contain credentials"
            )
        failed = type(exc)(text)
    if failed is not None:
        # Same exception type and text, password redacted. Raised outside the except block so the
        # original error, which echoes the password, is neither its __cause__ nor its __context__.
        con.close()
        raise failed
    if not read_only:
        for ddl in REF_DDL:
            con.execute(ddl)
    return con


@contextmanager
def registered(con: duckdb.DuckDBPyConnection, name: str, table: object) -> Iterator[None]:
    """Register `table` as the view `name` for the block, and unregister it after.

    When a statement of the block fails inside a transaction, DuckDB aborts the transaction and
    refuses every later call until ROLLBACK, `unregister` included ("Current transaction is
    aborted"). Unregistering in a plain `finally` would then replace the error that matters with
    that one in the run report. So: when the block raised, a failing unregister is dropped (the
    caller's ROLLBACK clears the view anyway) and the block's error propagates; when the block
    succeeded, a failing unregister raises as usual.
    On DuckDB 2.0 the caller's ROLLBACK drops the view with the aborted transaction, so a dropped
    unregister leaves nothing behind. Only if that ROLLBACK fails too does the connection keep the
    Arrow table, until the same name is registered again or the connection closes.
    """
    con.register(name, table)
    try:
        yield
    except BaseException:
        try:
            con.unregister(name)
        except duckdb.Error:
            pass
        raise
    con.unregister(name)
