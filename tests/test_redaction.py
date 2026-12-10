"""The catalogue password never reaches an error, a run report or the CLI output."""

import json

import duckdb
import pytest

from open_data_store.cli import main
from open_data_store.config import StoreConfig
from open_data_store.lake import connect, redact_catalog, redact_secrets
from open_data_store.publisher import publish_pending
from open_data_store.reader import Store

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
