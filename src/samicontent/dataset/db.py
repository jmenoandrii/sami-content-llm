"""Підключення до (анонімізованої) копії БД магазину — лише читання."""

from urllib.parse import unquote, urlsplit

import pymysql

TABLE_PREFIX = "sami_"


def parse_dsn(dsn: str) -> dict:
    u = urlsplit(dsn)
    if u.scheme != "mysql":
        raise ValueError(f"очікується mysql://, отримано {u.scheme}://")
    return {
        "user": unquote(u.username or ""),
        "password": unquote(u.password or ""),
        "host": u.hostname or "127.0.0.1",
        "port": u.port or 3306,
        "database": u.path.lstrip("/"),
    }


def connect(dsn: str) -> pymysql.connections.Connection:
    return pymysql.connect(**parse_dsn(dsn), charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor, read_timeout=60)


def product_names(dsn: str, id_lang: int = 1, id_shop: int = 1) -> list[tuple[int, str]]:
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT id_product, name FROM {TABLE_PREFIX}product_lang WHERE id_lang = %s AND id_shop = %s",
            (id_lang, id_shop),
        )
        return [(int(r["id_product"]), r["name"]) for r in cur.fetchall()]
