# knowledgex/tests/test_auth.py
from app.models import ConsentRecord, User
from tests.conftest import login, make_user


def _register(client, **overrides):
    data = {
        "username": "carol", "email": "carol@example.com",
        "password": "correct-horse-battery", "confirm_password": "correct-horse-battery",
        "accept_privacy": "1", "accept_terms": "1",
    }
    data.update(overrides)
    return client.post("/register", data=data)


def test_register_requires_consent(client):
    resp = _register(client, accept_terms="")
    assert resp.status_code == 400
    assert User.query.count() == 0


def test_register_stores_hash_and_consent(client):
    resp = _register(client)
    assert resp.status_code == 302
    user = User.query.filter_by(email="carol@example.com").one()
    assert user.password_hash != "correct-horse-battery"
    record = ConsentRecord.query.filter_by(user_id=user.id).one()
    assert record.privacy_version and record.terms_version and record.accepted_at


def test_login_wrong_password_is_rejected(client, alice):
    assert login(client, "alice@example.com", "wrong-password-here").status_code == 401


def test_login_and_protected_routes(client, alice):
    assert client.get("/dashboard").status_code == 302  # redirected to login
    assert login(client, "alice@example.com").status_code == 302
    assert client.get("/dashboard").status_code == 200


def test_logout_requires_post(client, alice):
    login(client, "alice@example.com")
    assert client.get("/logout").status_code == 405
    assert client.post("/logout").status_code == 302
    assert client.get("/dashboard").status_code == 302


def test_open_redirect_is_blocked(client, alice):
    resp = client.post("/login?next=//evil.example", data={"email": "alice@example.com", "password": "correct-horse-battery"})
    assert resp.headers["Location"].endswith("/dashboard")


def test_csrf_is_enforced(app, client, alice):
    app.config["WTF_CSRF_ENABLED"] = True
    resp = client.post("/login", data={"email": "alice@example.com", "password": "correct-horse-battery"})
    assert resp.status_code == 400


def test_security_headers_present(client):
    resp = client.get("/login")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"]
    assert "'unsafe-inline'" not in resp.headers["Content-Security-Policy"]
