from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import unquote, urlsplit

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor


class Database:
    def __init__(self, url: str) -> None:
        try:
            parsed = urlsplit(url)
            port = parsed.port or 3306
        except ValueError:
            raise ValueError("MySQL 连接地址格式无效") from None
        if (
            parsed.scheme not in {"mysql", "mysql+pymysql"}
            or not parsed.hostname
            or not parsed.username
            or len(parsed.path) < 2
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("MySQL 连接地址必须指定主机、用户和数据库")
        self._options = {
            "host": parsed.hostname,
            "port": port,
            "user": unquote(parsed.username),
            "password": unquote(parsed.password or ""),
            "database": unquote(parsed.path[1:]),
        }
        self._verify_tls = parsed.hostname not in {"127.0.0.1", "::1", "localhost"}

    def connect(self) -> Connection:
        return pymysql.connect(
            **self._options,
            charset="utf8mb4",
            binary_prefix=True,
            connect_timeout=5,
            read_timeout=10,
            write_timeout=10,
            cursorclass=DictCursor,
            ssl={"check_hostname": self._verify_tls},
            ssl_verify_cert=self._verify_tls,
            ssl_verify_identity=self._verify_tls,
        )

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            connection.begin()
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
