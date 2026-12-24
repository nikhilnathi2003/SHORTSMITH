"""Google OAuth (YouTube sign-in)."""
import os, json
from google_auth_oauthlib.flow import Flow
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from errors import SetupError

os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
]


def base_url():
    return os.getenv("BASE_URL", "http://localhost:5000").rstrip("/")


def redirect_uri():
    return os.getenv("OAUTH_REDIRECT") or (base_url() + "/oauth/callback")


if redirect_uri().startswith(("http://localhost", "http://127.0.0.1")):
    # OAuth normally insists on https; plain http is allowed for localhost only.
    os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")


def callback_url(query_string):
    """The callback as Google sent it. Built from the configured address because
    behind an https proxy the request itself arrives as http."""
    return redirect_uri() + "?" + query_string


def _client_config():
    cid = os.getenv("GOOGLE_CLIENT_ID"); cs = os.getenv("GOOGLE_CLIENT_SECRET")
    if not cid or not cs or cid.startswith("your_"):
        raise SetupError("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET not set in backend/.env")
    return {"web": {"client_id": cid, "client_secret": cs,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": [redirect_uri()]}}


def make_flow(state=None):
    return Flow.from_client_config(_client_config(), scopes=SCOPES,
                                   redirect_uri=redirect_uri(), state=state,
                                   autogenerate_code_verifier=False)


def creds_from_json(token_json):
    return Credentials.from_authorized_user_info(json.loads(token_json), SCOPES)


def youtube_service(creds):
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def userinfo(creds):
    svc = build("oauth2", "v2", credentials=creds, cache_discovery=False)
    return svc.userinfo().get().execute()
