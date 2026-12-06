"""Memora Local Server, Deep Video/Transcript/Screenshot Extractor, Notion Auto-Provisioner & iOS Shortcut Host."""
from __future__ import annotations

import hmac
import json
import os
import socket
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

MEMORA_KEY_FILE = Path.home() / ".memora" / "key"


def _load_memora_key() -> str:
    try:
        return MEMORA_KEY_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        return ""

SERVER_DIR = Path(__file__).resolve().parent
ROOT_DIR = SERVER_DIR.parent
DATA_DIR = ROOT_DIR / "data"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
SHORTCUT_DIR = ROOT_DIR / "ios-shortcut"
SHORTCUT_FILE = SHORTCUT_DIR / "dist" / "Save to Memora.shortcut"
STATIC_DIR = SERVER_DIR / "static"
VAULT_FILE = DATA_DIR / "memora_vault.json"
ENV_FILE = ROOT_DIR / ".env"

sys.path.insert(0, str(SERVER_DIR))

from config import BRANDS, BUCKETS, COLLECTIONS, LANES  # noqa: E402
from extractor import ai_categorize, scrape_metadata  # noqa: E402
from notion_sync import ensure_notion_database, save_item_to_notion  # noqa: E402


def load_env_files() -> None:
    for candidate in [ENV_FILE]:
        if candidate.exists():
            for line in candidate.read_text(errors="ignore").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if v and not v.startswith("your_"):
                        os.environ.setdefault(k, v)


