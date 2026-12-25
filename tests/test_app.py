"""Tests for the IronBark site. They use a fake database, so no server is needed.

Run from the project folder:  pip install -r requirements.txt pytest  &&  pytest
"""

import pytest

import app as site
from database import db as database


class FakeDB:
    """Remembers every statement and returns the rows it was given."""

    def __init__(self, rows=()):
        self.rows, self.calls = list(rows), []

    def query(self, sql, params=()):
        self.calls.append((sql, params))
        return [dict(r) for r in self.rows]

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        return 1


@pytest.fixture
def fake_db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(site, "get_db", lambda: fake)
    return fake


@pytest.fixture
def client():
    site._rate_state.clear()
    # The session cookie is only sent over HTTPS unless FLASK_ENV is "development".
    c = site.app.test_client()
    c.environ_base["wsgi.url_scheme"] = "https"
    return c


def csrf(client):
    client.get("/about")
    with client.session_transaction() as session:
        return session["csrf"]


def post(client, url, **data):
    return client.post(url, json=data, headers={"X-CSRF-Token": csrf(client)})


GOOD = {"name": "Ana", "email": "ana@example.com", "message": "Hello"}


# --- Database settings -------------------------------------------------------

def test_database_engine_is_read_after_env_file_is_loaded(monkeypatch):
    monkeypatch.setattr(database, "_MSSQLDb", lambda: "sql server")
    monkeypatch.setenv("DB_ENGINE", " MSSQL ")  # set after import, like a value from .env
    with site.app.app_context():
        assert database.get_db() == "sql server"


@pytest.mark.parametrize("value", [None, "", "  ", "mysql", "MariaDB"])
def test_mysql_and_mariadb_use_the_same_driver(monkeypatch, value):
    monkeypatch.setattr(database, "_MySQLDb", lambda: "mysql")
    monkeypatch.delenv("DB_ENGINE", raising=False)
    if value is not None:
        monkeypatch.setenv("DB_ENGINE", value)
    with site.app.app_context():
        assert database.get_db() == "mysql"


def test_unknown_database_engine_is_refused(monkeypatch):
    monkeypatch.setenv("DB_ENGINE", "oracle")
    with site.app.app_context(), pytest.raises(RuntimeError, match="oracle"):
        database.get_db()


def test_queries_reach_sql_server_in_its_own_dialect():
    sent = []

    class Cursor:
        description = [("name",)]

        def execute(self, sql, params=()):
            sent.append((sql, tuple(params)))

        def fetchall(self):
            return [("Audit",)]

        def close(self):
            pass

    class Connection:
        def cursor(self):
            return Cursor()

    db = object.__new__(database._MSSQLDb)  # the real class, without opening a connection
    db.conn = Connection()
    sql = "SELECT name FROM products WHERE kind=%s ORDER BY display_order ASC LIMIT 6"
    assert db.query(sql, ("service",)) == [{"name": "Audit"}]
    assert sent == [(
        "SELECT name FROM products WHERE kind=? ORDER BY display_order ASC "
        "OFFSET 0 ROWS FETCH NEXT 6 ROWS ONLY",
        ("service",),
    )]


# --- Security controls ---------------------------------------------------------

def test_security_headers_are_on_every_page(client):
    headers = client.get("/about").headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in headers["Content-Security-Policy"]


# Every body is valid, so only the missing or wrong token can be the reason for the refusal.
@pytest.mark.parametrize("url, body", [
    ("/api/contact", GOOD),
    ("/api/status", {"code": "IB-0000", "email": "ana@example.com"}),
    ("/api/chat", {"message": "Hello"}),
    ("/api/ai/recommend", {"slug": "any-product"}),
])
def test_forms_need_the_session_token(client, fake_db, url, body):
    for headers in ({}, {"X-CSRF-Token": "wrong"}):
        answer = client.post(url, json=body, headers=headers)
        assert answer.status_code == 400
        assert answer.get_json() == {"error": "Invalid session token."}
    assert fake_db.calls == []


def test_visitor_text_never_becomes_part_of_the_sql(client, fake_db, monkeypatch):
    monkeypatch.setattr(site, "_call_university_ai", lambda *_: "reply")
    attack = "'; DROP TABLE products; --"
    assert post(client, "/api/contact", **{**GOOD, "message": attack}).status_code == 200
    client.get("/api/catalog", query_string={"q": attack, "kind": "service"})
    post(client, "/api/status", code=attack, email="ana@example.com")
    post(client, "/api/ai/recommend", slug=attack)
    assert post(client, "/api/chat", message=attack).status_code == 200
    with_attack = [sql for sql, params in fake_db.calls if any("drop table" in str(p).lower() for p in params)]
    assert len(with_attack) == 5  # one statement for each of the five requests above
    assert not any("drop table" in sql.lower() for sql, _ in fake_db.calls)


def test_contact_form_is_limited_to_five_a_minute(client, fake_db):
    codes = [post(client, "/api/contact", **GOOD).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


@pytest.mark.parametrize("email", ["", "no-at-sign", "two@@example.com", "a b@example.com", "a@nodot"])
def test_contact_form_refuses_bad_addresses(client, fake_db, email):
    assert post(client, "/api/contact", **{**GOOD, "email": email}).status_code == 400
    assert fake_db.calls == []


def test_status_check_does_not_say_which_part_was_wrong(client, fake_db):
    answer = post(client, "/api/status", code="IB-0000", email="ana@example.com")
    assert answer.status_code == 404
    assert answer.get_json() == {"error": "No matching engagement found."}


def test_admin_list_needs_a_password_that_is_set(client, fake_db, monkeypatch):
    monkeypatch.setattr(site, "ADMIN_USER", "admin")
    monkeypatch.setattr(site, "ADMIN_PASS", "")
    assert client.get("/api/admin/submissions", auth=("admin", "")).status_code == 401
    monkeypatch.setattr(site, "ADMIN_PASS", "a-long-test-password")
    assert client.get("/api/admin/submissions").status_code == 401
    assert client.get("/api/admin/submissions", auth=("admin", "wrong")).status_code == 401
    assert client.get("/api/admin/submissions", auth=("admin", "a-long-test-password")).status_code == 200


def test_assistant_errors_stay_on_the_server(client, fake_db, monkeypatch):
    def broken(*_):
        raise RuntimeError("secret detail from the AI service")

    monkeypatch.setattr(site, "_call_university_ai", broken)
    answer = post(client, "/api/chat", message="Hi")
    assert answer.status_code == 503
    assert b"secret detail" not in answer.data


def test_assistant_stops_at_the_daily_limit(monkeypatch):
    monkeypatch.setattr(site, "AI_BUDGET_DAILY", 2)
    monkeypatch.setattr(site, "_ai_call_log", [site.datetime.utcnow()] * 2)
    monkeypatch.setattr(site, "AI_API_URL", "https://ai.example")
    monkeypatch.setattr(site, "AI_API_KEY", "test")
    monkeypatch.setattr(site.requests, "post", lambda *_, **__: pytest.fail("the AI service was called"))
    with pytest.raises(RuntimeError, match="Daily"):
        site._call_university_ai("system text", [])
