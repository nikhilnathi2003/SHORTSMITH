"""SQLite: users, connected platform accounts, and the cross-platform queue."""
import os, sqlite3, json, time

DB = os.path.join(os.path.dirname(__file__), "app.db")


def _conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS users(
        uid TEXT PRIMARY KEY, email TEXT, name TEXT,
        channel_id TEXT, channel_title TEXT, token_json TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS platforms(
        uid TEXT, platform TEXT, access_token TEXT, refresh_token TEXT,
        expires_at REAL, meta TEXT, PRIMARY KEY (uid, platform))""")
    c.execute("""CREATE TABLE IF NOT EXISTS queue(
        id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT, platform TEXT,
        title TEXT, description TEXT, tags TEXT, publish_at TEXT,
        status TEXT, remote_id TEXT, file_path TEXT, thumb TEXT, created REAL)""")
    return c


def save_user(uid, email, name, channel_id, channel_title, token_json):
    c = _conn()
    c.execute("INSERT OR REPLACE INTO users VALUES (?,?,?,?,?,?)",
              (uid, email, name, channel_id, channel_title, token_json))
    c.commit(); c.close()


def get_user(uid):
    c = _conn()
    row = c.execute("SELECT * FROM users WHERE uid=?", (uid,)).fetchone()
    c.close()
    return dict(row) if row else None


def update_token(uid, token_json):
    c = _conn()
    c.execute("UPDATE users SET token_json=? WHERE uid=?", (token_json, uid))
    c.commit(); c.close()


def save_platform(uid, platform, access_token, refresh_token, expires_at, meta):
    c = _conn()
    c.execute("INSERT OR REPLACE INTO platforms VALUES (?,?,?,?,?,?)",
              (uid, platform, access_token, refresh_token, expires_at, json.dumps(meta or {})))
    c.commit(); c.close()


def get_platform(uid, platform):
    c = _conn()
    row = c.execute("SELECT * FROM platforms WHERE uid=? AND platform=?", (uid, platform)).fetchone()
    c.close()
    if not row:
        return None
    d = dict(row); d["meta"] = json.loads(d.get("meta") or "{}")
    return d


def list_platforms(uid):
    c = _conn()
    rows = c.execute("SELECT platform, meta FROM platforms WHERE uid=?", (uid,)).fetchall()
    c.close()
    return {r["platform"]: json.loads(r["meta"] or "{}") for r in rows}


def add_to_queue(uid, platform, title, description, tags, publish_at, status,
                 remote_id="", file_path="", thumb=""):
    c = _conn()
    c.execute("""INSERT INTO queue (uid,platform,title,description,tags,publish_at,
                 status,remote_id,file_path,thumb,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
              (uid, platform, title, description, json.dumps(tags), publish_at,
               status, remote_id, file_path, thumb, time.time()))
    c.commit(); c.close()


def list_queue(uid):
    c = _conn()
    rows = c.execute("SELECT * FROM queue WHERE uid=? ORDER BY publish_at ASC", (uid,)).fetchall()
    c.close()
    return [dict(r) for r in rows]


def due_pending(now_iso):
    c = _conn()
    rows = c.execute("SELECT * FROM queue WHERE status='pending' AND publish_at<=?",
                     (now_iso,)).fetchall()
    c.close()
    return [dict(r) for r in rows]


def mark(qid, status, remote_id=None):
    c = _conn()
    if remote_id is not None:
        c.execute("UPDATE queue SET status=?, remote_id=? WHERE id=?", (status, remote_id, qid))
    else:
        c.execute("UPDATE queue SET status=? WHERE id=?", (status, qid))
    c.commit(); c.close()
