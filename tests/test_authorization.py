# knowledgex/tests/test_authorization.py
"""A user must never be able to read, change or delete another user's resources."""
from app.extensions import db
from app.models import Conversation, Document
from tests.conftest import login, make_document


def test_cannot_read_or_delete_other_users_document(client, alice, bob):
    doc = make_document(alice)
    login(client, "bob@example.com")
    for method, path in [
        ("get", f"/api/documents/{doc.public_id}"),
        ("get", f"/api/documents/{doc.public_id}/verification"),
        ("get", f"/api/documents/{doc.public_id}/preview"),
        ("get", f"/api/documents/{doc.public_id}/original"),
        ("get", f"/documents/{doc.public_id}"),
        ("delete", f"/api/documents/{doc.public_id}"),
        ("patch", f"/api/documents/{doc.public_id}/favorite"),
        ("get", f"/api/documents/{doc.public_id}/versions"),
    ]:
        assert getattr(client, method)(path).status_code == 404, path
    assert db.session.get(Document, doc.id) is not None


def test_cannot_run_analysis_export_or_edit_on_other_users_document(client, alice, bob):
    doc = make_document(alice)
    login(client, "bob@example.com")
    assert client.post(f"/api/documents/{doc.public_id}/analysis", json={"task": "keywords"}).status_code == 404
    assert client.post(f"/api/documents/{doc.public_id}/export", json={"format": "txt"}).status_code == 404
    assert client.post(f"/api/documents/{doc.public_id}/edit-proposals", json={"instruction": "x"}).status_code == 404
    assert client.post(f"/api/documents/{doc.public_id}/chat", json={"question": "hello there"}).status_code == 404


def test_document_list_only_contains_own_documents(client, alice, bob):
    make_document(alice, "alice.txt")
    make_document(bob, "bob.txt")
    login(client, "bob@example.com")
    names = [d["filename"] for d in client.get("/api/documents").get_json()["documents"]]
    assert names == ["bob.txt"]


def test_cannot_read_or_delete_other_users_conversation(client, alice, bob):
    convo = Conversation(user_id=alice.id, title="private")
    db.session.add(convo)
    db.session.commit()
    login(client, "bob@example.com")
    assert client.get(f"/api/conversations/{convo.public_id}/messages").status_code == 404
    assert client.delete(f"/api/conversations/{convo.public_id}").status_code == 404
    assert client.get(f"/chat/{convo.public_id}").status_code == 404


def test_api_responses_do_not_expose_storage_paths(client, alice):
    doc = make_document(alice)
    doc.storage_path = "secret/bucket/path.txt"
    db.session.commit()
    login(client, "alice@example.com")
    body = client.get(f"/api/documents/{doc.public_id}").get_data(as_text=True)
    assert "secret/bucket" not in body


def test_api_requires_login(client):
    assert client.get("/api/documents").status_code in (302, 401)
