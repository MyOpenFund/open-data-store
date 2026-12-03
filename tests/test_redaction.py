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
