"""Notion Database Auto-Provisioner & Direct REST Sync for Memora.

Includes columns and page blocks for:
- Buckets, Brands, Collections, Lanes
- Virality Score (0-100) + Views / Likes / Comments breakdown
- Spoken Transcript
- Exact Scene Screenshots + Visual & Motion Style Breakdown 
- Agent-Reach GitHub Repo Discovery
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

from config import BRANDS, BUCKETS, COLLECTIONS, DATABASE_TITLE, LANES, TIMEZONE

NOTION_VERSION = "2022-06-28"


def extract_notion_id(url_or_id: str) -> str:
    """Extract a 32-hex Notion UUID from any Notion Page/Database URL or raw ID."""
    if not url_or_id:
        return ""
    cleaned = url_or_id.strip().split("?")[0].rstrip("/")
    dashed = re.findall(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", cleaned)
    if dashed:
        return dashed[-1].lower()
    raw32 = re.findall(r"[0-9a-fA-F]{32}", cleaned.replace("-", ""))
    if raw32:
        h = raw32[-1].lower()
        return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"
    return ""


def _notion_req(method: str, path: str, token: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"https://api.notion.com/v1/{path.lstrip('/')}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"Notion API {e.code}: {err_body}") from e


_COLORS = ["red", "blue", "green", "orange", "purple", "pink", "yellow", "brown", "gray", "default"]


def _opts(names: list[str]) -> list[dict[str, str]]:
    return [{"name": n, "color": _COLORS[i % len(_COLORS)]} for i, n in enumerate(names)]


def get_memora_schema_properties() -> dict[str, Any]:
    """Standard Memora Notion Database properties for Buckets, Virality, Transcript, and Visual Style."""
    return {
        "Brand": {"select": {"options": _opts(BRANDS)}},
        "Bucket": {"select": {"options": _opts(BUCKETS)}},
        "Collection": {"select": {"options": _opts(COLLECTIONS)}},
        "Lane": {"select": {"options": _opts(LANES)}},
        "Platform": {
            "select": {
                "options": [
                    {"name": "Instagram", "color": "pink"},
                    {"name": "YouTube", "color": "red"},
                    {"name": "X", "color": "default"},
                    {"name": "Reddit", "color": "orange"},
                    {"name": "GitHub", "color": "purple"},
                    {"name": "LinkedIn", "color": "blue"},
                    {"name": "TikTok", "color": "gray"},
                    {"name": "Threads", "color": "default"},
                    {"name": "Web", "color": "green"},
                ]
            }
        },
        "Status": {
            "select": {
                "options": [
                    {"name": "📥 Inbox", "color": "blue"},
                    {"name": "🧪 To Test", "color": "yellow"},
                    {"name": "✍️ Scripting", "color": "orange"},
                    {"name": "🎬 Shot / Used", "color": "green"},
                    {"name": "🗄️ Archived", "color": "gray"},
                ]
            }
        },
        "Virality Score": {"number": {"format": "number"}},
        "Virality Metrics": {"rich_text": {}},
        "Source URL": {"url": {}},
        "Extracted Tool / Repo": {"rich_text": {}},
        "Transcript": {"rich_text": {}},
        "Visual & Motion Style": {"rich_text": {}},
        "Screenshots Count": {"number": {"format": "number"}},
        "AI Summary": {"rich_text": {}},
        "Content Idea": {"rich_text": {}},
        "My Note": {"rich_text": {}},
        "Creator": {"rich_text": {}},
        "Date Added": {"date": {}},
    }


def _date_added(saved_at: str | None) -> dict[str, Any]:
    """Notion date for when the link was shared, in your time zone (memora.config.json)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    try:
        dt = datetime.fromisoformat(saved_at) if saved_at else datetime.now(timezone.utc)
    except ValueError:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return {"date": {"start": dt.astimezone(ZoneInfo(TIMEZONE)).isoformat(timespec="seconds")}}


def ensure_notion_database(token: str, page_or_db_url: str) -> dict[str, str]:
    target_id = extract_notion_id(page_or_db_url)
    if not target_id:
        raise ValueError("Could not extract a valid 32-character Notion Page or Database ID from the link provided.")

    try:
        db_info = _notion_req("GET", f"/databases/{target_id}", token)
        props = db_info.get("properties", {})
        title_prop = "Title"
        for k, v in props.items():
            if v.get("type") == "title":
                title_prop = k
                break
        missing_props = {
            k: v for k, v in get_memora_schema_properties().items() if k not in props
        }
        if missing_props:
            _notion_req("PATCH", f"/databases/{target_id}", token, {"properties": missing_props})
        return {
            "database_id": target_id,
            "title_property": title_prop,
            "url": db_info.get("url", f"https://www.notion.so/{target_id.replace('-', '')}"),
            "mode": "existing_database",
        }
    except Exception:
        pass

    create_props = {"Title": {"title": {}}, **get_memora_schema_properties()}
    created = _notion_req(
        "POST",
        "/databases",
        token,
        {
            "parent": {"type": "page_id", "page_id": target_id},
            "icon": {"type": "emoji", "emoji": "🧠"},
            "title": [{"type": "text", "text": {"content": DATABASE_TITLE}}],
            "is_inline": True,
            "properties": create_props,
        },
    )
    return {
        "database_id": created["id"],
        "title_property": "Title",
        "url": created.get("url", ""),
        "mode": "created_new_database",
    }


