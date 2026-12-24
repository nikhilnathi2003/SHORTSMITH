"""Each test here reproduces a problem that existed in the first version."""
import io
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
import requests

import ai
import app as app_module
import auth
import channel
import db
import meta
import tiktok

ROOT = Path(__file__).resolve().parents[1]


def error_in(response):
    return parse_qs(urlparse(response.headers["Location"]).query).get("error", [""])[0]


def http_error(status=403):
    """requests.get stand-in that fails the way the real one does."""
    def get(url, params=None, **kwargs):
        r = requests.Response()
        r.status_code, r.reason = status, "Forbidden"
        r.url = requests.Request("GET", url, params=params).prepare().url
        return r
    return get


def test_other_origins_get_no_cors_access(signed_in):
    r = signed_in.get("/api/library", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200
    assert not [h for h in r.headers.keys() if h.lower().startswith("access-control-")]


def test_session_cookie_flags(client):
    cookie = client.get("/login").headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


@pytest.fixture
def fake_google(monkeypatch):
    calls = []

    class FakeFlow:
        credentials = SimpleNamespace(to_json=lambda: "{}")

        def fetch_token(self, authorization_response):
            calls.append(authorization_response)

    monkeypatch.setattr(auth, "make_flow", lambda state=None: FakeFlow())
    monkeypatch.setattr(auth, "userinfo", lambda creds: {"id": "g1", "name": "G"})
    monkeypatch.setattr(channel, "channel_stats", lambda creds: None)
    return calls


@pytest.mark.parametrize("stored, query", [
    (None, "code=x"), (None, "code=x&state=s"), ("s", "code=x"),
    ("s", "code=x&state=other"), ("s", "code=x&state=%C3%A9")])
def test_google_callback_rejects_bad_state(client, fake_google, stored, query):
    if stored:
        with client.session_transaction() as s:
            s["oauth_state"] = stored
    r = client.get("/oauth/callback?" + query)
    assert "expired" in error_in(r)
    assert fake_google == []
    with client.session_transaction() as s:
        assert "uid" not in s


def test_google_callback_accepts_matching_state_once(client, fake_google):
    with client.session_transaction() as s:
        s["oauth_state"] = "good"
    r = client.get("/oauth/callback?code=x&state=good")
    assert r.headers["Location"] == "/"
    assert fake_google == ["http://localhost:5000/oauth/callback?code=x&state=good"]
    with client.session_transaction() as s:
        assert s["uid"] == "g1"
    assert "expired" in error_in(client.get("/oauth/callback?code=x&state=good"))


def test_login_state_matches_the_one_sent_to_google(client):
    r = client.get("/login")
    sent = parse_qs(urlparse(r.headers["Location"]).query)["state"][0]
    with client.session_transaction() as s:
        assert s["oauth_state"] == sent


def test_login_from_127_0_0_1_moves_to_localhost(client):
    r = client.get("/login", base_url="http://127.0.0.1:5000")
    assert r.headers["Location"] == "http://localhost:5000/login"


@pytest.mark.parametrize("path, module", [("/tiktok/callback", tiktok), ("/meta/callback", meta)])
def test_platform_callbacks_need_state(signed_in, monkeypatch, path, module):
    monkeypatch.setattr(module, "exchange_code",
                        lambda *a: pytest.fail("code was exchanged without a valid state"))
    assert "expired" in error_in(signed_in.get(path + "?code=attacker"))
    assert db.list_platforms("u1") == {}


def test_api_key_never_reaches_browser_or_log(signed_in, monkeypatch, capsys):
    monkeypatch.setattr(ai, "keywords_from", lambda text: {"search_query": "q"})
    monkeypatch.setattr(requests, "get", http_error(403))
    r = signed_in.post("/api/analyze", json={"topic": "x"})
    assert r.status_code == 500 and "HTTP 403" in r.get_json()["error"]
    log = capsys.readouterr().err
    assert "key=[hidden]" in log
    assert "test-youtube-key" not in r.get_data(as_text=True) + log


def test_meta_secret_never_reaches_browser_or_log(signed_in, monkeypatch, capsys):
    monkeypatch.setattr(requests, "get", http_error(400))
    with signed_in.session_transaction() as s:
        s["mt_state"] = "s"
    r = signed_in.get("/meta/callback?code=the-code&state=s")
    everything = r.headers["Location"] + capsys.readouterr().err
    assert "HTTP 400" in error_in(r)
    assert "test-meta-secret" not in everything and "the-code" not in everything


@pytest.mark.parametrize("make_name", [
    lambda target: str(target), lambda target: "../" + target.name])
def test_upload_file_name_cannot_escape_the_temp_folder(signed_in, monkeypatch, tmp_path, make_name):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(app_module, "_extract_audio", lambda p: p)
    monkeypatch.setattr(ai, "transcribe", lambda p: "")
    target = tmp_path / "written-by-upload.txt"
    signed_in.post("/api/analyze", data={"video": (io.BytesIO(b"x"), make_name(target))})
    assert not target.exists()


@pytest.mark.parametrize("name", ["..", "app.db", "a" * 20 + ".mp4", "%2e%2e%2fapp.py"])
def test_media_serves_only_queued_videos(client, name):
    assert client.get("/media/" + name).status_code == 404


def test_media_serves_a_queued_video(client):
    name = "ab" * 10 + ".mp4"
    Path(app_module.UPLOAD_DIR, name).write_bytes(b"video")
    r = client.get("/media/" + name)
    assert r.data == b"video" and r.mimetype == "video/mp4"


def test_server_defaults_are_local_and_without_debugger():
    source = (ROOT / "backend/app.py").read_text()
    assert 'os.getenv("HOST", "127.0.0.1")' in source
    assert 'debug=os.getenv("FLASK_DEBUG") == "1"' in source


def test_env_example_lists_every_variable_the_code_reads():
    read = set()
    for path in (ROOT / "backend").glob("*.py"):
        read |= set(re.findall(r'getenv\(\s*[\'"](\w+)', path.read_text()))
    listed = set(re.findall(r"^(\w+)=", (ROOT / "backend/.env.example").read_text(), re.M))
    assert listed == read


def test_missing_keys_give_a_message_not_a_crash(client, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    assert "GOOGLE_CLIENT_ID" in error_in(client.get("/login"))


@pytest.mark.skipif(os.system("ffmpeg -version > /dev/null 2>&1") != 0, reason="needs ffmpeg")
def test_playlist_disguised_as_video_is_refused(signed_in, monkeypatch):
    monkeypatch.setattr(ai, "transcribe", lambda p: pytest.fail("file was accepted"))
    r = signed_in.post("/api/analyze", data={
        "video": (io.BytesIO(b"ffconcat version 1.0\nfile other.mp3\n"), "short.mp4")})
    assert r.status_code == 400
