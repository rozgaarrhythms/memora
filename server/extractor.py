"""Memora Deep Link Extractor, Video Transcriber, Frame Screenshotter, Virality Scorer & AI Auto-Bucketer.

Integrates:
1. Spoken Transcript extraction (youtube-transcript-api + yt-dlp + faster-whisper)
2. Scene screenshots (ffmpeg keyframes) for a visual/editing style breakdown
3. Virality Score & Metrics (views, likes, comments, engagement rate -> 0-100 Virality Score)
4. GitHub repo discovery (Jina Reader + optional `gh search repos`), even when creators hide links behind "Comment REPO"
"""
from __future__ import annotations

import base64
import html
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from config import BRANDS, BUCKETS, COLLECTIONS, LANES, OWNER  # noqa: E402

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
FFMPEG_BIN = "/opt/homebrew/bin/ffmpeg" if Path("/opt/homebrew/bin/ffmpeg").exists() else "ffmpeg"
FFPROBE_BIN = "/opt/homebrew/bin/ffprobe" if Path("/opt/homebrew/bin/ffprobe").exists() else "ffprobe"
GH_BIN = "/opt/homebrew/bin/gh" if Path("/opt/homebrew/bin/gh").exists() else "gh"

_fw_model = None
_fw_lock = threading.Lock()


def get_whisper_model():
    global _fw_model
    with _fw_lock:
        if _fw_model is None:
            from faster_whisper import WhisperModel  # type: ignore

            _fw_model = WhisperModel("tiny", device="cpu", compute_type="int8")
    return _fw_model


def detect_platform(url: str) -> str:
    u = url.lower()
    if re.search(r"instagram\.com|instagr\.am", u):
        return "Instagram"
    if re.search(r"youtube\.com|youtu\.be", u):
        return "YouTube"
    if re.search(r"twitter\.com|x\.com", u):
        return "X"
    if re.search(r"reddit\.com|redd\.it", u):
        return "Reddit"
    if re.search(r"github\.com", u):
        return "GitHub"
    if re.search(r"linkedin\.com", u):
        return "LinkedIn"
    if re.search(r"tiktok\.com", u):
        return "TikTok"
    if re.search(r"threads\.net", u):
        return "Threads"
    return "Web"


def extract_urls_from_text(text: str) -> list[str]:
    if not text:
        return []
    found = re.findall(r"https?://[^\s<>\"')\]}]+", text)
    cleaned = []
    for u in found:
        u = u.rstrip(".,;:!?)")
        if u not in cleaned:
            cleaned.append(u)
    return cleaned


def extract_youtube_id(url: str) -> str | None:
    for p in (
        r"youtube\.com/shorts/([a-zA-Z0-9_-]{11})",
        r"youtube\.com/watch\?v=([a-zA-Z0-9_-]{11})",
        r"youtu\.be/([a-zA-Z0-9_-]{11})",
    ):
        m = re.search(p, url)
        if m:
            return m.group(1)
    return None


def compute_virality(views: int, likes: int, comments: int, reposts: int = 0) -> dict[str, Any]:
    """Compute a 0-100 Virality Score and formatted metrics breakdown."""
    views = max(0, int(views or 0))
    likes = max(0, int(likes or 0))
    comments = max(0, int(comments or 0))
    reposts = max(0, int(reposts or 0))

    # If only likes/comments are exposed (e.g. Instagram sometimes hides view_count on web):
    effective_views = views if views > 0 else (likes * 18 + comments * 60)
    engagement_num = likes + (comments * 3) + (reposts * 4)
    engagement_rate = (engagement_num / effective_views * 100.0) if effective_views > 0 else 0.0

    if effective_views == 0 and likes == 0 and comments == 0:
        return {
            "score": 0,
            "tier": "Unranked (No Public Metrics)",
            "views": 0,
            "likes": 0,
            "comments": 0,
            "reposts": 0,
            "engagement_rate": 0.0,
            "display": "Metrics hidden by platform",
        }

    # Log-scaled reach score (0-65 pts) + engagement velocity score (0-35 pts)
    reach_pts = min(65.0, math.log10(max(10, effective_views)) * 10.8)
    eng_pts = min(35.0, engagement_rate * 4.2)
    score = int(round(min(100.0, max(10.0, reach_pts + eng_pts))))

    if score >= 85:
        tier = "🔥 Viral Outlier"
    elif score >= 70:
        tier = "🚀 High Performing"
    elif score >= 50:
        tier = "📈 Solid Traction"
    else:
        tier = "🌱 Early / Niche"

    def _fmt(n: int) -> str:
        if n >= 1_000_000:
            return f"{n / 1_000_000:.1f}M"
        if n >= 1_000:
            return f"{n / 1_000:.1f}K"
        return str(n)

    parts = []
    if views > 0:
        parts.append(f"{_fmt(views)} views")
    if likes > 0:
        parts.append(f"{_fmt(likes)} likes")
    if comments > 0:
        parts.append(f"{_fmt(comments)} comments")
    if reposts > 0:
        parts.append(f"{_fmt(reposts)} shares")

    display = f"{score}/100 ({tier}) — " + (", ".join(parts) if parts else "N/A")
    return {
        "score": score,
        "tier": tier,
        "views": views,
        "likes": likes,
        "comments": comments,
        "reposts": reposts,
        "engagement_rate": round(engagement_rate, 2),
        "display": display,
    }


