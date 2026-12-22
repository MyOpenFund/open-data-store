"""The catalogue password never reaches an error, a run report or the CLI output."""

import dataclasses
import inspect
import json
import os
import traceback

import duckdb
import pytest
from conftest import NOW, obs_rows
from test_publisher import land

from open_data_store.cli import main
from open_data_store.config import StoreConfig
from open_data_store.contracts.standard import ENTITY_OBSERVATIONS
from open_data_store.lake import connect, redact_catalog, redact_secrets
from open_data_store.publisher import approve_contract, publish_pending
from open_data_store.reader import Recipe, Store

SECRET = "S3CRETPW"


@pytest.fixture
def unreachable(tmp_path):
    # port 1 on localhost: nothing listens, the attach fails at once
    catalog = (
        f"postgres:dbname=lake host=127.0.0.1 port=1 user=u password={SECRET} connect_timeout=2"
    )
    return StoreConfig(data_root=tmp_path / "store", catalog=catalog)


def _chain(exc: BaseException) -> str:
    out, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        out.append(f"{type(exc).__name__}: {exc}")
        exc = exc.__cause__ or exc.__context__
    return "\n".join(out)


@pytest.mark.parametrize("read_only", [True, False])
def test_connect_error_does_not_carry_the_password(unreachable, read_only):
    with pytest.raises(duckdb.Error) as ei:
        connect(unreachable, read_only=read_only)
    text = _chain(ei.value)
    assert SECRET not in text
    assert "password=***" in text and "127.0.0.1" in text  # still a useful message


def test_store_open_error_does_not_carry_the_password(unreachable):
    with pytest.raises(duckdb.Error) as ei:
        Store(unreachable)
    assert SECRET not in _chain(ei.value)


def test_publish_report_and_cli_output_do_not_carry_the_password(unreachable, monkeypatch, capsys):
    rep = publish_pending(unreachable)
    assert rep.fatal and SECRET not in rep.fatal
    for f in (unreachable.data_root / "reports" / "publisher").glob("*.json"):
        assert SECRET not in f.read_text()
    monkeypatch.setenv("OPEN_DATA_STORE_DATA_ROOT", str(unreachable.data_root))
    monkeypatch.setenv("OPEN_DATA_STORE_CATALOG", unreachable.catalog)
    assert main(["publish"]) != 0
    out = capsys.readouterr()
    assert SECRET not in out.out and SECRET not in out.err
    assert json.loads(out.out)["fatal"]


@pytest.mark.parametrize(
    "text",
    [
        f"host=h password={SECRET} user=u",
        f"host=h PASSWORD = {SECRET}",
        f"host=h password='{SECRET} with space' user=u",
        f'at "dbname=x password={SECRET}": refused',
        f"postgresql://u:{SECRET}@h:5432/db",
        f"postgresql://:{SECRET}@h/db",  # empty user
        'at "host=h password=S3C"RETPW": refused',  # bare value holding a double quote
        "host=h password=S3C\\'RETPW user=u",  # bare value holding an escaped quote
        f"host=h sslpassword={SECRET} user=u",
        f"host=h password='{SECRET}",  # unterminated quote
    ],
)
def test_redact_secrets(text):
    out = redact_secrets(text)
    assert SECRET not in out and "RETPW" not in out


def test_redact_secrets_leaves_ordinary_urls_alone():
    url = "http://127.0.0.1:9000/bucket/file@v1"
    assert redact_secrets(url) == url


def test_redact_secrets_leaves_other_text_alone():
    assert redact_secrets("host=h user=u dbname=x") == "host=h user=u dbname=x"


def test_report_fatal_is_redacted_on_write(cfg, monkeypatch):
    """Defensive: whatever raised, a password in the fatal text never reaches the report file."""
    import open_data_store.publisher.publish as publish

    def boom(*a, **k):
        raise RuntimeError(f"failed at host=h password={SECRET}")

    monkeypatch.setattr(publish, "connect", boom)
    rep = publish_pending(cfg)
    assert rep.fatal and SECRET not in rep.fatal
    for f in (cfg.data_root / "reports" / "publisher").glob("*.json"):
        assert SECRET not in f.read_text()


