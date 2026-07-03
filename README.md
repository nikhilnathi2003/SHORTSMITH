# ShortSmith

Upload a Short → get a title, description, hashtags, and the best time to
post — generated from the **real** top-performing Shorts in your niche (via
the YouTube Data API), not made-up suggestions. Sign in with your YouTube
channel, see your real stats, and auto-upload with one tap. TikTok and
Instagram connections are built in and light up once you add their keys.

---

## ⚠️ Before you run this: add your own API keys

**This repo does not include any API keys — they've been removed for security.**
To run this project yourself, you need to get your own free keys and add
them to a `.env` file. Nothing will work until you do this. See **Setup**
below for exactly where to get each one.

---

## What's working right now

| Feature | Status |
|---|---|
| Upload → transcribe → analyze → generate title/description/hashtags/timing | ✅ Working |
| YouTube sign-in (OAuth) + real dashboard (subs, views, top Shorts) | ✅ Working |
| Auto-upload to YouTube (scheduled, native) | ✅ Working |
| Library (queued / published) | ✅ Working |
| TikTok connect + draft posting | 🟡 Built, requires your own TikTok developer app + audit for full auto-post |
| Instagram connect + posting | 🟡 Built, requires deployment (public HTTPS URL) to actually publish |

---

## Setup

### 1. Get your API keys (all free)

| Key | Where to get it |
|---|---|
| `GROQ_API_KEY` | https://console.groq.com/keys |
| `YOUTUBE_API_KEY` | Google Cloud Console → enable "YouTube Data API v3" → Credentials → API key |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Google Cloud Console → Credentials → OAuth client ID → Web application. Add redirect URI: `http://localhost:5000/oauth/callback` |
| `TIKTOK_CLIENT_KEY` / `TIKTOK_CLIENT_SECRET` *(optional)* | developers.tiktok.com → create app → add Login Kit + Content Posting API |
| `META_APP_ID` / `META_APP_SECRET` *(optional)* | developers.facebook.com → create Business app → add Instagram product |

### 2. Create your `.env` file

```bash
cd backend
cp .env.example .env
```
Open `.env` and paste in your keys from the table above. Leave the TikTok/Meta
lines blank if you don't have them yet — those platforms will just show
"Setup needed" in the app until you add them.

### 3. Install and run

```bash
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt   # Windows
# source venv/bin/activate && pip install -r requirements.txt   # Mac/Linux
venv\Scripts\python.exe app.py
```

Open **http://localhost:5000**, sign in with YouTube.

You'll also need **ffmpeg** installed for transcription:
`winget install ffmpeg` (Windows) · `brew install ffmpeg` (Mac) ·
`sudo apt install ffmpeg` (Linux)

---

## How it works

1. Upload a Short → ffmpeg extracts audio → Groq Whisper transcribes it.
2. Groq Llama reads the transcript → detects the niche + a search query.
3. YouTube Data API pulls the current top Shorts for that query (cached
   locally so repeat niches cost zero extra quota).
4. Real hashtags, title patterns, and publish times are aggregated from
   those actual top performers.
5. Llama writes a title/description/hashtags that mirror what's working,
   plus a suggested upload time — every claim is traceable to the real
   videos shown in "What this is based on."
6. On confirmation, the Short is uploaded to YouTube as private+scheduled;
   YouTube itself publishes it at the planned time (works even if your
   computer is off). TikTok/Instagram queue similarly via a background
   scheduler once connected.

## Notes

- **Quota:** YouTube's free tier is ~100 searches/day for the whole project;
  caching means repeat niches cost 0.
- **Timing** reflects when top similar Shorts were posted — a strong proxy,
  not your channel's private "viewers online" data (no API exposes that).
- **TikTok:** unreviewed apps post to your TikTok drafts, not live, until
  you pass TikTok's content audit.
- **Instagram:** requires a public HTTPS URL (deploy the app) to fetch and
  publish video — it won't work on localhost.

## Project structure
```
backend/
  app.py        - routes + background scheduler
  auth.py       - YouTube OAuth
  channel.py    - YouTube channel stats + upload
  tiktok.py     - TikTok OAuth + posting
  meta.py       - Instagram OAuth + posting
  ai.py         - Groq transcription + generation
  youtube.py    - YouTube Data API search (cached)
  aggregate.py  - turns real Shorts data into recommendations
  db.py         - users, connected platforms, upload queue
  web/index.html - the app interface
```
