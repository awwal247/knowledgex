# knowledgex/tests/test_pages.py
"""Every page renders for a signed-in user, with no inline scripts or styles (CSP-safe)."""
import re

import pytest

from tests.conftest import login, make_document

PAGES = ["/dashboard", "/documents", "/chat", "/analysis", "/editing", "/convert", "/settings", "/profile"]
PUBLIC = ["/login", "/register", "/forgot-password", "/privacy-policy", "/terms-of-service"]


@pytest.mark.parametrize("path", PUBLIC)
def test_public_pages_render(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", PAGES)
def test_app_pages_render(client, alice, path):
    make_document(alice)
    login(client, "alice@example.com")
    resp = client.get(path)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'name="csrf-token"' in html
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "inline script found"
    assert not re.search(r'\sstyle="', html), "inline style attribute found"


def test_workspace_renders(client, alice):
    doc = make_document(alice)
    login(client, "alice@example.com")
    resp = client.get(f"/documents/{doc.public_id}")
    assert resp.status_code == 200
    assert "Verification report" in resp.get_data(as_text=True)


def test_error_page_renders(client):
    assert client.get("/no-such-page").status_code == 404
    assert client.get("/healthz").get_json() == {"status": "ok"}