# Second layer: libpq re-parses the catalogue string and echoes fragments of it ("could not
# translate host name", "invalid integer value ... for option port") that no regex over the
# error text can recognise as a password. connect redacts the known secret values instead.
@pytest.mark.parametrize(
    "catalog",
    [
        "dbname=x host=127.0.0.1 port=1 user=u password='S3C RETPW",  # unterminated, space
        "postgresql://u:S3C@RETPW@127.0.0.1:1/x",  # '@' inside the password
        "postgresql://u:S3C/RETPW@127.0.0.1:1/x",  # '/' inside the password
        "postgresql://a/b:S3CRETPW@127.0.0.1:1/x",  # '/' inside the user
        'postgresql://u"x:S3CRETPW@127.0.0.1:1/x',  # '"' inside the user
        "dbname=x host=127.0.0.1 port=1 user=u password='S3C\\\nRETPW'",  # backslash-newline
        "dbname=x host=127.0.0.1 port=1 user=u password=S3C%40RETPW",  # percent sign, bare
        "postgresql://u:S3C%40RETPW@127.0.0.1:1/x",  # percent-encoded in a URI
    ],
)
def test_connect_redacts_fragments_libpq_echoes(tmp_path, catalog):
    cfg = StoreConfig(data_root=tmp_path / "store", catalog=f"postgres:{catalog}")
    with pytest.raises(duckdb.Error) as ei:
        connect(cfg, read_only=True)
    text = _chain(ei.value)
    assert "S3C" not in text and "RETPW" not in text


@pytest.mark.parametrize(
    "catalog",
    [
        "postgres:host=h password",  # mentions a password, no value to extract
        "postgres:host=h password=ab",  # too short to redact without mangling the message
    ],
)
def test_redact_catalog_fails_closed(catalog):
    assert redact_catalog("error at host=h password=ab", catalog) is None


def test_redact_catalog_keeps_a_message_without_secrets():
    msg = 'IO Error: "/x/meta.ducklake" is locked'
    assert redact_catalog(msg, "/x/meta.ducklake") == msg


def test_connect_withholds_the_message_when_unsure(tmp_path):
    cfg = StoreConfig(
        data_root=tmp_path / "store",
        catalog="postgres:dbname=x host=127.0.0.1 port=1 user=u password=ab",
    )
    with pytest.raises(duckdb.Error) as ei:
        connect(cfg, read_only=True)
    assert "message withheld" in str(ei.value) and "password=ab" not in _chain(ei.value)


# libpq echoes the token after a password value it could not end where we did ("missing "="
# after "<tail>""). When what follows the value is not a run of key=value options, the value's
# end is uncertain, so the message is withheld rather than redacted.
@pytest.mark.parametrize(
    "catalog",
    [
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7 SECRETpw9",  # space
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7\tSECRETpw9",  # tab
        "dbname=x host=127.0.0.1 port=1 user=u password='Zq7''SECRETpw9'",  # SQL-doubled quote
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7 SECRETpw9 connect_timeout=2",
    ],
)
def test_connect_withholds_when_the_password_tail_is_not_options(tmp_path, catalog):
    cfg = StoreConfig(data_root=tmp_path / "store", catalog=f"postgres:{catalog}")
    assert redact_catalog("anything", cfg.catalog) is None
    with pytest.raises(duckdb.Error) as ei:
        connect(cfg, read_only=True)
    text = _chain(ei.value)
    assert "message withheld" in text
    assert "SECRETpw9" not in text and "Zq7" not in text


@pytest.mark.parametrize(
    "catalog",
    [
        f"postgres:host=h user=u password={SECRET} port=1 connect_timeout=2",
        f"postgres:host=h user=u password='{SECRET} x' dbname='a b'",
        f"postgres:host=h password = {SECRET}\tuser=u",
        f"postgres:host=h user=u password={SECRET}",
    ],
)
def test_redact_catalog_keeps_a_message_when_options_follow(catalog):
    out = redact_catalog(f"error at {catalog}", catalog)
    assert out is not None and SECRET not in out


def test_store_config_repr_hides_the_catalogue(tmp_path):
    cfg = StoreConfig(data_root=tmp_path, catalog=f"postgres:host=h password={SECRET} user=u")
    assert SECRET not in repr(cfg) and SECRET not in str(cfg)
    assert "data_root" in repr(cfg)


def test_cli_approve_redacts_an_error_after_attach(cfg, monkeypatch, capsys):
    """A statement failing after the attach (the ref DDL) echoes text that may hold the password:
    the CLI prints it redacted and exits 1, no traceback."""
    import open_data_store.lake as lake

    monkeypatch.setattr(lake, "REF_DDL", (f"SELECT 'password={SECRET}'::INTEGER",))
    monkeypatch.setenv("OPEN_DATA_STORE_DATA_ROOT", str(cfg.data_root))
    monkeypatch.setenv("OPEN_DATA_STORE_CATALOG", cfg.catalog)
    assert main(["contracts", "approve", "entity_observations", "1", "--by", "r"]) == 1
    out = capsys.readouterr()
    assert SECRET not in out.out and SECRET not in out.err
    assert out.err.startswith("error: ") and "password=***" in out.err


