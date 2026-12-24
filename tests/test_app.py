import io
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import aggregate
import ai
import app as app_module
import auth
import channel
import db
import requests
import tiktok
import youtube

BACKEND = Path(app_module.__file__).parent


def video(i, title, views, published, tags=()):
    return {"id": f"v{i}", "title": title, "description": "", "tags": list(tags),
            "publishedAt": published, "channel": "c", "views": views, "likes": 0,
            "duration": 30}


VIDEOS = [video(1, "3 mistakes #espresso", 10, "2026-01-02T22:10:00Z", ["Home Barista"]),
          video(2, "Why sour? #espresso #coffee", 30, "2026-01-09T22:40:00Z"),
          video(3, "Plain title", 20, "2026-01-07T15:00:00Z")]


# ---- recommendations ----
def test_summarize_uses_the_real_videos():
    s = aggregate.summarize(VIDEOS)
    assert s["sample_size"] == 3
    assert s["hashtags"][0] == "#espresso" and "#homebarista" in s["hashtags"]
    assert [p["views"] for p in s["top_performers"]] == [30, 20, 10]
    assert s["title_shape"]["pct_with_number"] == 33
    # 22:xx UTC in January is 17:xx in Toronto; both videos were on a Friday.
    assert s["timing"]["best_weekday"] == "Friday"
    assert s["timing"]["suggested_upload_time"] == "16:30"


def test_midnight_peak_suggests_the_evening_before():
    # 05:10 UTC on Monday 5 January is 00:10 on Monday in Toronto.
    t = aggregate._timing([video(1, "t", 1, "2026-01-05T05:10:00Z")])
    assert (t["best_weekday"], t["suggested_upload_time"]) == ("Sunday", "23:30")


@pytest.mark.parametrize("weekday, time", [
    ("Friday", "16:30"), ("", ""), ("nonsense", "99:99"), ("Monday", "abc")])
def test_next_occurrence_is_always_in_the_coming_week(weekday, time):
    iso, label = app_module.next_occurrence(weekday, time)
    when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    ahead = when - datetime.now(timezone.utc)
    assert 0 < ahead.total_seconds() <= 7 * 86400 + 4200  # one hour of slack for DST
    if weekday == "Friday":
        assert label.startswith("Friday") and label.endswith("04:30 PM")


# ---- YouTube search ----
def test_search_filters_long_videos_and_caches(monkeypatch):
    calls = []

    def item(vid, duration, views):
        return {"id": vid, "snippet": {"title": vid, "publishedAt": "2026-01-01T00:00:00Z"},
                "statistics": {"viewCount": str(views)},
                "contentDetails": {"duration": duration}}

    def get(url, params=None, timeout=None):
        calls.append(url)
        data = ([{"id": {"videoId": v}} for v in ("short", "long", "best")]
                if url.endswith("/search")
                else [item("short", "PT30S", 5), item("long", "PT3M30S", 99), item("best", "PT1M", 9)])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"items": data})

    monkeypatch.setattr(requests, "get", get)
    assert [v["id"] for v in youtube.find_similar("Coffee")] == ["best", "short"]
    assert [v["id"] for v in youtube.find_similar(" coffee ")] == ["best", "short"]
    assert len(calls) == 2  # the repeat came from the cache


# ---- routes ----
@pytest.mark.parametrize("method, path", [
    ("get", "/api/me"), ("post", "/api/analyze"), ("post", "/api/schedule"), ("get", "/api/library")])
