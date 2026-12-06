#!/usr/bin/env python3
r"""
Builds and signs YOUR "Save to Memora" iPhone shortcut (macOS only: it uses `shortcuts sign`).

    python3 ios-shortcut/build_shortcut.py            # uses MEMORA_FRONT_URL from .env
    python3 ios-shortcut/build_shortcut.py --endpoint http://192.168.1.20:8787/api/save   # same-Wi-Fi mode

What the shortcut does on the iPhone:
- Shows up in the Share Sheet ("Save to Memora") on Instagram, YouTube, X, Reddit, Safari...
  It also works from the clipboard (tap the shortcut after "Copy link").
- Pulls the first URL out with a regex, so Shortcuts never fetches the page itself.
- Shows a banner: "🔗 Link Saved — Bucketing Now..."
- POSTs {"url": ..., "async": true} to your Memora endpoint with your X-Memora-Key header, and returns at once.
  Your computer then does the slow part: transcript, screenshots, AI sorting, Notion row.

The key comes from ~/.memora/key (created by setup.sh). It is written INTO the .shortcut file,
so never share or commit the built file. ios-shortcut/dist/ is git-ignored.
"""

import os
import plistlib
import socket
import subprocess
import sys
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent


def _get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _u() -> str:
    return str(uuid.uuid4()).upper()


def _token_string(text: str, replacements: dict = None) -> dict:
    if not replacements:
        return {
            "Value": {"string": text},
            "WFSerializationType": "WFTextTokenString",
        }
    attachments = {}
    out_str = ""
    utf16_idx = 0
    parts = text.split("{}")
    for i, part in enumerate(parts):
        out_str += part
        utf16_idx += len(part.encode("utf-16-le")) // 2
        if i < len(parts) - 1:
            pos_key = f"{{{utf16_idx}, 1}}"
            out_str += "\ufffc"
            utf16_idx += 1
            attachments[pos_key] = replacements[i]
    return {
        "Value": {
            "string": out_str,
            "attachmentsByRange": attachments,
        },
        "WFSerializationType": "WFTextTokenString",
    }


def _action_output_attachment(action_uuid: str, output_name: str) -> dict:
    return {
        "Type": "ActionOutput",
        "OutputName": output_name,
        "OutputUUID": action_uuid,
    }


def _dict_field_items(pairs: list) -> dict:
    items = []
    for k, v in pairs:
        val_tok = _token_string(v) if isinstance(v, str) else v
        items.append(
            {
                "WFItemType": 0,
                "WFKey": _token_string(k),
                "WFValue": val_tok,
            }
        )
    return {
        "Value": {"WFDictionaryFieldValueItems": items},
        "WFSerializationType": "WFDictionaryFieldValue",
    }


def _load_memora_key() -> str:
    kp = Path.home() / ".memora" / "key"
    try:
        return kp.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def build_instant_actions(server_endpoint: str, brand: str = "") -> list:
    memora_key = _load_memora_key()

    u_clip = _u()
    u_combined = _u()
    u_match = _u()
    u_first_url = _u()
    u_notif = _u()
    u_body = _u()
    u_post = _u()

    return [
        # 1. Get Clipboard (supports Copy -> Back Tap / Shortcut tap as well as Share Sheet)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.getclipboard",
            "WFWorkflowActionParameters": {"UUID": u_clip},
        },
        # 2. Combine Shortcut Input (Share Sheet) + Clipboard
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.gettext",
            "WFWorkflowActionParameters": {
                "UUID": u_combined,
                "WFTextActionText": _token_string(
                    "{}\n{}",
                    {
                        0: {"Type": "ExtensionInput"},
                        1: _action_output_attachment(u_clip, "Clipboard"),
                    },
                ),
            },
        },
        # 3. Extract URLs as Plain Text via Regex (avoids WFURLContentItem auto-fetching HTML!)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.text.match",
            "WFWorkflowActionParameters": {
                "UUID": u_match,
                "WFMatchTextPattern": r'https?://[^\s"<>]+',
                "text": _token_string(
                    "{}",
                    {0: _action_output_attachment(u_combined, "Text")},
                ),
            },
        },
        # 4. Grab First Matched URL String
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.getitemfromlist",
            "WFWorkflowActionParameters": {
                "UUID": u_first_url,
                "WFInput": {
                    "Value": _action_output_attachment(u_match, "Matches"),
                    "WFSerializationType": "WFTextTokenAttachment",
                },
                "WFItemSpecifier": "First Item",
            },
        },
        # 5. Instant Popup Banner: "🔗 Link Saved — Bucketing Now..."
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.notification",
            "WFWorkflowActionParameters": {
                "UUID": u_notif,
                "WFNotificationActionTitle": "🔗 Link Saved — Bucketing Now...",
                "WFNotificationActionBody": _token_string(
                    "Ollama + Whisper + Notion: {}",
                    {0: _action_output_attachment(u_first_url, "Item from List")},
                ),
                "WFNotificationActionSound": False,
            },
        },
        # 6. Build JSON payload & POST to Memora Hub with async=true (returns in ~20ms!)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.gettext",
            "WFWorkflowActionParameters": {
                "UUID": u_body,
                "WFTextActionText": _token_string(
                    '{"url": "{}", "brand": "' + brand.replace('"', '') + '", "async": true}',
                    {0: _action_output_attachment(u_first_url, "Item from List")},
                ),
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
            "WFWorkflowActionParameters": {
                "UUID": u_post,
                "ShowHeaders": True,
                "WFURL": server_endpoint,
                "WFHTTPMethod": "POST",
                "WFHTTPBodyType": "File",
                "WFHTTPHeaders": _dict_field_items(
                    [("Content-Type", "application/json")]
                    + ([("X-Memora-Key", memora_key)] if memora_key else [])
                ),
                "WFRequestVariable": {
                    "Value": _action_output_attachment(u_body, "Text"),
                    "WFSerializationType": "WFTextTokenAttachment",
                },
            },
        },
    ]