# libpq rejects an unknown option and echoes it ("invalid connection option "word""), and only
# space, \t, \n, \r, \f and \v separate its tokens; Python's whitespace is wider (NBSP, \x1f,
# \x85, U+2028, U+3000). Either way libpq may echo what follows the password: withhold.
@pytest.mark.parametrize(
    "catalog",
    [
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc word=SECRETpw9",  # unknown key
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc\rk=SECRETpw9",  # \r, unknown key
        'dbname=x host=127.0.0.1 port=1 user=u password="Zq7abc k=SECRETpw9"',  # double quotes
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc\xa0x=SECRETpw9",  # NBSP
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc\x1fx=SECRETpw9",
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc\x85x=SECRETpw9",
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc x=SECRETpw9",
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc　x=SECRETpw9",
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc　user=SECRETpw9",  # known key
        "dbname=x host=127.0.0.1 port=1 user=u password=Zq7abc\x01SECRETpw9",  # control char
        "dbname=x host=127.0.0.1 port=1 user=u password='Zq7abc\xa0SECRETpw9'",  # in a quote
    ],
)
def test_connect_withholds_on_unknown_options_and_foreign_whitespace(tmp_path, catalog):
    cfg = StoreConfig(data_root=tmp_path / "store", catalog=f"postgres:{catalog}")
    assert redact_catalog("anything", cfg.catalog) is None
    with pytest.raises(duckdb.Error) as ei:
        connect(cfg, read_only=True)
    text = _chain(ei.value)
    assert "message withheld" in text
    assert "SECRETpw9" not in text and "Zq7abc" not in text


@pytest.mark.parametrize("sep", ["\xa0", "\x1f", "\x85", " ", "　"])
def test_redact_secrets_does_not_stop_at_foreign_whitespace(sep):
    out = redact_secrets(f"at host=h password=Zq7abc{sep}x=SECRETpw9 refused")
    assert "SECRETpw9" not in out and "Zq7abc" not in out


# After the attach, DuckLake opens catalogue connections on demand: when the server has gone away,
# any read echoes the whole connection string. Every public method of Store that reads is here.
READS = {
    "datasets": lambda s: s.datasets(),
    "is_published": lambda s: s.is_published("entity_observations"),
    "describe": lambda s: s.describe("entity_observations"),
    "asof_sql": lambda s: s.asof_sql("entity_observations", NOW),
    "read_asof": lambda s: s.read_asof("entity_observations", NOW),
    "freshness": lambda s: s.freshness(),
    "assemble": lambda s: s.assemble(
        Recipe("r", "1.0.0", {"o": "entity_observations"}, "SELECT * FROM o"), NOW
    ),
}


def test_every_public_reader_method_is_covered():
    public = {n for n, _ in inspect.getmembers(Store, callable) if not n.startswith("_")}
    assert public - {"open", "close"} == set(READS)  # open: connect; close: reads nothing


def _assert_no_secret(exc: BaseException, *fragments: str) -> None:
    assert exc.__cause__ is None and exc.__context__ is None  # the original is not reachable
    shown = [str(exc), repr(exc), repr(exc.args), *traceback.format_exception(exc)]
    for f in fragments:
        assert not any(f in x for x in shown), f


class _Dropped:
    """A connection whose catalogue server went away: every call fails with the text DuckDB 2.0
    gives on Postgres 16, chained to another error that carries it too."""

    def __init__(self, conninfo):
        self.text = (
            "IO Error: Failed to query most recent snapshot for DuckLake: Unable to connect to "
            f'Postgres at "{conninfo}": connection to server at "127.0.0.1", port 5432 failed: '
            'FATAL:  database "lake" is not currently accepting connections\n\n\nLINE 1: SELECT * '
            "FROM postgres_query('__ducklake_metadata_lake', 'SELECT snapshot_id..."
        )

    def cursor(self):
        return self

    def close(self):
        pass

    def execute(self, *a, **k):
        raise duckdb.IOException(self.text) from RuntimeError(self.text)

    sql = extract_statements = execute


