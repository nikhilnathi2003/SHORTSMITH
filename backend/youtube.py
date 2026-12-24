"""YouTube Data API search with SQLite caching (quota-friendly)."""
import os, re, json, time, sqlite3, requests

from errors import SetupError

API_ROOT = "https://www.googleapis.com/youtube/v3"
DB_PATH = os.path.join(os.path.dirname(__file__), "cache.db")
SEARCH_TTL = VIDEO_TTL = 24 * 3600


def _db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS search_cache (query TEXT PRIMARY KEY, ids TEXT, ts REAL)")
    conn.execute("CREATE TABLE IF NOT EXISTS video_cache (vid TEXT PRIMARY KEY, data TEXT, ts REAL)")
    return conn


def _key():
    key = os.getenv("YOUTUBE_API_KEY")
    if not key or key.startswith("your_"):
        raise SetupError("YOUTUBE_API_KEY is not set in backend/.env")
    return key


def _dur(iso):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m: return 0
    h, mn, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mn * 60 + s


def _search_ids(query, want=40):
    norm = query.strip().lower()
    conn = _db()
    row = conn.execute("SELECT ids, ts FROM search_cache WHERE query=?", (norm,)).fetchone()
    if row and time.time() - row[1] < SEARCH_TTL:
        conn.close(); return json.loads(row[0])
    resp = requests.get(f"{API_ROOT}/search", params={
        "part": "snippet", "q": query, "type": "video", "videoDuration": "short",
        "order": "viewCount", "maxResults": min(want, 50), "key": _key()}, timeout=20)
    resp.raise_for_status()
    ids = [it["id"]["videoId"] for it in resp.json().get("items", []) if it["id"].get("videoId")]
    conn.execute("INSERT OR REPLACE INTO search_cache VALUES (?,?,?)", (norm, json.dumps(ids), time.time()))
    conn.commit(); conn.close()
    return ids


def _hydrate(ids):
    if not ids: return []
    conn = _db(); out, missing = [], []
    for vid in ids:
        row = conn.execute("SELECT data, ts FROM video_cache WHERE vid=?", (vid,)).fetchone()
        if row and time.time() - row[1] < VIDEO_TTL: out.append(json.loads(row[0]))
        else: missing.append(vid)
    for i in range(0, len(missing), 50):
        resp = requests.get(f"{API_ROOT}/videos", params={
            "part": "snippet,statistics,contentDetails",
            "id": ",".join(missing[i:i+50]), "key": _key()}, timeout=20)
        resp.raise_for_status()
        for it in resp.json().get("items", []):
            data = {"id": it["id"], "title": it["snippet"]["title"],
                    "description": it["snippet"].get("description", ""),
                    "tags": it["snippet"].get("tags", []),
                    "publishedAt": it["snippet"]["publishedAt"],
                    "channel": it["snippet"].get("channelTitle", ""),
                    "views": int(it["statistics"].get("viewCount", 0)),
                    "likes": int(it["statistics"].get("likeCount", 0)),
                    "duration": _dur(it["contentDetails"]["duration"])}
            conn.execute("INSERT OR REPLACE INTO video_cache VALUES (?,?,?)",
                         (data["id"], json.dumps(data), time.time()))
            out.append(data)
    conn.commit(); conn.close()
    return out


def find_similar(query, limit=20):
    videos = _hydrate(_search_ids(query))
    shorts = [v for v in videos if 0 < v["duration"] <= 180]
    shorts.sort(key=lambda v: v["views"], reverse=True)
    return shorts[:limit]
