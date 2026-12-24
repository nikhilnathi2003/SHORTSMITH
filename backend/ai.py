"""Groq: transcription, niche detection, grounded metadata generation."""
import os, json
from groq import Groq

from errors import SetupError

_client = None


def client():
    global _client
    if _client is None:
        key = os.getenv("GROQ_API_KEY")
        if not key or key.startswith("your_"):
            raise SetupError("GROQ_API_KEY is not set. Add it to backend/.env")
        _client = Groq(api_key=key)
    return _client


def transcribe(audio_path):
    with open(audio_path, "rb") as f:
        result = client().audio.transcriptions.create(
            file=(os.path.basename(audio_path), f.read()),
            model=os.getenv("WHISPER_MODEL", "whisper-large-v3-turbo"),
            response_format="text")
    return result if isinstance(result, str) else getattr(result, "text", str(result))


def _chat_json(system, user):
    resp = client().chat.completions.create(
        model=os.getenv("LLM_MODEL", "llama-3.3-70b-versatile"),
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}],
        response_format={"type": "json_object"}, temperature=0.4)
    return json.loads(resp.choices[0].message.content)


def keywords_from(text):
    return _chat_json(
        "You analyze short-form video content. Reply only with JSON.",
        f"""Here is the content of a short video (transcript or topic):
\"\"\"{text[:4000]}\"\"\"
Return JSON with:
- "niche": 2-4 word category
- "search_query": best 2-5 word phrase to find similar successful Shorts on YouTube
- "keywords": array of 5-8 keywords""")


def generate_metadata(niche, content, stats):
    hashtags = ", ".join(stats.get("hashtags", [])) or "none found"
    shape = stats.get("title_shape", {})
    winners = "\n".join(f'- "{p["title"]}" ({p["views"]:,} views)'
                        for p in stats.get("top_performers", []))
    return _chat_json(
        "You are a short-form video strategist. Mirror proven patterns from real "
        "top-performing videos. Reply only with JSON.",
        f"""Niche: {niche}
This video is about:
\"\"\"{content[:2000]}\"\"\"
REAL DATA from current top performers in this niche:
{winners or "  (none)"}
- Hashtags winners use: {hashtags}
- Titles avg {shape.get('avg_length','?')} chars; {shape.get('pct_with_number',0)}% use a number; {shape.get('pct_with_question',0)}% ask a question.
Using these patterns, return JSON with:
- "titles": 3 options (<=80 chars each, winning style)
- "description": 2-3 sentences for this specific video
- "hashtags": 6-8 hashtags favoring what winners use""")
