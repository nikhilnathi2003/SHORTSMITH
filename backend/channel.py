"""Authenticated YouTube: channel stats, top Shorts, scheduled upload."""
import re
from googleapiclient.http import MediaFileUpload
from auth import youtube_service


def _dur(iso):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m: return 0
    h, mn, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mn * 60 + s


def channel_stats(creds):
    yt = youtube_service(creds)
    r = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    if not r.get("items"): return None
    it = r["items"][0]
    return {"channel_id": it["id"], "title": it["snippet"]["title"],
            "thumb": it["snippet"]["thumbnails"]["default"]["url"],
            "subs": int(it["statistics"].get("subscriberCount", 0)),
            "views": int(it["statistics"].get("viewCount", 0)),
            "videos": int(it["statistics"].get("videoCount", 0)),
            "uploads_playlist": it["contentDetails"]["relatedPlaylists"]["uploads"]}


def top_shorts(creds, uploads_playlist, n=6):
    yt = youtube_service(creds)
    pl = yt.playlistItems().list(part="contentDetails", playlistId=uploads_playlist,
                                 maxResults=30).execute()
    ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    if not ids: return []
    out = []
    for i in range(0, len(ids), 50):
        vr = yt.videos().list(part="snippet,statistics,contentDetails",
                              id=",".join(ids[i:i+50])).execute()
        for v in vr.get("items", []):
            if 0 < _dur(v["contentDetails"]["duration"]) <= 180:
                out.append({"id": v["id"], "title": v["snippet"]["title"],
                            "views": int(v["statistics"].get("viewCount", 0)),
                            "thumb": v["snippet"]["thumbnails"].get("medium", {}).get("url", "")})
    out.sort(key=lambda x: x["views"], reverse=True)
    return out[:n]


def upload_scheduled(creds, file_path, title, description, tags, publish_at_iso):
    yt = youtube_service(creds)
    body = {"snippet": {"title": title[:100], "description": description,
                        "tags": tags, "categoryId": "22"},
            "status": {"privacyStatus": "private", "publishAt": publish_at_iso,
                       "selfDeclaredMadeForKids": False}}
    media = MediaFileUpload(file_path, chunksize=-1, resumable=True, mimetype="video/*")
    resp = yt.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    return resp["id"]
