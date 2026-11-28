import pytest

from samicontent.dataset.db import parse_dsn


def test_parse_dsn():
    assert parse_dsn("mysql://ro:p%40ss@127.0.0.1:3307/sami_shop_sd71") == {
        "user": "ro", "password": "p@ss", "host": "127.0.0.1", "port": 3307, "database": "sami_shop_sd71",
    }


def test_parse_dsn_default_port_and_bad_scheme():
    assert parse_dsn("mysql://ro:x@db/shop")["port"] == 3306
    with pytest.raises(ValueError):
        parse_dsn("postgres://ro:x@db/shop")
