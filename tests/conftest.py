import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

# Set before app.py is imported. Empty strings also stop a developer's real .env
# from being picked up, because load_dotenv never overrides existing variables.
os.environ.update({
    "SECRET_KEY": "test", "RUN_SCHEDULER": "0", "DEMO_MODE": "0",
    "BASE_URL": "http://localhost:5000", "OAUTH_REDIRECT": "",
    "LOCAL_TZ": "America/Toronto",
    "GROQ_API_KEY": "test-groq", "YOUTUBE_API_KEY": "test-youtube-key",
    "GOOGLE_CLIENT_ID": "test-client", "GOOGLE_CLIENT_SECRET": "test-secret",
    "TIKTOK_CLIENT_KEY": "test-tiktok", "TIKTOK_CLIENT_SECRET": "test-tiktok-secret",
    "META_APP_ID": "test-meta", "META_APP_SECRET": "test-meta-secret",
})

import app as app_module  # noqa: E402
import db  # noqa: E402
import youtube  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Temporary database and upload folder, and no network at all."""
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(db, "DB", str(tmp_path / "app.db"))
    monkeypatch.setattr(youtube, "DB_PATH", str(tmp_path / "cache.db"))
    monkeypatch.setattr(app_module, "UPLOAD_DIR", str(uploads))

    def blocked(*args, **kwargs):
        raise AssertionError("test tried to use the network")

    monkeypatch.setattr("requests.sessions.Session.request", blocked)
    monkeypatch.setattr("socket.socket.connect", blocked)


@pytest.fixture
def client():
    return app_module.app.test_client()


@pytest.fixture
def signed_in(client):
    db.save_user("u1", "", "Test", "UC1", "Test channel", "{}")
    with client.session_transaction() as s:
        s["uid"] = "u1"
    return client
