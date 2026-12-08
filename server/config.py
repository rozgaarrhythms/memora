"""Your Memora settings: who you are, and how your saves get sorted.

Edit `memora.config.json` in the repo root (copy `memora.config.example.json`).
Every list becomes a dropdown column in your Notion database, and the AI picks
exactly one value from each list for every link you save.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT_DIR / "memora.config.json"
EXAMPLE_FILE = ROOT_DIR / "memora.config.example.json"

DEFAULTS: dict[str, Any] = {
    "owner": "me",
    "timezone": "UTC",
    "database_title": "Memora — Link Vault",
    "brands": ["Personal"],
    "ask_note": False,
    "buckets": [
        "🛠️ Tools & Apps",
        "📦 GitHub Repo / Open Source",
        "🎓 Learn / Tutorial",
        "📰 News",
        "✈️ Travel",
        "🍳 Food & Recipes",
        "💪 Health & Fitness",
        "💡 Ideas & Inspiration",
    ],
    "collections": ["Watch Later", "Try This", "Reference", "Share With Someone"],
    "lanes": ["Trend", "Evergreen"],
}


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    for f in (CONFIG_FILE, EXAMPLE_FILE):
        if f.exists():
            try:
                cfg.update({k: v for k, v in json.loads(f.read_text(encoding="utf-8")).items()
                            if v or isinstance(v, bool)})
            except Exception as e:  # a broken config should not stop the server
                print(f"[Memora] Could not read {f.name}: {e}")
            break
    return cfg


CONFIG = load_config()
OWNER: str = CONFIG["owner"]
TIMEZONE: str = CONFIG["timezone"]
DATABASE_TITLE: str = CONFIG["database_title"]
BRANDS: list[str] = list(CONFIG["brands"])  # your categories; more than one = the shortcut asks (v2)
ASK_NOTE: bool = bool(CONFIG["ask_note"])  # v2: the shortcut asks for an optional one-liner
BUCKETS: list[str] = list(CONFIG["buckets"])
COLLECTIONS: list[str] = list(CONFIG["collections"])
LANES: list[str] = list(CONFIG["lanes"])