def save_env_vars(updates: dict[str, str]) -> None:
    existing: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(errors="ignore").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                existing[k.strip()] = v.strip()
    for k, v in updates.items():
        if v is not None:
            existing[k] = v
            os.environ[k] = v
    lines = [f"{k}={v}" for k, v in existing.items()]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def read_vault() -> list[dict[str, Any]]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not VAULT_FILE.exists():
        return []
    try:
        return json.loads(VAULT_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def append_vault(entry: dict[str, Any]) -> None:
    items = read_vault()
    items.insert(0, entry)
    VAULT_FILE.write_text(json.dumps(items[:500], indent=2, ensure_ascii=False), encoding="utf-8")


class MemoraHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"[Memora] {fmt % args}\n")

    def _is_remote_request(self) -> bool:
        return bool(self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For"))

    def _authorized_remote(self) -> bool:
        if not self._is_remote_request():
            return True
        expected = _load_memora_key()
        given = (self.headers.get("X-Memora-Key") or "").strip()
        return bool(expected) and hmac.compare_digest(given, expected)

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Memora-Key")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Memora-Key")
        self.end_headers()

    def do_GET(self) -> None:
        if not self._authorized_remote():
            self._send_json({"ok": False, "error": "Forbidden"}, status=403)
            return

        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json({"ok": True, "service": "memora-local"})
            return

        if path in ("/", "/index.html", "/mobile"):
            html_file = STATIC_DIR / "index.html"
            raw = html_file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path.startswith("/screenshots/"):
            rel = path[len("/screenshots/") :]
            target = (SCREENSHOTS_DIR / rel).resolve()
            if str(target).startswith(str(SCREENSHOTS_DIR.resolve())) and target.is_file():
                raw = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self._send_json({"ok": False, "error": "Screenshot not found"}, status=404)
            return

        if path == "/api/config":
            local = self.client_address[0] in ("127.0.0.1", "::1") and not self._is_remote_request()
            lan_ip = get_lan_ip()
            port = int(os.environ.get("MEMORA_PORT", "8787"))
            notion_token = os.environ.get("NOTION_API_KEY", "")
            notion_db = os.environ.get("NOTION_DATABASE_ID", "")
            gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
            self._send_json({
                "ok": True,
                "lan_ip": lan_ip,
                "port": port,
                "lan_url": f"http://{lan_ip}:{port}",
                "notion_configured": bool(notion_token and notion_db),
                "notion_token": notion_token if local else "",
                "notion_database_id": notion_db,
                "notion_title_prop": os.environ.get("NOTION_TITLE_PROP", "Title"),
                "notion_page_url": os.environ.get("NOTION_PAGE_URL", ""),
                "gemini_configured": bool(gemini_key),
                "gemini_api_key": gemini_key if local else "",
                "brands": BRANDS,
                "buckets": BUCKETS,
                "collections": COLLECTIONS,
                "lanes": LANES,
            })
            return

        if path == "/api/items":
            self._send_json({"ok": True, "items": read_vault()})
            return

        if path in ("/shortcuts/memora", "/Save to Memora.shortcut", "/Save%20to%20Memora.shortcut"):
            sc_path = SHORTCUT_FILE
            if not sc_path.exists():
                self._send_json({"ok": False, "error": "No shortcut built yet. Run: python3 ios-shortcut/build_shortcut.py"}, status=404)
                return
            raw = sc_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", 'attachment; filename="Save to Memora.shortcut"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        self._send_json({"ok": False, "error": "Not found"}, status=404)

    def do_POST(self) -> None:
        if not self._authorized_remote():
            self._send_json({"ok": False, "error": "Forbidden"}, status=403)
            return

        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length", "0"))
        body_raw = self.rfile.read(length).decode("utf-8", "replace") if length > 0 else "{}"
        try:
            body = json.loads(body_raw) if body_raw.strip() else {}
        except Exception:
            body = {}

        if path == "/api/setup-notion":
            token = (body.get("notion_token") or os.environ.get("NOTION_API_KEY") or "").strip()
            page_url = (body.get("notion_page_url") or os.environ.get("NOTION_PAGE_URL") or "").strip()
            gemini_key = (body.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()

            if not token or not page_url:
                self._send_json(
                    {"ok": False, "error": "Please provide both your Notion Integration Token and Notion Page/Database Link."},
                    status=400,
                )
                return

            try:
                db_res = ensure_notion_database(token, page_url)
                db_id = db_res["database_id"]
                title_prop = db_res["title_property"]
                notion_url = db_res["url"]

                save_env_vars({
                    "NOTION_API_KEY": token,
                    "NOTION_DATABASE_ID": db_id,
                    "NOTION_TITLE_PROP": title_prop,
                    "NOTION_PAGE_URL": notion_url or page_url,
                    **({"GEMINI_API_KEY": gemini_key} if gemini_key else {}),
                })


                self._send_json({
                    "ok": True,
                    "database_id": db_id,
                    "title_property": title_prop,
                    "notion_url": notion_url,
                    "mode": db_res["mode"],
                    "message": "Notion database connected. Every save now lands there.",
                })
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, status=500)
            return

        if path == "/api/save":
            url = (body.get("url") or "").strip()
            brand = (body.get("brand") or BRANDS[0]).strip()
            bucket_override = (body.get("bucket") or "").strip()
            note = (body.get("note") or "").strip()
            page_title = (body.get("page_title") or "").strip()
            page_context = (body.get("page_context") or "").strip()
            run_async = bool(body.get("async"))
            # When the link was shared: queued links (Mac asleep) carry their original time from memora_online.
            received_at = (body.get("saved_at") or "").strip() or datetime.now(timezone.utc).isoformat()

            if not url:
                self._send_json({"ok": False, "error": "Missing URL"}, status=400)
                return

            def _process_and_save() -> dict[str, Any]:
                item_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
                SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

                meta = scrape_metadata(url, item_id=item_id, screenshots_root=SCREENSHOTS_DIR)
                if page_title and not meta.get("title"):
                    meta["title"] = page_title
                if page_context and not meta.get("description"):
                    meta["description"] = page_context

                item = ai_categorize(meta, brand=brand, note=note)
                if bucket_override and bucket_override in BUCKETS:
                    item["bucket"] = bucket_override
                item["id"] = item_id
                item["url"] = url
                item["raw_caption"] = meta.get("description") or meta.get("raw_text") or ""
                item["saved_at"] = received_at

                notion_url = ""
                notion_err = ""
                token = os.environ.get("NOTION_API_KEY", "").strip()
                db_id = os.environ.get("NOTION_DATABASE_ID", "").strip()
                title_prop = os.environ.get("NOTION_TITLE_PROP", "Title").strip()
                lan_ip = get_lan_ip()
                port = int(os.environ.get("MEMORA_PORT", "8787"))

                if token and db_id:
                    try:
                        notion_url = save_item_to_notion(
                            token,
                            db_id,
                            item,
                            title_property=title_prop,
                            lan_base_url=f"http://{lan_ip}:{port}",
                        )
                    except Exception as ne:
                        notion_err = str(ne)

                item["notion_url"] = notion_url
                item["notion_error"] = notion_err
                append_vault(item)
                print(f"[Memora] ✅ Saved & Bucketed: {item.get('title')} -> {item.get('bucket')} | Notion: {notion_url or notion_err}", flush=True)
                return {
                    "ok": True,
                    "item": item,
                    "notion_url": notion_url,
                    "notion_error": notion_err,
                }

            if run_async:
                threading.Thread(target=_process_and_save, daemon=True).start()
                self._send_json({"ok": True, "status": "bucketing_in_background", "url": url})
                return

            try:
                res = _process_and_save()
                self._send_json(res)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, status=500)
            return

        if path == "/api/reveal-shortcut":
            sc_path = SHORTCUT_FILE
            try:
                subprocess.Popen(["open", "-R", str(sc_path)])
                self._send_json({"ok": True})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, status=500)
            return

        self._send_json({"ok": False, "error": "Unknown endpoint"}, status=404)


def main() -> None:
    load_env_files()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("MEMORA_PORT", "8787"))
    lan_ip = get_lan_ip()
    bind = os.environ.get("MEMORA_BIND", "127.0.0.1")
    server = ThreadingHTTPServer((bind, port), MemoraHandler)
    print(f"🧠 Memora Hub running at http://localhost:{port}" + (f" (LAN: http://{lan_ip}:{port})" if bind == "0.0.0.0" else ""))
    server.serve_forever()


if __name__ == "__main__":
    main()
