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


def test_unknown_database_engine_is_refused(monkeypatch):
    monkeypatch.setenv("DB_ENGINE", "oracle")
    with site.app.app_context(), pytest.raises(RuntimeError, match="oracle"):
        database.get_db()


def test_statements_are_translated_for_sql_server():
    sql = "SELECT name FROM products WHERE kind=%s ORDER BY display_order ASC LIMIT 6"
    assert database._to_mssql(sql) == (
        "SELECT name FROM products WHERE kind=? ORDER BY display_order ASC "
        "OFFSET 0 ROWS FETCH NEXT 6 ROWS ONLY"
    )


# --- Security controls ---------------------------------------------------------

def test_security_headers_are_on_every_page(client):
    headers = client.get("/about").headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in headers["Content-Security-Policy"]


@pytest.mark.parametrize("url", ["/api/contact", "/api/status", "/api/chat", "/api/ai/recommend"])
def test_forms_need_the_session_token(client, fake_db, url):
    assert client.post(url, json=GOOD).status_code == 400
    assert client.post(url, json=GOOD, headers={"X-CSRF-Token": "wrong"}).status_code == 400
    assert fake_db.calls == []


def test_visitor_text_never_becomes_part_of_the_sql(client, fake_db):
    attack = "'; DROP TABLE products; --"
    assert post(client, "/api/contact", **{**GOOD, "message": attack}).status_code == 200
    client.get("/api/catalog", query_string={"q": attack, "kind": "service"})
    assert len(fake_db.calls) == 2
    for sql, params in fake_db.calls:
        assert "DROP TABLE" not in sql
        assert any(attack in str(p) for p in params)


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
    with pytest.raises(Exception):
        site._check_ai_budget()