def wrap_shortcut_plist(actions: list) -> dict:
    return {
        "WFWorkflowActions": actions,
        "WFWorkflowClientVersion": "2605.0.5",
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowHasShortcutInputVariables": True,
        "WFWorkflowIcon": {
            "WFWorkflowIconGlyphNumber": 61440,
            "WFWorkflowIconStartColor": 4282601983,
        },
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": [
            "WFURLContentItem",
            "WFStringContentItem",
            "WFRichTextContentItem",
            "WFSafariWebPageContentItem",
        ],
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": ["ActionExtension", "NCWidget", "Watch"],
    }


def sign_shortcut(unsigned_path: Path, signed_path: Path):
    cmd = [
        "/usr/bin/shortcuts",
        "sign",
        "--mode",
        "anyone",
        "--input",
        str(unsigned_path),
        "--output",
        str(signed_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and signed_path.exists():
        print(f"✅ Signed shortcut: {signed_path}")
    else:
        print(f"⚠️ Signing error: {res.stderr}")


def _env() -> dict:
    env = {}
    f = BASE_DIR / ".env"
    if f.exists():
        for line in f.read_text(errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def compile_and_sign_shortcuts(server_endpoint: str = "") -> Path:
    env = {**_env(), **os.environ}
    if not server_endpoint:
        front = (env.get("MEMORA_FRONT_URL") or "").rstrip("/")
        if not front:
            raise SystemExit("No endpoint. Set MEMORA_FRONT_URL in .env, or pass --endpoint http://<your-computer-ip>:8787/api/save")
        server_endpoint = front + "/api/save"
    sys.path.insert(0, str(BASE_DIR / "server"))
    from config import BRANDS  # noqa: E402

    if not _load_memora_key():
        print("⚠️ No ~/.memora/key found: the shortcut will send no key. Run ./setup.sh first for the Cloudflare mode.")
    plist_data = wrap_shortcut_plist(build_instant_actions(server_endpoint, BRANDS[0]))
    dist = OUT_DIR / "dist"
    dist.mkdir(exist_ok=True)
    unsigned = dist / "_unsigned.shortcut"
    signed = dist / "Save to Memora.shortcut"
    with open(unsigned, "wb") as f:
        plistlib.dump(plist_data, f, fmt=plistlib.FMT_BINARY)
    sign_shortcut(unsigned, signed)
    unsigned.unlink(missing_ok=True)
    print(f"   Endpoint: {server_endpoint}")
    icloud = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs"
    if signed.exists() and icloud.is_dir():
        (icloud / "Memora").mkdir(exist_ok=True)
        (icloud / "Memora" / "Save to Memora.shortcut").write_bytes(signed.read_bytes())
        print("✅ Copied to iCloud Drive/Memora. On the iPhone: Files → iCloud Drive → Memora → tap it → Add Shortcut")
    else:
        print(f"➡️  AirDrop {signed} to your iPhone and tap Add Shortcut")
    return signed


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Build and sign your Save to Memora iPhone shortcut")
    ap.add_argument("--endpoint", default="", help="override the save URL (e.g. http://192.168.1.20:8787/api/save)")
    compile_and_sign_shortcuts(ap.parse_args().endpoint)