def save_item_to_notion(
    token: str,
    database_id: str,
    item: dict[str, Any],
    title_property: str = "Title",
    lan_base_url: str = "http://localhost:8787",
) -> str:
    db_id = extract_notion_id(database_id) or database_id

    props: dict[str, Any] = {
        title_property: {
            "title": [{"text": {"content": (item.get("title") or "Untitled Link")[:100]}}]
        },
        "Date Added": _date_added(item.get("saved_at")),
        "Brand": {"select": {"name": item.get("brand") or BRANDS[0]}},
        "Bucket": {"select": {"name": item.get("bucket") or BUCKETS[0]}},
        "Collection": {"select": {"name": item.get("collection") or COLLECTIONS[0]}},
        "Lane": {"select": {"name": item.get("lane") or LANES[0]}},
        "Platform": {"select": {"name": item.get("platform") or "Web"}},
        "Status": {"select": {"name": item.get("status") or "📥 Inbox"}},
        "Virality Score": {"number": int(item.get("virality_score") or 0)},
        "Virality Metrics": {
            "rich_text": [{"text": {"content": (item.get("virality_display") or "")[:1900]}}]
        },
        "Transcript": {
            "rich_text": [{"text": {"content": (item.get("transcript") or "")[:1900]}}]
        },
        "Visual & Motion Style": {
            "rich_text": [{"text": {"content": (item.get("visual_style") or "")[:1900]}}]
        },
        "Screenshots Count": {"number": int(item.get("screenshot_count") or 0)},
        "AI Summary": {
            "rich_text": [{"text": {"content": (item.get("summary") or "")[:1900]}}]
        },
        "Content Idea": {
            "rich_text": [{"text": {"content": (item.get("hook_idea") or "")[:1900]}}]
        },
        "My Note": {
            "rich_text": [{"text": {"content": (item.get("note") or "")[:1900]}}]
        },
        "Creator": {
            "rich_text": [{"text": {"content": (item.get("author") or "")[:500]}}]
        },
        "Extracted Tool / Repo": {
            "rich_text": [{"text": {"content": (item.get("extracted_tool") or "")[:1000]}}]
        },
    }
    if item.get("url"):
        props["Source URL"] = {"url": item["url"]}

    children: list[dict[str, Any]] = [
        {
            "object": "block",
            "type": "callout",
            "callout": {
                "icon": {"type": "emoji", "emoji": "🔥"},
                "rich_text": [
                    {
                        "type": "text",
                        "text": {
                            "content": (
                                f"Bucket: {item.get('bucket')}  |  Virality: {item.get('virality_display')}  |  "
                                f"Collection: {item.get('collection')} ({item.get('lane')})"
                            )
                        },
                    }
                ],
            },
        },
    ]

    if item.get("url"):
        children.append(
            {
                "object": "block",
                "type": "bookmark",
                "bookmark": {"url": item["url"]},
            }
        )

    if item.get("extracted_tool"):
        gh_info = item.get("github_repo_info") or {}
        star_str = f" (⭐ {gh_info.get('stars')} stars — {gh_info.get('description', '')})" if gh_info.get("stars") else ""
        children.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [
                        {"type": "text", "text": {"content": "📦 Discovered GitHub Repo / Tool: "}},
                        {
                            "type": "text",
                            "text": {
                                "content": item["extracted_tool"] + star_str,
                                "link": {"url": item["extracted_tool"]} if item["extracted_tool"].startswith("http") else None,
                            },
                        },
                    ]
                },
            }
        )

    if item.get("visual_style"):
        children.append(
            {
                "object": "block",
                "type": "heading_3",
                "heading_3": {"rich_text": [{"type": "text", "text": {"content": "🎬 Visual, Camera & Motion Breakdown"}}]},
            }
        )
        children.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{"type": "text", "text": {"content": item["visual_style"][:1900]}}]
                },
            }
        )

    if item.get("screenshots"):
        shot_lines = [
            f"[{s['timestamp_sec']}s] {lan_base_url}{s['url']} ({s['path']})"
            for s in item["screenshots"][:16]
        ]
        children.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [
                        {
                            "type": "text",
                            "text": {
                                "content": f"🖼️ Extracted {len(item['screenshots'])} Scene Screenshots:\n" + "\n".join(shot_lines)[:1800]
                            },
                        }
                    ]
                },
            }
        )

    if item.get("transcript"):
        children.append(
            {
                "object": "block",
                "type": "heading_3",
                "heading_3": {"rich_text": [{"type": "text", "text": {"content": "🎙️ Spoken Transcript"}}]},
            }
        )
        children.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{"type": "text", "text": {"content": item["transcript"][:1900]}}]
                },
            }
        )

    if item.get("summary"):
        children.append(
            {
                "object": "block",
                "type": "heading_3",
                "heading_3": {"rich_text": [{"type": "text", "text": {"content": "💡 AI Summary & Content Idea"}}]},
            }
        )
        children.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{"type": "text", "text": {"content": item["summary"][:1900]}}]
                },
            }
        )

    if item.get("hook_idea"):
        children.append(
            {
                "object": "block",
                "type": "quote",
                "quote": {
                    "rich_text": [{"type": "text", "text": {"content": item["hook_idea"][:1900]}}]
                },
            }
        )

    try:
        res = _notion_req(
            "POST",
            "/pages",
            token,
            {
                "parent": {"database_id": db_id},
                "properties": props,
                "children": children,
            },
        )
        return res.get("url", "")
    except RuntimeError as e:
        if title_property == "Title" and "is not a property that exists" in str(e):
            db_info = _notion_req("GET", f"/databases/{db_id}", token)
            real_title = "Name"
            for k, v in db_info.get("properties", {}).items():
                if v.get("type") == "title":
                    real_title = k
                    break
            props[real_title] = props.pop("Title")
            res = _notion_req(
                "POST",
                "/pages",
                token,
                {
                    "parent": {"database_id": db_id},
                    "properties": props,
                    "children": children,
                },
            )
            return res.get("url", "")
        raise
