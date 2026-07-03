"""
Instagram (Meta Graph API) integration.

Honest behavior notes baked into the design:
- Publishing a Reel uses Instagram's container model, and Instagram must FETCH
  the video from a public https URL. That means IG posting only works once the
  app is deployed (BASE_URL is public). On localhost the Connect flow still
  works but publishing will fail with a clear message.
- Requires an Instagram Business account linked to a Facebook Page.
- No native scheduling for API posts -> our background scheduler fires at the
  planned time.
"""
import os, time, requests

GRAPH = "https://graph.facebook.com/v21.0"


def configured():
    return bool(os.getenv("META_APP_ID")) and bool(os.getenv("META_APP_SECRET"))


def base_url():
    return os.getenv("BASE_URL", "http://localhost:5000").rstrip("/")


def redirect_uri():
    return base_url() + "/meta/callback"


def auth_url(state):
    scopes = "instagram_basic,instagram_content_publish,pages_show_list,business_management"
    return ("https://www.facebook.com/v21.0/dialog/oauth"
            f"?client_id={os.getenv('META_APP_ID')}&redirect_uri={redirect_uri()}"
            f"&state={state}&scope={scopes}")


def exchange_code(code):
    r = requests.get(f"{GRAPH}/oauth/access_token", params={
        "client_id": os.getenv("META_APP_ID"),
        "client_secret": os.getenv("META_APP_SECRET"),
        "redirect_uri": redirect_uri(), "code": code}, timeout=20)
    r.raise_for_status()
    short = r.json()["access_token"]
    r2 = requests.get(f"{GRAPH}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": os.getenv("META_APP_ID"),
        "client_secret": os.getenv("META_APP_SECRET"),
        "fb_exchange_token": short}, timeout=20)
    r2.raise_for_status()
    return r2.json()  # {access_token, expires_in?}


def find_ig_account(access_token):
    """User's pages -> first page with a linked IG business account."""
    r = requests.get(f"{GRAPH}/me/accounts",
                     params={"access_token": access_token,
                             "fields": "name,instagram_business_account{id,username,profile_picture_url}"},
                     timeout=20)
    r.raise_for_status()
    for page in r.json().get("data", []):
        ig = page.get("instagram_business_account")
        if ig:
            return {"ig_id": ig["id"], "username": ig.get("username", "instagram"),
                    "avatar": ig.get("profile_picture_url", ""), "page": page.get("name", "")}
    return None


def publish_reel(access_token, ig_id, video_url, caption):
    """Container -> poll -> publish. video_url must be publicly reachable."""
    c = requests.post(f"{GRAPH}/{ig_id}/media", data={
        "media_type": "REELS", "video_url": video_url,
        "caption": caption[:2200], "share_to_feed": "true",
        "access_token": access_token}, timeout=30)
    c.raise_for_status()
    cid = c.json()["id"]
    for _ in range(60):  # up to ~5 min of processing
        s = requests.get(f"{GRAPH}/{cid}", params={
            "fields": "status_code", "access_token": access_token}, timeout=20).json()
        code = s.get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError("Instagram could not process the video.")
        time.sleep(5)
    p = requests.post(f"{GRAPH}/{ig_id}/media_publish", data={
        "creation_id": cid, "access_token": access_token}, timeout=30)
    p.raise_for_status()
    return p.json().get("id", "")