def search_github_via_agent_reach(query: str) -> list[dict[str, Any]]:
    """Use agent-reach's active GitHub backend (`gh search repos`) to find any GitHub repo mentioned in a Reel/Tweet/Short."""
    query = re.sub(r"[^\w\s.-]", " ", query or "").strip()
    if not query or len(query) < 2:
        return []
    try:
        out = subprocess.run(
            [
                GH_BIN,
                "search",
                "repos",
                query,
                "--sort",
                "stars",
                "--limit",
                "3",
                "--json",
                "fullName,url,description,stargazersCount",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if out.returncode == 0 and out.stdout.strip():
            return json.loads(out.stdout)
    except Exception:
        pass
    return []


def _ffprobe_duration(path: str) -> float:
    try:
        out = subprocess.run(
            [FFPROBE_BIN, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def extract_video_transcript_and_screenshots(
    url: str,
    platform: str,
    item_id: str,
    screenshots_root: Path,
) -> dict[str, Any]:
    """Download video (if social video URL), extract spoken transcript + all scene screenshots via ffmpeg."""
    result: dict[str, Any] = {
        "transcript": "",
        "screenshots": [],
        "duration": 0.0,
        "ydl_info": {},
    }

    # 1. Fast YouTube captions check first
    if platform == "YouTube":
        vid_id = extract_youtube_id(url)
        if vid_id:
            try:
                from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

                entries = YouTubeTranscriptApi().fetch(vid_id)
                result["transcript"] = " ".join(e.text for e in entries).strip()
            except Exception:
                pass

    if platform not in {"Instagram", "YouTube", "TikTok", "X", "Reddit"}:
        return result

    try:
        import yt_dlp  # type: ignore
    except Exception:
        return result

    item_shot_dir = screenshots_root / item_id
    item_shot_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        out_tmpl = os.path.join(tmpdir, "video.%(ext)s")
        base_opts: dict[str, Any] = {
            "format": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
            "outtmpl": out_tmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "merge_output_format": "mp4",
            "socket_timeout": 15,
        }

        # Try downloading video + metadata (with Chrome cookies fallback for Instagram/X/Reddit)
        info = None
        video_path = None
        attempts: list[dict[str, Any]] = [base_opts]
        for prof in ("Profile 5", "Profile 7", "Default"):
            attempts.append({**base_opts, "cookiesfrombrowser": ("chrome", prof)})
        attempts.append({**base_opts, "cookiesfrombrowser": ("safari",)})

        for opts in attempts:
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                    if info:
                        cand = ydl.prepare_filename(info)
                        if not os.path.exists(cand):
                            base = os.path.splitext(cand)[0]
                            for ext in (".mp4", ".mkv", ".webm", ".mov"):
                                if os.path.exists(base + ext):
                                    cand = base + ext
                                    break
                        if os.path.exists(cand):
                            video_path = cand
                            break
            except Exception:
                continue

        # If full video download was blocked, still try metadata-only extraction
        if not info:
            for opts in attempts:
                try:
                    with yt_dlp.YoutubeDL({**opts, "skip_download": True}) as ydl:
                        info = ydl.extract_info(url, download=False)
                        if info:
                            break
                except Exception:
                    continue

        if info:
            result["ydl_info"] = info

        if video_path and os.path.exists(video_path):
            duration = _ffprobe_duration(video_path)
            result["duration"] = duration

            # A) Extract all scene screenshots via ffmpeg (every ~2s, capped at 16 keyframes so storage & vision stay fast)
            interval = 2.0
            max_frames = 16
            if duration > 0 and (duration / interval) > max_frames:
                interval = max(1.0, duration / max_frames)

            pattern = str(item_shot_dir / "frame_%03d.jpg")
            try:
                subprocess.run(
                    [
                        FFMPEG_BIN,
                        "-i",
                        video_path,
                        "-vf",
                        f"fps=1/{interval:.2f},scale='min(720,iw)':-2",
                        "-q:v",
                        "4",
                        pattern,
                        "-y",
                        "-loglevel",
                        "error",
                    ],
                    capture_output=True,
                    timeout=60,
                )
                saved_frames = sorted(item_shot_dir.glob("frame_*.jpg"))
                result["screenshots"] = [
                    {
                        "filename": fp.name,
                        "path": str(fp),
                        "url": f"/screenshots/{item_id}/{fp.name}",
                        "timestamp_sec": round(i * interval, 1),
                    }
                    for i, fp in enumerate(saved_frames)
                ]
            except Exception:
                pass

            # B) Transcribe audio via faster-whisper if transcript not already fetched
            if not result["transcript"]:
                audio_path = os.path.join(tmpdir, "audio.mp3")
                try:
                    subprocess.run(
                        [
                            FFMPEG_BIN,
                            "-i",
                            video_path,
                            "-vn",
                            "-acodec",
                            "libmp3lame",
                            "-q:a",
                            "5",
                            audio_path,
                            "-y",
                            "-loglevel",
                            "error",
                        ],
                        capture_output=True,
                        timeout=45,
                    )
                    if os.path.exists(audio_path):
                        model = get_whisper_model()
                        segments, _ = model.transcribe(audio_path, beam_size=1)
                        result["transcript"] = " ".join(s.text.strip() for s in segments).strip()
                except Exception:
                    pass

    return result


def scrape_metadata(
    url: str,
    item_id: str = "temp",
    screenshots_root: Path | None = None,
) -> dict[str, Any]:
    """Full deep extraction:
    1. Video download, spoken transcript & exact scene screenshots (via yt-dlp + ffmpeg + faster-whisper)
    2. Engagement metrics & Virality Score (views, likes, comments, shares)
    3. Agent-Reach Jina Reader markdown + OpenGraph fallback
    """
    platform = detect_platform(url)
    title = ""
    description = ""
    author = ""
    raw_text = ""
    views = 0
    likes = 0
    comments = 0
    reposts = 0
    transcript = ""
    screenshots: list[dict[str, Any]] = []
    duration = 0.0

    if screenshots_root is not None:
        media_res = extract_video_transcript_and_screenshots(url, platform, item_id, screenshots_root)
        transcript = media_res.get("transcript") or ""
        screenshots = media_res.get("screenshots") or []
        duration = float(media_res.get("duration") or 0.0)
        info = media_res.get("ydl_info") or {}
        if info:
            title = info.get("title") or ""
            description = info.get("description") or ""
            author = info.get("uploader") or info.get("channel") or info.get("uploader_id") or ""
            views = int(info.get("view_count") or 0)
            likes = int(info.get("like_count") or 0)
            comments = int(info.get("comment_count") or 0)
            reposts = int(info.get("repost_count") or 0)

    # Agent-Reach Web Backend: Jina Reader
    if not description or len(description) < 40:
        try:
            jina_url = f"https://r.jina.ai/{url}"
            req = urllib.request.Request(
                jina_url,
                headers={
                    "User-Agent": UA,
                    "Accept": "application/json",
                    "X-Return-Format": "markdown",
                },
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
                jdata = data.get("data") or {}
                title = title or jdata.get("title") or ""
                raw_text = (jdata.get("content") or jdata.get("description") or "")[:4000]
                if not description:
                    description = raw_text[:1500]
        except Exception:
            pass

    # Parse metrics from Jina/page text if yt-dlp didn't return them (e.g. Instagram/X text metrics)
    blob_for_metrics = f"{description}\n{raw_text}"
    if likes == 0:
        m_likes = re.search(r"([\d,.]+[KkMm]?)\s*(?:likes|Likes)", blob_for_metrics)
        if m_likes:
            likes = _parse_human_num(m_likes.group(1))
    if comments == 0:
        m_comm = re.search(r"([\d,.]+[KkMm]?)\s*(?:comments|Comments)", blob_for_metrics)
        if m_comm:
            comments = _parse_human_num(m_comm.group(1))
    if views == 0:
        m_views = re.search(r"([\d,.]+[KkMm]?)\s*(?:views|Views|plays|Plays)", blob_for_metrics)
        if m_views:
            views = _parse_human_num(m_views.group(1))

    virality = compute_virality(views, likes, comments, reposts)

    combined_text = f"{title}\n{description}\n{transcript}\n{raw_text}"
    mentioned_urls = [
        u
        for u in extract_urls_from_text(combined_text)
        if u.rstrip("/") != url.rstrip("/")
        and not any(
            x in u.lower()
            for x in [
                "instagram.com/p/",
                "instagram.com/reel/",
                "cdninstagram",
                "fbcdn.net",
                "ytimg.com",
                "pbs.twimg.com",
            ]
        )
    ]
    github_urls = [u for u in mentioned_urls if "github.com" in u.lower()]
    if "github.com" in url.lower() and url not in github_urls:
        github_urls.insert(0, url)

    return {
        "url": url,
        "platform": platform,
        "title": title[:200].strip(),
        "description": description[:2000].strip(),
        "author": author[:100].strip(),
        "raw_text": raw_text[:3000].strip(),
        "transcript": transcript[:6000].strip(),
        "screenshots": screenshots,
        "duration": duration,
        "virality": virality,
        "mentioned_urls": mentioned_urls[:5],
        "github_urls": github_urls[:3],
    }


def _parse_human_num(val: str) -> int:
    try:
        s = val.strip().upper().replace(",", "")
        mult = 1.0
        if s.endswith("M"):
            mult = 1_000_000.0
            s = s[:-1]
        elif s.endswith("K"):
            mult = 1_000.0
            s = s[:-1]
        return int(float(s) * mult)
    except Exception:
        return 0


def ai_categorize(
    meta: dict[str, Any],
    brand: str = "",
    note: str = "",
    gemini_api_key: str = "",
) -> dict[str, Any]:
    """Use a local Ollama model (Gemini as a fallback) to:
    1. Auto-bucket the link
    2. Describe the visual/editing style from the screenshots
    3. Identify any mentioned tool/repo name so agent-reach (`gh search repos`) can resolve the exact GitHub URL!
    """
    brand = brand or BRANDS[0]
    gemini_key = gemini_api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    virality = meta.get("virality") or compute_virality(0, 0, 0)
    screenshots = meta.get("screenshots") or []

    system_prompt = f"""You are Memora, the personal link-vault assistant for {OWNER}.
Analyze the shared link, spoken transcript, caption, virality metrics, and attached video keyframes (if any).

Available Buckets (choose EXACTLY ONE):
{json.dumps(BUCKETS, ensure_ascii=False)}

Available Collections (choose EXACTLY ONE):
{json.dumps(COLLECTIONS, ensure_ascii=False)}

Available Lanes (choose EXACTLY ONE):
{json.dumps(LANES, ensure_ascii=False)}

Return ONLY a valid JSON object with these exact keys:
{{
  "title": "Crisp, searchable title (max 80 chars, name the tool/repo/topic clearly)",
  "bucket": "Exact bucket string from Available Buckets",
  "collection": "Exact string from Available Collections",
  "lane": "Exact string from Available Lanes",
  "extracted_tool": "Full URL of any GitHub repo or tool if explicitly present, else empty string",
  "github_search_query": "If this post talks about an open-source project, GitHub repo, or AI tool (even if the link isn't in the caption), provide a 2-4 word GitHub search query (e.g. 'browser-use web agent'), else empty string",
  "author": "Creator handle or author name",
  "summary": "2-3 crisp sentences summarizing the core topic from the transcript & caption and why it matters for {brand}.",
  "visual_style_breakdown": "Visual, editing & motion breakdown: camera framing, pacing/cuts, on-screen text/caption style, color/lighting, B-roll or screen-recording layout, and motion transitions.",
  "hook_idea": "One punchy line: an idea for your own post inspired by this one."
}}"""

    user_prompt = f"""Brand: {brand}
User Note: {note or '(None)'}
URL: {meta.get('url')}
Platform: {meta.get('platform')}
Creator: {meta.get('author')}
Virality Metrics: {virality.get('display')}
Page Title: {meta.get('title')}
Spoken Transcript: {meta.get('transcript')[:3500] or '(No audio transcript)'}
Caption / Description: {meta.get('description')[:1500]}
Mentioned URLs: {', '.join(meta.get('mentioned_urls', []))}
Extracted Page Content: {meta.get('raw_text')[:1500]}"""

    parts: list[dict[str, Any]] = [{"text": user_prompt}]

    # Attach up to 6 sampled keyframes to Gemini 3 Flash so it analyzes the exact visual/motion style!
    if screenshots:
        step = max(1, len(screenshots) // 6)
        sampled = screenshots[::step][:6]
        for shot in sampled:
            fp = Path(shot["path"])
            if fp.exists():
                try:
                    b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
                    parts.append({"inlineData": {"mimeType": "image/jpeg", "data": b64}})
                except Exception:
                    pass

    parsed: dict[str, Any] = {}

    # 1. Primary Unlimited Local AI: Ollama (`gemma4:e4b` multimodal when screenshots exist, `qwen3:4b-instruct` for fast text)
    ollama_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    ollama_models = ["gemma4:e4b", "qwen3:4b-instruct"] if screenshots else ["qwen3:4b-instruct", "gemma4:e4b"]
    for o_model in ollama_models:
        try:
            msg: dict[str, Any] = {"role": "user", "content": user_prompt}
            if screenshots and "gemma4" in o_model:
                imgs_b64 = [p["inlineData"]["data"] for p in parts[1:] if isinstance(p, dict) and "inlineData" in p]
                if imgs_b64:
                    msg["images"] = imgs_b64[:4]
            o_payload = {
                "model": o_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    msg,
                ],
                "format": "json",
                "stream": False,
                "options": {"temperature": 0.2},
            }
            req = urllib.request.Request(
                f"{ollama_url}/api/chat",
                data=json.dumps(o_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                text_out = result.get("message", {}).get("content", "")
                start = text_out.find("{")
                end = text_out.rfind("}")
                parsed = json.loads(text_out[start : end + 1] if start != -1 and end != -1 else text_out)
                if parsed:
                    break
        except Exception:
            continue

    # 2. Cloud Fallback: Gemini Flash Lite (`gemini-flash-lite-latest` -> `gemini-3.5-flash-lite`)
    if not parsed and gemini_key:
        for model in ("gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3-flash-preview"):
            try:
                api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
                payload = {
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": parts}],
                    "generationConfig": {
                        "temperature": 0.2,
                        "responseMimeType": "application/json",
                    },
                }
                req = urllib.request.Request(
                    api_url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
                    text_out = result["candidates"][0]["content"]["parts"][0]["text"]
                    start = text_out.find("{")
                    end = text_out.rfind("}")
                    parsed = json.loads(text_out[start : end + 1] if start != -1 and end != -1 else text_out)
                    break
            except Exception:
                continue

    # Resolve GitHub repo via Agent-Reach (`gh search repos`) if not already a direct URL!
    extracted_tool = parsed.get("extracted_tool") or (meta["github_urls"][0] if meta.get("github_urls") else "")
    github_repo_info = None
    gh_query = (parsed.get("github_search_query") or "").strip()

    if not extracted_tool and gh_query:
        repos = search_github_via_agent_reach(gh_query)
        if repos:
            top = repos[0]
            extracted_tool = top.get("url") or ""
            github_repo_info = {
                "full_name": top.get("fullName"),
                "url": top.get("url"),
                "stars": top.get("stargazersCount"),
                "description": top.get("description"),
            }
    elif "github.com/" in (extracted_tool or ""):
        # Enrich star count via gh search if possible
        m_repo = re.search(r"github\.com/([\w.-]+/[\w.-]+)", extracted_tool)
        if m_repo:
            repos = search_github_via_agent_reach(m_repo.group(1))
            if repos:
                top = repos[0]
                github_repo_info = {
                    "full_name": top.get("fullName"),
                    "url": top.get("url"),
                    "stars": top.get("stargazersCount"),
                    "description": top.get("description"),
                }

    bucket = parsed.get("bucket")
    if bucket not in BUCKETS:
        gh_bucket = next((b for b in BUCKETS if "github" in b.lower()), None)
        bucket = gh_bucket if (gh_bucket and extracted_tool and "github.com" in extracted_tool) else BUCKETS[0]
    collection = parsed.get("collection")
    if collection not in COLLECTIONS:
        collection = COLLECTIONS[0]
    lane = parsed.get("lane") if parsed.get("lane") in LANES else LANES[0]

    title = (parsed.get("title") or meta.get("title") or f"{meta.get('platform')} Saved Link")[:100]
    visual_style = parsed.get("visual_style_breakdown") or (
        f"Extracted {len(screenshots)} keyframes for visual/motion reference." if screenshots else "Static / text post."
    )

    return {
        "title": title,
        "brand": brand or BRANDS[0],
        "bucket": bucket,
        "collection": collection,
        "lane": lane,
        "platform": meta.get("platform") or "Web",
        "extracted_tool": extracted_tool or "",
        "github_repo_info": github_repo_info,
        "author": parsed.get("author") or meta.get("author") or "",
        "summary": (parsed.get("summary") or meta.get("description") or "Saved via Memora.")[:1800],
        "transcript": meta.get("transcript") or "",
        "visual_style": visual_style[:1800],
        "screenshots": screenshots,
        "screenshot_count": len(screenshots),
        "virality": virality,
        "virality_score": virality["score"],
        "virality_display": virality["display"],
        "hook_idea": (parsed.get("hook_idea") or "")[:500],
        "note": note or "",
    }
