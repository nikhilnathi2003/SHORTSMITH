"""
TikTok integration (Login Kit + Content Posting API).

Honest behavior notes baked into the design:
- Uses FILE_UPLOAD inbox mode ("Creator's Draft") by default: the video lands in
  the user's TikTok inbox as a draft to finish in-app. This works BEFORE TikTok's
  content audit. After you pass the audit you can flip DIRECT_POST=True below.
- TikTok's API has no native scheduling, so timed posts are fired by our
  background scheduler at the planned moment.
- TikTok's authorize endpoint requires PKCE (code_challenge/code_verifier).
"""
import os, time, secrets, hashlib, base64, requests

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
INIT_INBOX = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
INIT_DIRECT = "https://open.tiktokapis.com/v2/post/publish/video/init/"
CREATOR_INFO = "https://open.tiktokapis.com/v2/post/publish/creator_info/query/"
USERINFO = "https://open.tiktokapis.com/v2/user/info/"

DIRECT_POST = False  # flip to True after passing TikTok's content audit
SCOPES = "user.info.basic,video.upload,video.publish"


def configured():
    return bool(os.getenv("TIKTOK_CLIENT_KEY")) and bool(os.getenv("TIKTOK_CLIENT_SECRET"))


def redirect_uri():
    return os.getenv("BASE_URL", "http://localhost:5000").rstrip("/") + "/tiktok/callback"


def new_pkce_pair():
    """Return (code_verifier, code_challenge) for TikTok's required PKCE flow."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(40)).decode().rstrip("=")
    challenge = hashlib.sha256(verifier.encode()).hexdigest()  # TikTok wants S256 as plain hex
    return verifier, challenge


def auth_url(state, code_challenge):
    return (f"{AUTH_URL}?client_key={os.getenv('TIKTOK_CLIENT_KEY')}"
            f"&scope={SCOPES}&response_type=code"
            f"&redirect_uri={redirect_uri()}&state={state}"
            f"&code_challenge={code_challenge}&code_challenge_method=S256")


def exchange_code(code, code_verifier):
    r = requests.post(TOKEN_URL, data={
        "client_key": os.getenv("TIKTOK_CLIENT_KEY"),
        "client_secret": os.getenv("TIKTOK_CLIENT_SECRET"),
        "code": code, "grant_type": "authorization_code",
        "redirect_uri": redirect_uri(),
        "code_verifier": code_verifier}, timeout=20)
    r.raise_for_status()
    return r.json()


def refresh(refresh_token):
    r = requests.post(TOKEN_URL, data={
        "client_key": os.getenv("TIKTOK_CLIENT_KEY"),
        "client_secret": os.getenv("TIKTOK_CLIENT_SECRET"),
        "grant_type": "refresh_token", "refresh_token": refresh_token}, timeout=20)
    r.raise_for_status()
    return r.json()


def display_name(access_token):
    r = requests.get(USERINFO, params={"fields": "display_name,avatar_url"},
                     headers={"Authorization": f"Bearer {access_token}"}, timeout=20)
    if r.ok:
        u = r.json().get("data", {}).get("user", {})
        return {"name": u.get("display_name", "TikTok"), "avatar": u.get("avatar_url", "")}
    return {"name": "TikTok", "avatar": ""}


def post_video(access_token, file_path, title):
    """Upload a video. Draft-to-inbox pre-audit; direct post after audit."""
    size = os.path.getsize(file_path)
    headers = {"Authorization": f"Bearer {access_token}",
               "Content-Type": "application/json; charset=UTF-8"}
    if DIRECT_POST:
        body = {"post_info": {"title": title[:150], "privacy_level": "SELF_ONLY",
                              "disable_duet": False, "disable_comment": False,
                              "disable_stitch": False},
                "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                                "chunk_size": size, "total_chunk_count": 1}}
        init = requests.post(INIT_DIRECT, json=body, headers=headers, timeout=30)
    else:
        body = {"source_info": {"source": "FILE_UPLOAD", "video_size": size,
                                "chunk_size": size, "total_chunk_count": 1}}
        init = requests.post(INIT_INBOX, json=body, headers=headers, timeout=30)
    init.raise_for_status()
    data = init.json().get("data", {})
    upload_url = data.get("upload_url")
    publish_id = data.get("publish_id", "")
    if not upload_url:
        raise RuntimeError(f"TikTok init failed: {init.text[:200]}")
    with open(file_path, "rb") as f:
        up = requests.put(upload_url, data=f, headers={
            "Content-Type": "video/mp4",
            "Content-Range": f"bytes 0-{size-1}/{size}"}, timeout=300)
    up.raise_for_status()
    return publish_id
