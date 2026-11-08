# knowledgex/tests/conftest.py
import pytest

from app import create_app
from app.extensions import db
from app.models import Document, User
from app.services import auth_service


@pytest.fixture()
def app():
    app = create_app("testing")
    app.config["WTF_CSRF_ENABLED"] = False  # individual tests turn it back on
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def make_user(email, password="correct-horse-battery"):
    user = auth_service.create_user(email.split("@")[0], email, password)
    db.session.commit()
    return user


def login(client, email, password="correct-horse-battery"):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def make_document(user, name="report.txt", status="indexed"):
    doc = Document(user_id=user.id, filename=name, file_type="txt", file_size=10, processing_status=status)
    db.session.add(doc)
    db.session.commit()
    return doc


@pytest.fixture()
def alice(app):
    return make_user("alice@example.com")


@pytest.fixture()
def bob(app):
    return make_user("bob@example.com")
