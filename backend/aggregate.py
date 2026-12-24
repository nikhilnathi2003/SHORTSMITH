"""Turn real top Shorts into grounded recommendations."""
import os, re
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HASHTAG_RE = re.compile(r"#(\w{2,30})")
WEEKDAYS = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]


def _tz():
    try: return ZoneInfo(os.getenv("LOCAL_TZ", "America/Toronto"))
    except Exception: return ZoneInfo("UTC")


def _hashtags(videos, top=12):
    c = Counter()
    for v in videos:
        for tag in HASHTAG_RE.findall(f"{v['title']} {v['description']}"): c[tag.lower()] += 1
        for tag in v.get("tags", []):
            t = tag.strip().lower().replace(" ", "")
            if t: c[t] += 1
    return ["#" + t for t, _ in c.most_common(top)]


def _timing(videos):
    tz = _tz(); hours, days = Counter(), Counter()
    for v in videos:
        dt = datetime.fromisoformat(v["publishedAt"].replace("Z", "+00:00")).astimezone(tz)
        hours[dt.hour] += 1; days[dt.weekday()] += 1
    if not hours: return None
    ph = hours.most_common(1)[0][0]; pd = days.most_common(1)[0][0]
    # 30 minutes before a 00:00 peak is 23:30 on the day before.
    upload_day = (pd - 1) % 7 if ph == 0 else pd
    sug = (datetime(2000,1,1,ph,0) - timedelta(minutes=30)).time()
    return {"timezone": str(tz), "best_weekday": WEEKDAYS[upload_day],
            "peak_publish_hour": f"{ph:02d}:00",
            "suggested_upload_time": sug.strftime("%H:%M"),
            "explanation": (f"Top Shorts in this niche cluster around {ph:02d}:00 on "
                            f"{WEEKDAYS[pd]}s ({tz}). Posting ~30 min earlier gives platforms "
                            f"time to index before that wave of activity."),
            "hour_histogram": {f"{h:02d}": hours.get(h, 0) for h in range(24)}}


def _title_shape(videos):
    if not videos: return {}
    lengths = [len(v["title"]) for v in videos]
    return {"avg_length": round(sum(lengths)/len(lengths)),
            "pct_with_number": round(100*sum(bool(re.search(r"\d", v["title"])) for v in videos)/len(videos)),
            "pct_with_question": round(100*sum("?" in v["title"] for v in videos)/len(videos))}


def summarize(videos):
    top = sorted(videos, key=lambda v: v["views"], reverse=True)[:6]
    return {"sample_size": len(videos), "hashtags": _hashtags(videos),
            "timing": _timing(videos), "title_shape": _title_shape(videos),
            "top_performers": [{"title": v["title"], "views": v["views"],
                                "channel": v["channel"],
                                "url": f"https://www.youtube.com/watch?v={v['id']}"} for v in top]}
