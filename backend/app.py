"""
ShortSmith — tri-platform backend.

Sign in with YouTube -> dashboard. Upload a Short -> grounded plan -> pick
platforms (YouTube / TikTok / Instagram) -> auto-upload:
  - YouTube: uploaded now as private+scheduled; YouTube publishes it itself.
  - TikTok / Instagram: queued; a background scheduler posts at the planned
    time (their APIs have no native scheduling), so the server must be running
    at post time. TikTok goes to the user's drafts until the app passes
    TikTok's audit; Instagram requires the app to be deployed (public URL).
"""
import os, re, json, tempfile, subprocess, secrets, threading, time as _time
from datetime import datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, request, jsonify, session, redirect, send_from_directory

load_dotenv()
import ai, youtube, aggregate, db, auth, channel, tiktok, meta
from errors import SetupError, log_exception, public_message

DEMO = os.getenv("DEMO_MODE") == "1"

WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
# Without SECRET_KEY a random key is used: safe, but every restart signs users out.
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
# The page is served by this app, so no other origin needs access (no CORS), and the
# session cookie is not sent with requests that other sites make.
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = auth.base_url().startswith("https://")

WEEKDAYS = {"monday":0,"tuesday":1,"wednesday":2,"thursday":3,"friday":4,"saturday":5,"sunday":6}


def _tz():
    try: return ZoneInfo(os.getenv("LOCAL_TZ", "America/Toronto"))
    except Exception: return ZoneInfo("UTC")


def next_occurrence(weekday_name, time_str):
    tz = _tz(); now = datetime.now(tz)
    wd = WEEKDAYS.get((weekday_name or "").strip().lower(), now.weekday())
    try:
        hh, mm = [int(x) for x in (time_str or "12:00").split(":")[:2]]
        if not (0 <= hh < 24 and 0 <= mm < 60): raise ValueError
    except ValueError: hh, mm = 12, 0
    days = (wd - now.weekday()) % 7
    cand = now.replace(hour=hh, minute=mm, second=0, microsecond=0) + timedelta(days=days)
    if cand <= now + timedelta(minutes=10): cand += timedelta(days=7)
    return (cand.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ"),
            cand.strftime("%A · %I:%M %p"))


# Only real media containers. Playlist formats are left out because they can point
# ffmpeg at other files or addresses.
MEDIA_FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,mp3"