def _dropped_store(tmp_path, conninfo) -> Store:
    s = Store.__new__(Store)
    s.cfg = StoreConfig(data_root=tmp_path, catalog=f"postgres:{conninfo}")
    s.con = _Dropped(conninfo)
    return s


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize(
    "conninfo",
    [
        "host=127.0.0.1 user=lake_reader password=S3CRETPW dbname=lake",
        "host=127.0.0.1 user=lake_reader dbname=lake password=S3CRETPW",  # last
        "host=127.0.0.1 user=lake_reader password = 'S3C RETPW' dbname=lake",  # space
        "host=127.0.0.1 user=lake_reader password='S3C\\'RETPW' dbname=lake",  # escaped quote
        "host=127.0.0.1 user=lake_reader password='S3C\\\\RETPW' dbname=lake",  # escaped backslash
        'host=127.0.0.1 user=lake_reader password=S3C"RETPW dbname=lake',
        "host=127.0.0.1 user=lake_reader password=S3C$&(.*)[RETPW dbname=lake",  # regex characters
        "host=127.0.0.1 user=lake_reader password=S3Cé€RETPW dbname=lake",
        "host=127.0.0.1 user=lake_reader sslpassword=S3CRETPW dbname=lake",
        "postgresql://lake_reader:S3CRETPW@127.0.0.1:5432/lake",
        "postgres://:S3CRETPW@127.0.0.1:5432/lake",
        "postgresql://lake_reader:S3C%40RET%2FPW@127.0.0.1:5432/lake",
        "postgresql://lake_reader:S3C@RETPW@127.0.0.1:5432/lake",
        "postgresql://lake_reader@127.0.0.1:5432/lake?password=S3CRETPW",
        "postgresql://lake_reader@127.0.0.1:5432/lake?password=S3CRETPW&sslmode=disable",
    ],
)
def test_reader_errors_after_a_drop_do_not_carry_the_password(tmp_path, conninfo, read):
    with pytest.raises(duckdb.IOException) as ei:  # same type as the original
        READS[read](_dropped_store(tmp_path, conninfo))
    _assert_no_secret(ei.value, "S3C", "RET", "PW")
    assert "not currently accepting connections" in str(ei.value)  # still a useful message


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize(
    "conninfo",
    [
        "host=127.0.0.1 user=u password=ab",  # too short to redact
        "host=127.0.0.1 user=u password=Zq7 SECRETpw9 dbname=lake",  # its end is uncertain
        "postgresql://u@127.0.0.1:5432/lake?password=SECRETpw9",  # user too short to redact
    ],
)
def test_reader_errors_are_withheld_when_unsure(tmp_path, conninfo, read):
    with pytest.raises(duckdb.IOException, match="message withheld") as ei:
        READS[read](_dropped_store(tmp_path, conninfo))
    _assert_no_secret(ei.value, "password=ab", "Zq7", "SECRETpw9")


def test_reader_keeps_the_text_of_an_ordinary_error(approved):
    land(approved, ENTITY_OBSERVATIONS, [obs_rows()])
    assert publish_pending(approved, now=NOW).exit_code == 0
    with Store.open(approved) as s:
        with pytest.raises(duckdb.BinderException, match='column "nope" not found'):
            s.read_asof("entity_observations", NOW, where="nope = 1")


@pytest.mark.postgres
@pytest.mark.parametrize(
    "conninfo",
    [
        "host={host} port={port} user={user} password=S3CRETPW dbname={db}",
        "host={host} port={port} user={user} password='S3C\\'RET PW' dbname={db}",
        "postgresql://{user}:S3CRETPW@{host}:{port}/{db}",
        "postgresql://{user}:S3C%40RET%2FPW@{host}:{port}/{db}",
        "postgresql://{user}@{host}:{port}/{db}?password=S3CRETPW",
    ],
)
def test_reader_errors_after_a_real_drop_do_not_carry_the_password(pg_cfg, conninfo):
    """The server refuses new connections and ends the open ones. Needs a Postgres that trusts
    local users, as in CI: the password is made up."""
    approve_contract(pg_cfg, ENTITY_OBSERVATIONS, "test")
    land(pg_cfg, ENTITY_OBSERVATIONS, [obs_rows()])
    assert publish_pending(pg_cfg, now=NOW).exit_code == 0
    dsn = os.environ["OPEN_DATA_STORE_TEST_PG"]
    db = pg_cfg.catalog.rpartition("dbname=")[2]
    at = dict(part.split("=", 1) for part in dsn.split())
    conninfo = conninfo.format(**{"port": "5432", **at, "db": db})
    with Store.open(dataclasses.replace(pg_cfg, catalog=f"postgres:{conninfo}")) as s:
        assert s.read_asof("entity_observations", NOW).num_rows == 1
        admin = duckdb.connect()
        admin.execute(f"INSTALL postgres; LOAD postgres; ATTACH '{dsn}' AS pg (TYPE postgres)")
        for statement in (
            f"ALTER DATABASE {db} ALLOW_CONNECTIONS false",
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = ''{db}''",
        ):
            admin.execute(f"CALL postgres_execute('pg', '{statement}', use_transaction=false)")
        admin.close()
        for name, read in READS.items():
            with pytest.raises(duckdb.Error) as ei:
                read(s)
            _assert_no_secret(ei.value, "S3C", "RET", "PW")
            assert "not currently accepting connections" in str(ei.value), name