def test_api_needs_sign_in(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_page_and_bundled_script_load(client):
    page = client.get("/").get_data(as_text=True)
    assert "/vendor/three-r128.min.js" in page
    assert client.get("/vendor/three-r128.min.js").status_code == 200


def test_analyze_builds_a_plan(signed_in, monkeypatch):
    monkeypatch.setattr(ai, "keywords_from", lambda t: {"niche": "espresso", "search_query": "q"})
    monkeypatch.setattr(youtube, "find_similar", lambda q, limit: VIDEOS)
    monkeypatch.setattr(ai, "generate_metadata", lambda niche, text, stats: {"titles": ["T"]})
    d = signed_in.post("/api/analyze", json={"topic": "espresso"}).get_json()
    assert d["recommendation"]["titles"] == ["T"]
    assert d["recommendation"]["hashtags"][0] == "#espresso"  # falls back to real tags
    assert d["evidence"]["sample_size"] == 3


@pytest.fixture
def youtube_account(monkeypatch):
    creds = SimpleNamespace(to_json=lambda: "{}")
    monkeypatch.setattr(auth, "creds_from_json", lambda j: creds)


def upload(client, platforms, **extra):
    return client.post("/api/schedule", data={
        "video": (io.BytesIO(b"video"), "a.mp4"), "title": "T", "description": "D",
        "hashtags": '["#a"]', "platforms": json.dumps(platforms),
        "best_weekday": "Friday", "suggested_time": "16:30", **extra})


def test_schedule_youtube_then_library(signed_in, monkeypatch, youtube_account):
    sent = {}
    monkeypatch.setattr(channel, "upload_scheduled",
                        lambda creds, path, title, desc, tags, when: sent.update(tags=tags) or "yt1")
    r = upload(signed_in, ["youtube", "tiktok"], thumb='x" onerror="alert(1)')
    assert r.get_json()["results"] == {"youtube": "scheduled", "tiktok": "not_connected"}
    assert sent["tags"] == ["a"]
    assert os.listdir(app_module.UPLOAD_DIR) == []
    [item] = signed_in.get("/api/library").get_json()["up_next"]
    assert item["url"].endswith("v=yt1") and item["thumb"] == ""


def test_failed_upload_leaves_no_file_behind(signed_in, monkeypatch, youtube_account):
    def fail(*args):
        raise RuntimeError("quota")
    monkeypatch.setattr(channel, "upload_scheduled", fail)
    assert upload(signed_in, ["youtube"]).status_code == 500
    assert os.listdir(app_module.UPLOAD_DIR) == []


def test_schedule_rejects_malformed_lists(signed_in):
    assert upload(signed_in, ["youtube"], hashtags="not json").status_code == 400
    assert upload(signed_in, 5).status_code == 400


# ---- background posting ----
def queue_tiktok_job(client, expires_in=3600):
    db.save_platform("u1", "tiktok", "old-token", "refresh", datetime.now().timestamp() + expires_in, {})
    assert upload(client, ["tiktok"]).get_json()["results"] == {"tiktok": "queued"}
    with db._conn() as c:
        c.execute("UPDATE queue SET publish_at='2020-01-01T00:00:00Z'")


def test_due_job_is_posted_once_and_cleaned_up(signed_in, monkeypatch):
    posted = []
    monkeypatch.setattr(tiktok, "refresh", lambda t: {"access_token": "new-token"})
    monkeypatch.setattr(tiktok, "post_video", lambda tok, path, title: posted.append((tok, title)) or "p1")
    queue_tiktok_job(signed_in, expires_in=-10)
    app_module.run_due_jobs()
    app_module.run_due_jobs()
    assert posted == [("new-token", "T")]
    assert db.list_queue("u1")[0]["status"] == "drafted"
    assert os.listdir(app_module.UPLOAD_DIR) == []


def test_job_that_fails_is_marked_and_cleaned_up(signed_in, monkeypatch):
    def fail(*args):
        raise RuntimeError("rejected")
    monkeypatch.setattr(tiktok, "post_video", fail)
    queue_tiktok_job(signed_in)
    app_module.run_due_jobs()
    assert db.list_queue("u1")[0]["status"] == "failed"
    assert os.listdir(app_module.UPLOAD_DIR) == []


# ---- demo mode ----
def test_demo_mode_runs_end_to_end_without_keys_or_network():
    code = """
import io, json, socket, time
def blocked(*a): raise AssertionError("network used")
socket.socket.connect = blocked
time.sleep = lambda s: None
import app
c = app.app.test_client()
assert c.get("/api/health").get_json()["demo"] is True
assert c.get("/login").headers["Location"] == "/"
assert c.get("/api/me").get_json()["channel"]["title"] == "Sample Channel"
f = lambda: (io.BytesIO(b"not a real video"), "a.mp4")
plan = c.post("/api/analyze", data={"video": f()}).get_json()
assert "sample" in plan["niche"]
assert all(p["title"].startswith("Sample") and not p["url"]
           for p in plan["evidence"]["top_performers"])
r = c.post("/api/schedule", data={"video": f(), "title": "T", "platforms": '["youtube"]'})
assert r.get_json()["results"] == {"youtube": "scheduled"}
[item] = c.get("/api/library").get_json()["up_next"]
assert item["url"] == ""
print("demo ok")
"""
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_SECRET", "_ID"))}
    env["DEMO_MODE"] = "1"
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "demo ok" in out.stdout, out.stderr
