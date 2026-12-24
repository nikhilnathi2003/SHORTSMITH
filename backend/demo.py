"""Demo mode (DEMO_MODE=1): run the interface without any keys.

Every external call is replaced with the sample data below. Nothing is
transcribed, generated, searched or uploaded, and the page says so. The code
that turns videos into recommendations (aggregate.py), the queue and the
interface are the real ones.
"""
import os, tempfile, time
from urllib.parse import quote

UID = "demo"

_CHANNEL = {"channel_id": "", "title": "Sample Channel", "thumb": "",
            "subs": 1200, "views": 45000, "videos": 18, "uploads_playlist": "sample"}


def _thumb(label, a, b):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 90 160">'
           f'<defs><linearGradient id="g" x2="1" y2="1"><stop stop-color="{a}"/>'
           f'<stop offset="1" stop-color="{b}"/></linearGradient></defs>'
           f'<rect width="90" height="160" fill="url(#g)"/>'
           f'<text x="45" y="62" fill="#fff" font-family="sans-serif" font-size="11" '
           f'text-anchor="middle">{label}</text></svg>')
    return "data:image/svg+xml," + quote(svg)


_TOP = [
    {"id": "", "title": "Sample: dialing in a new bag", "views": 9400, "thumb": _thumb("SAMPLE", "#ff5a3c", "#8a5cff")},
    {"id": "", "title": "Sample: 3 tamping mistakes", "views": 6100, "thumb": _thumb("SAMPLE", "#ffc857", "#ff5a3c")},
    {"id": "", "title": "Sample: latte art, slowly", "views": 3800, "thumb": _thumb("SAMPLE", "#37d39b", "#2a4fd0")},
]

# (title, views, published UTC). Invented, and named so that nobody mistakes them
# for real videos.
_VIDEOS = [
    ("Sample video 1: 3 espresso mistakes #espresso #coffee", 50000, "2026-01-02T22:10:00Z"),
    ("Sample video 2: why is my shot sour? #espresso #barista", 42000, "2026-01-02T22:40:00Z"),
    ("Sample video 3: grind size in 20 seconds #coffee #homebarista", 36000, "2026-01-09T22:05:00Z"),
    ("Sample video 4: cheap vs expensive tamper #espresso #coffeetok", 31000, "2026-01-07T21:30:00Z"),
    ("Sample video 5: 1 tip for better crema #espresso #homebarista", 24000, "2026-01-09T23:15:00Z"),
    ("Sample video 6: milk steaming basics #latteart #barista", 18000, "2026-01-04T17:20:00Z"),
    ("Sample video 7: puck prep, start to finish #espresso #coffee", 12000, "2026-01-16T22:50:00Z"),
    ("Sample video 8: is a scale worth it? #coffee #homebarista", 9000, "2026-01-13T16:00:00Z"),
]


def _find_similar(query, limit=20):
    return [{"id": f"sample-{i}", "title": t, "description": "", "tags": [],
             "publishedAt": when, "channel": "Sample", "views": v, "likes": 0,
             "duration": 30} for i, (t, v, when) in enumerate(_VIDEOS, 1)][:limit]


def _generate(niche, content, stats):
    return {"titles": ["3 espresso mistakes ruining your morning shot",
                       "Why is your espresso sour? Fix it in 20 seconds",
                       "I fixed my espresso with 1 small change"],
            "description": "Sour or bitter shot? Check these three things before you "
                           "touch the grinder. (Sample text: demo mode does not read your video.)",
            "hashtags": stats["hashtags"][:6]}


def _transcribe(path):
    time.sleep(3)  # leaves the progress screen up long enough to be seen
    return "sample transcript"


def install(app_module):
    """Swap every external call for sample data and use a throwaway database."""
    import ai, aggregate, auth, channel, db, meta, tiktok, youtube

    folder = tempfile.mkdtemp(prefix="shortsmith-demo-")
    db.DB = os.path.join(folder, "demo.db")
    app_module.UPLOAD_DIR = folder
    db.save_user(UID, "", "Sample Channel", "", "Sample Channel", "{}")

    ai.transcribe = _transcribe
    ai.keywords_from = lambda text: {"niche": "home espresso (sample)",
                                     "search_query": "home espresso"}
    ai.generate_metadata = _generate
    youtube.find_similar = _find_similar
    channel.channel_stats = lambda creds: dict(_CHANNEL)
    channel.top_shorts = lambda creds, playlist, n=6: list(_TOP)
    channel.upload_scheduled = lambda *args: ""  # no video id: nothing was uploaded
    auth.creds_from_json = lambda token_json: _NoCredentials()
    tiktok.configured = meta.configured = lambda: False

    real_summarize = aggregate.summarize

    def summarize(videos):
        stats = real_summarize(videos)
        for p in stats["top_performers"]:
            p["url"] = ""  # sample videos have no page to link to
        return stats

    aggregate.summarize = summarize


class _NoCredentials:
    def to_json(self):
        return "{}"
