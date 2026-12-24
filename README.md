# ShortSmith

Upload a YouTube Short and get a title, description, hashtags and posting time based on
Shorts that are already doing well in the same niche, then schedule it in one click.

![Demo of ShortSmith running on sample data](docs/demo.gif)

*Recorded in demo mode: the channel, videos and texts are sample data.
[Watch as video](docs/demo.mp4)*

An early prototype, built with Flask, the YouTube Data API and Groq (Whisper + Llama).
It is a separate project from ShortsSmith.

## Try it without any keys

Tested with Python 3.13 on Linux.

```bash
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r backend/requirements.txt

cd backend
DEMO_MODE=1 python app.py           # PowerShell: $env:DEMO_MODE=1; python app.py
```

Open http://localhost:5000 and click **Open the demo**. Every external call is replaced
with labelled sample data ([`demo.py`](backend/demo.py)): your video is not analysed and
nothing is uploaded.

## How it works

1. ffmpeg extracts the audio and Whisper (on Groq) transcribes it.
2. Llama names the niche and writes a YouTube search query.
3. The YouTube Data API returns the most-viewed short videos for that query. Results are
   cached in SQLite for 24 hours, so repeating a niche costs no quota.
4. Plain Python counts the hashtags, title patterns and publishing times of those videos
   ([`aggregate.py`](backend/aggregate.py)). No language model is involved in this step.
5. Llama writes three titles, a description and hashtags from those numbers. The videos
   they are based on are listed under the result.
6. When you confirm, the video is uploaded to YouTube as private with a publish time, and
   YouTube publishes it. TikTok and Instagram have no scheduling, so a background thread
   posts to them at the planned time.

## Run it with your own keys

```bash
cd backend
cp .env.example .env                # then fill in the keys
python app.py
```

| Variable | Where to get it |
|---|---|
| `GROQ_API_KEY` | https://console.groq.com/keys |
| `YOUTUBE_API_KEY` | Google Cloud Console: enable "YouTube Data API v3", then Credentials, API key |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google Cloud Console: Credentials, OAuth client ID, Web application. Redirect URI: `http://localhost:5000/oauth/callback` |
| `SECRET_KEY` | Any long random string. The command is in `.env.example` |
| `TIKTOK_*`, `META_*` (optional) | developers.tiktok.com, developers.facebook.com |

[`.env.example`](backend/.env.example) lists every setting. Install
[ffmpeg](https://ffmpeg.org/download.html) too, for the audio step.

| Platform | What you need |
|---|---|
| YouTube | The Google keys above |
| TikTok | Your own TikTok developer app. Videos go to your drafts until TikTok has audited the app |
| Instagram | A Meta app, an Instagram Business account, and the app deployed on a public https address, because Instagram downloads the video from it |

## Security

- The server listens on `127.0.0.1` and the debugger is off unless you change that in `.env`.
- Each OAuth sign-in is tied to the browser that started it by a single-use `state`.
- No cross-origin access. Session cookies are `HttpOnly` and `SameSite=Lax`, and `Secure`
  when `BASE_URL` is https.
- Uploaded file names are never used as paths, and ffmpeg accepts only real media files.
- API errors are cleaned before they reach the page or the log, because the original
  messages contain keys.
- Text from YouTube, the language model and the server is escaped before it is displayed.

`tests/test_security.py` covers these on the server side.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests block all network access and replace the external APIs with fakes, so they check
this app's logic, not whether the real services still answer the same way.

## Limitations

- **Popular is not the same as well timed.** The posting time is when top videos were
  published. The best hour and the best weekday are counted separately, from at most 20
  videos, and say nothing about when your own audience is online.
- The search returns the most-viewed videos of all time for the query, not this week's.
- YouTube search uses a lot of the free daily API quota.
- Access tokens are stored unencrypted in `backend/app.db`. Fine on your own computer, not
  for a public service.
- `python app.py` starts Flask's development server. For a deployment, use a production
  server with a single process, because each process would start its own posting thread.
- Videos waiting for Instagram can be downloaded by anyone who has their random address.

## Project structure

```
backend/
├── app.py           # routes and the background posting thread
├── ai.py            # Groq: transcription and text generation
├── youtube.py       # YouTube search with a 24-hour cache
├── aggregate.py     # hashtags, title patterns and timing from real videos
├── auth.py          # Google sign-in
├── channel.py       # channel statistics and scheduled upload
├── tiktok.py        # TikTok sign-in and posting
├── meta.py          # Instagram sign-in and posting
├── db.py            # SQLite: users, connected platforms, queue
├── errors.py        # removes secrets from error messages
├── demo.py          # sample data for demo mode
└── web/             # the interface (one HTML page and three.js)
docs/                # demo video and screenshot
tests/
```