def _extract_audio(video_path):
    out = video_path + ".mp3"
    subprocess.run(["ffmpeg","-nostdin","-y","-protocol_whitelist","file",
                    "-format_whitelist",MEDIA_FORMATS,"-i",video_path,
                    "-vn","-ac","1","-ar","16000","-b:a","64k",out],
                   check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out


def _fail(message):
    """Back to the page, which shows the message as plain text."""
    return redirect("/?" + urlencode({"error": message}))


def _state_ok(name):
    """Check an OAuth callback belongs to a sign-in this browser started (one use)."""
    expected = session.pop(name, None)
    given = request.args.get("state", "")
    return bool(expected) and secrets.compare_digest(expected.encode(), given.encode())


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


def current_user():
    uid = session.get("uid")
    return db.get_user(uid) if uid else None


# ---------------- pages / media ----------------
@app.get("/")
def home():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/media/<name>")
def media(name):
    """Public fetch URL for queued videos (Instagram pulls from here)."""
    if not re.fullmatch(r"[0-9a-f]{20}\.mp4", name) or \
            not os.path.isfile(os.path.join(UPLOAD_DIR, name)):
        return jsonify({"error": "not found"}), 404
    return send_from_directory(UPLOAD_DIR, name, mimetype="video/mp4")


@app.get("/vendor/<path:name>")
def vendor(name):
    return send_from_directory(os.path.join(WEB_DIR, "vendor"), name)


@app.get("/api/health")
def health():
    return {"ok": True, "demo": DEMO}


# ---------------- YouTube auth ----------------
@app.get("/login")
def login():
    if DEMO:
        import demo
        session["uid"] = demo.UID
        return redirect("/")
    if request.host.startswith("127.0.0.1") and auth.base_url().startswith("http://localhost"):
        # Google returns to localhost, which does not share cookies with 127.0.0.1.
        return redirect(auth.base_url() + "/login")
    try: flow = auth.make_flow()
    except SetupError as e: return _fail(str(e))
    url, state = flow.authorization_url(access_type="offline", prompt="consent",
                                        include_granted_scopes="true")
    session["oauth_state"] = state
    return redirect(url)


@app.get("/oauth/callback")
def oauth_callback():
    if not _state_ok("oauth_state"):
        return _fail("This sign-in link has expired. Please sign in again.")
    if request.args.get("error"):
        return _fail("Google sign-in was cancelled.")
    try:
        flow = auth.make_flow(state=request.args["state"])
        flow.fetch_token(authorization_response=auth.callback_url(request.query_string.decode()))
        creds = flow.credentials
        info = auth.userinfo(creds)
        stats = channel.channel_stats(creds)
        uid = info.get("id") or (stats or {}).get("channel_id")
        db.save_user(uid, info.get("email",""), info.get("name",""),
                     (stats or {}).get("channel_id",""), (stats or {}).get("title",""),
                     creds.to_json())
        session["uid"] = uid
        return redirect("/")
    except Exception as e:
        log_exception()
        return _fail(public_message(e))


@app.post("/api/logout")
def logout():
    session.clear(); return {"ok": True}


# ---------------- TikTok auth ----------------
@app.get("/tiktok/login")
def tiktok_login():
    if not current_user(): return redirect("/")
    if not tiktok.configured():
        return _fail("TikTok keys are not set in backend/.env yet.")
    state = secrets.token_hex(12); session["tt_state"] = state
    verifier, challenge = tiktok.new_pkce_pair()
    session["tt_verifier"] = verifier
    return redirect(tiktok.auth_url(state, challenge))


@app.get("/tiktok/callback")
def tiktok_callback():
    try:
        user = current_user()
        if not user: return redirect("/")
        if not _state_ok("tt_state"):
            return _fail("This TikTok link has expired. Please connect again.")
        tok = tiktok.exchange_code(request.args.get("code", ""), session.pop("tt_verifier", ""))
        info = tiktok.display_name(tok["access_token"])
        db.save_platform(user["uid"], "tiktok", tok["access_token"],
                         tok.get("refresh_token",""),
                         _time.time() + int(tok.get("expires_in", 86400)), info)
        return redirect("/")
    except Exception as e:
        log_exception()
        return _fail(public_message(e))


# ---------------- Instagram / Meta auth ----------------
@app.get("/meta/login")
def meta_login():
    if not current_user(): return redirect("/")
    if not meta.configured():
        return _fail("Instagram keys are not set in backend/.env yet.")
    state = secrets.token_hex(12); session["mt_state"] = state
    return redirect(meta.auth_url(state))


@app.get("/meta/callback")
def meta_callback():
    try:
        user = current_user()
        if not user: return redirect("/")
        if not _state_ok("mt_state"):
            return _fail("This Instagram link has expired. Please connect again.")
        tok = meta.exchange_code(request.args.get("code", ""))
        ig = meta.find_ig_account(tok["access_token"])
        if not ig:
            return _fail("No Instagram Business account linked to a Facebook Page was found.")
        db.save_platform(user["uid"], "instagram", tok["access_token"], "",
                         _time.time() + int(tok.get("expires_in", 5184000)), ig)
        return redirect("/")
    except Exception as e:
        log_exception()
        return _fail(public_message(e))


# ---------------- me / platforms ----------------
@app.get("/api/me")
def me():
    user = current_user()
    if not user: return jsonify({"error": "not_signed_in"}), 401
    try:
        creds = auth.creds_from_json(user["token_json"])
        stats = channel.channel_stats(creds)
        db.update_token(user["uid"], creds.to_json())
        tops = channel.top_shorts(creds, stats["uploads_playlist"]) if stats else []
        plats = db.list_platforms(user["uid"])
        return jsonify({"name": user.get("name") or (stats or {}).get("title",""),
                        "channel": stats, "top": tops,
                        "platforms": {
                            "youtube": {"connected": True},
                            "tiktok": {"connected": "tiktok" in plats,
                                       "configured": tiktok.configured(),
                                       "info": plats.get("tiktok", {})},
                            "instagram": {"connected": "instagram" in plats,
                                          "configured": meta.configured(),
                                          "info": plats.get("instagram", {})}}})
    except Exception as e:
        log_exception()
        return jsonify({"error": public_message(e)}), 500


# ---------------- analyze ----------------
@app.post("/api/analyze")
def analyze():
    if not current_user(): return jsonify({"error": "not_signed_in"}), 401
    try:
        source_text = ""
        if "video" in request.files:
            f = request.files["video"]
            with tempfile.TemporaryDirectory() as tmp:
                # Fixed name: the client's file name is never used as a path.
                vp = os.path.join(tmp, "short.mp4"); f.save(vp)
                if DEMO: ap = vp
                else:
                    try: ap = _extract_audio(vp)
                    except FileNotFoundError: ap = vp  # no ffmpeg: Groq accepts small videos
                    except subprocess.SubprocessError:
                        return jsonify({"error": "Could not read any audio from that file."}), 400
                source_text = ai.transcribe(ap)
        else:
            source_text = (request.get_json(silent=True) or {}).get("topic", "").strip()
        if not source_text:
            return jsonify({"error": "Upload a Short or describe its topic."}), 400
        kw = ai.keywords_from(source_text)
        query = kw.get("search_query") or kw.get("niche") or source_text
        videos = youtube.find_similar(query, limit=20)
        if not videos:
            return jsonify({"error": f'No similar Shorts found for "{query}".'}), 404
        stats = aggregate.summarize(videos)
        gen = ai.generate_metadata(kw.get("niche", query), source_text, stats)
        return jsonify({"niche": kw.get("niche"), "search_query": query,
                        "recommendation": {"titles": gen.get("titles", []),
                                           "description": gen.get("description", ""),
                                           "hashtags": gen.get("hashtags", stats["hashtags"][:8]),
                                           "timing": stats["timing"]},
                        "evidence": {"sample_size": stats["sample_size"],
                                     "top_performers": stats["top_performers"]}})
    except Exception as e:
        log_exception()
        return jsonify({"error": public_message(e)}), 500


# ---------------- schedule ----------------
@app.post("/api/schedule")
def schedule():
    user = current_user()
    if not user: return jsonify({"error": "not_signed_in"}), 401
    path, keep_file = None, False
    try:
        f = request.files.get("video")
        if not f: return jsonify({"error": "Missing video file."}), 400
        title = request.form.get("title", "Untitled")
        description = request.form.get("description", "")
        try:
            tags = [str(t).lstrip("#") for t in json.loads(request.form.get("hashtags", "[]"))]
            platforms = list(json.loads(request.form.get("platforms", '["youtube"]')))
        except (ValueError, TypeError):
            return jsonify({"error": "hashtags and platforms must be JSON lists."}), 400
        caption = description + "\n\n" + " ".join("#" + t for t in tags)
        weekday = request.form.get("best_weekday", "")
        time_str = request.form.get("suggested_time", "")
        thumb = request.form.get("thumb", "")
        if not thumb.startswith("data:image/"): thumb = ""
        publish_iso, publish_label = next_occurrence(weekday, time_str)

        fname = f"{secrets.token_hex(10)}.mp4"
        path = os.path.join(UPLOAD_DIR, fname)
        f.save(path)

        results = {}

        if "youtube" in platforms:
            creds = auth.creds_from_json(user["token_json"])
            vid = channel.upload_scheduled(creds, path, title, description, tags, publish_iso)
            db.update_token(user["uid"], creds.to_json())
            db.add_to_queue(user["uid"], "youtube", title, description, tags,
                            publish_iso, "scheduled", vid, "", thumb)
            results["youtube"] = "scheduled"

        if "tiktok" in platforms:
            if db.get_platform(user["uid"], "tiktok"):
                db.add_to_queue(user["uid"], "tiktok", title, caption, tags,
                                publish_iso, "pending", "", fname, thumb)
                results["tiktok"] = "queued"; keep_file = True
            else:
                results["tiktok"] = "not_connected"

        if "instagram" in platforms:
            if db.get_platform(user["uid"], "instagram"):
                db.add_to_queue(user["uid"], "instagram", title, caption, tags,
                                publish_iso, "pending", "", fname, thumb)
                results["instagram"] = "queued"; keep_file = True
            else:
                results["instagram"] = "not_connected"

        return jsonify({"ok": True, "results": results,
                        "publish_at": publish_iso, "publish_label": publish_label})
    except Exception as e:
        log_exception()
        return jsonify({"error": public_message(e)}), 500
    finally:
        # Also runs when the YouTube upload fails, so videos never pile up.
        if path and not keep_file: _remove(path)


# ---------------- library ----------------
@app.get("/api/library")
def library():
    user = current_user()
    if not user: return jsonify({"error": "not_signed_in"}), 401
    now = datetime.now(ZoneInfo("UTC"))
    up_next, published = [], []
    for row in db.list_queue(user["uid"]):
        try: pub = datetime.fromisoformat(row["publish_at"].replace("Z", "+00:00"))
        except Exception: pub = now
        label = pub.astimezone(_tz()).strftime("%a · %b %d, %I:%M %p")
        url = ""
        if row["platform"] == "youtube" and row["remote_id"]:
            url = f"https://youtube.com/watch?v={row['remote_id']}"
        item = {"id": row["id"], "platform": row["platform"], "title": row["title"],
                "thumb": row["thumb"], "when": label, "url": url, "status": row["status"]}
        done = row["status"] in ("posted", "drafted") or \
               (row["platform"] == "youtube" and pub <= now)
        (published if done else up_next).append(item)
    return jsonify({"up_next": up_next, "published": published})


# ---------------- background scheduler (TikTok + Instagram) ----------------
def _remove(path):
    try: os.remove(path)
    except OSError: pass


def _post(job, acct, path):
    """Post one due job. Returns (new status, id on the platform)."""
    if job["platform"] == "tiktok":
        tok = acct["access_token"]
        if (acct.get("expires_at") or 0) < _time.time() and acct.get("refresh_token"):
            r = tiktok.refresh(acct["refresh_token"])
            tok = r["access_token"]
            db.save_platform(job["uid"], "tiktok", tok,
                             r.get("refresh_token", acct["refresh_token"]),
                             _time.time() + int(r.get("expires_in", 86400)),
                             acct.get("meta", {}))
        pid = tiktok.post_video(tok, path, job["title"])
        return ("posted" if tiktok.DIRECT_POST else "drafted"), pid
    if job["platform"] == "instagram":
        base = meta.base_url()
        if base.startswith("http://localhost"):
            raise SetupError("Instagram needs the app deployed (public BASE_URL).")
        mid = meta.publish_reel(acct["access_token"], acct["meta"].get("ig_id", ""),
                                f"{base}/media/{job['file_path']}", job["description"])
        return "posted", mid
    raise ValueError(f"unknown platform {job['platform']!r}")


def run_due_jobs():
    now_iso = datetime.now(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
    for job in db.due_pending(now_iso):
        path = os.path.join(UPLOAD_DIR, job["file_path"] or "")
        acct = db.get_platform(job["uid"], job["platform"])
        if not acct or not os.path.isfile(path):
            db.mark(job["id"], "failed"); continue
        try:
            db.mark(job["id"], *_post(job, acct, path))
        except Exception:
            log_exception()
            db.mark(job["id"], "failed")
        # Delete the video once no other pending job needs it.
        if not any(j["file_path"] == job["file_path"] for j in db.due_pending("9999")):
            _remove(path)


def scheduler_loop():
    while True:
        try: run_due_jobs()
        except Exception: log_exception()
        _time.sleep(60)


if DEMO:
    import sys, demo
    demo.install(sys.modules[__name__])
elif os.getenv("RUN_SCHEDULER", "1") == "1":
    threading.Thread(target=scheduler_loop, daemon=True).start()

if __name__ == "__main__":
    # Local only by default, debugger off: the debug console can run code, so it must
    # never be reachable from the network.
    app.run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5000")),
            debug=os.getenv("FLASK_DEBUG") == "1", use_reloader=False)
