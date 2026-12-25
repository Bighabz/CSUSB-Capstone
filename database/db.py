"""
Database layer for IronBark.

Reads DB_ENGINE from .env to decide between MySQL (PyMySQL) and MSSQL (pyodbc).
All queries use parameterized statements — no string concatenation, no f-strings
in SQL. The Red Team WILL try SQL injection.
"""

import os
import re
import logging
from flask import g

log = logging.getLogger("ironbark.db")


def _engine():
    # Read on every use: app.py loads .env after it imports this module.
    return os.getenv("DB_ENGINE", "").strip().lower() or "mysql"


def init_app(app):
    app.teardown_appcontext(_close)


def _close(exc=None):
    conn = g.pop("db_conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def get_db():
    if "db" not in g:
        engine = _engine()
        if engine in ("mysql", "mariadb"):
            g.db = _MySQLDb()
        elif engine == "mssql":
            g.db = _MSSQLDb()
        else:
            raise RuntimeError(f"Unsupported DB_ENGINE: {engine}")
    return g.db


class _MySQLDb:
    def __init__(self):
        import pymysql
        import pymysql.cursors
        self.conn = pymysql.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "3306")),
            user=os.getenv("DB_USER", "ironbark_app"),
            password=os.getenv("DB_PASSWORD", ""),
            database=os.getenv("DB_NAME", "ironbark"),
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=True,
            connect_timeout=5,
        )
        g.db_conn = self.conn

    def query(self, sql, params=()):
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def execute(self, sql, params=()):
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.lastrowid


def _to_mssql(sql):
    """Translate the MySQL-style statements in app.py for SQL Server and pyodbc."""
    sql = sql.replace("%s", "?")
    return re.sub(r"\bLIMIT (\d+)\s*$", r"OFFSET 0 ROWS FETCH NEXT \1 ROWS ONLY", sql)


class _MSSQLDb:
    def __init__(self):
        import pyodbc
        driver = os.getenv("DB_ODBC_DRIVER", "ODBC Driver 17 for SQL Server")
        conn_str = (
            f"DRIVER={{{driver}}};"
            f"SERVER={os.getenv('DB_HOST', 'localhost')},{os.getenv('DB_PORT','1433')};"
            f"DATABASE={os.getenv('DB_NAME', 'ironbark')};"
            f"UID={os.getenv('DB_USER', 'ironbark_app')};"
            f"PWD={os.getenv('DB_PASSWORD', '')};"
            "TrustServerCertificate=yes;"
            "Connection Timeout=5;"
        )
        self.conn = pyodbc.connect(conn_str, autocommit=True)
        g.db_conn = self.conn

    def _rows_to_dicts(self, cur):
        cols = [c[0] for c in cur.description] if cur.description else []
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def query(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(_to_mssql(sql), params)
        return self._rows_to_dicts(cur)

    def execute(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(_to_mssql(sql), params)
        return cur.rowcount
