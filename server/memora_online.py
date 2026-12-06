"""Memora online watchdog: keeps Memora server (8787) and free Cloudflare Quick Tunnel alive & registered."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home() / ".memora"
FRONT = os.environ.get("MEMORA_FRONT_URL", "").rstrip("/")
PORT = int(os.environ.get("MEMORA_PORT", "8787"))
CLOUDFLARED = shutil.which("cloudflared") or "/opt/homebrew/bin/cloudflared"
PY = sys.executable
UA = {"User-Agent": "memora-online/1"}


def log(msg: str) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(HOME / "online.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def read_key() -> str:
    return (HOME / "key").read_text(encoding="utf-8").strip()


def server_up() -> bool:
    try:
        r = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=5)
        return r.status == 200
    except Exception:
        return False


def start_server() -> None:
    log_file = ROOT / "data" / "memora.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    lf = open(log_file, "a", encoding="utf-8")
    env = dict(os.environ, MEMORA_PORT=str(PORT))
    subprocess.Popen([PY, str(ROOT / "server" / "app.py")], cwd=ROOT, env=env, stdout=lf, stderr=lf)


def open_tunnel():
    out = HOME / "tunnel.log"
    out.write_text("", encoding="utf-8")
    proc = subprocess.Popen(
        [CLOUDFLARED, "tunnel", "--url", f"http://127.0.0.1:{PORT}", "--protocol", "http2", "--no-autoupdate"],
        stdout=subprocess.DEVNULL,
        stderr=open(out, "a", encoding="utf-8"),
    )
    for _ in range(60):
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", out.read_text(encoding="utf-8", errors="ignore"))
        if m:
            return proc, m.group(0)
        if proc.poll() is not None:
            break
        time.sleep(1)
    try:
        proc.kill()
    except Exception:
        pass
    return None, None


def tunnel_alive(url: str) -> bool:
    try:
        urllib.request.urlopen(urllib.request.Request(f"{url}/api/health", headers=UA), timeout=15)
        return True
    except urllib.error.HTTPError as e:
        return e.code == 403
    except Exception:
        return False


def register(url: str) -> None:
    req = urllib.request.Request(
        f"{FRONT}/_memora/origin",
        method="POST",
        data=json.dumps({"origin": url}).encode("utf-8"),
        headers={**UA, "Content-Type": "application/json", "X-Memora-Key": read_key()},
    )
    urllib.request.urlopen(req, timeout=20).read()


def drain_queue() -> None:
    key = read_key()
    req = urllib.request.Request(f"{FRONT}/_memora/queue", headers={**UA, "X-Memora-Key": key})
    raw = urllib.request.urlopen(req, timeout=20).read()
    data = json.loads(raw)
    items = data.get("items") or []
    for entry in items:
        qkey = entry.get("key")
        payload = entry.get("payload")
        if not qkey or not isinstance(payload, dict):
            continue
        payload["async"] = True
        if not payload.get("saved_at"):  # queue key = queue:<ms since epoch>_<id>, stamped when the link was shared
            m = re.match(r"queue:(\d{13})_", qkey)
            if m:
                payload["saved_at"] = datetime.fromtimestamp(int(m.group(1)) / 1000, timezone.utc).isoformat()
        save_req = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/api/save",
            method="POST",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = urllib.request.urlopen(save_req, timeout=15)
        if resp.status == 200:
            del_req = urllib.request.Request(
                f"{FRONT}/_memora/queue",
                method="DELETE",
                data=json.dumps({"key": qkey}).encode("utf-8"),
                headers={**UA, "Content-Type": "application/json", "X-Memora-Key": key},
            )
            urllib.request.urlopen(del_req, timeout=15).read()
            log(f"Drained queued link {qkey}: {payload.get('url')}")


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> None:
    global FRONT
    load_env()
    FRONT = os.environ.get("MEMORA_FRONT_URL", FRONT).rstrip("/")
    if not FRONT:
        raise SystemExit("Set MEMORA_FRONT_URL in .env (your Cloudflare Worker URL). See SETUP.md, step 5.")
    HOME.mkdir(parents=True, exist_ok=True)
    log("Memora online watchdog starting")
    proc, url, started_at, last_reg = None, None, 0.0, 0.0
    while True:
        try:
            if not server_up():
                log("Memora local server down, starting app.py")
                start_server()
                time.sleep(3)

            grace = proc is not None and (time.time() - started_at < 45)
            if proc is not None and (proc.poll() is not None or (not grace and url and not tunnel_alive(url))):
                log(f"Tunnel {url} lost, reopening")
                try:
                    proc.kill()
                except Exception:
                    pass
                proc, url = None, None

            if proc is None:
                proc, url = open_tunnel()
                if not url:
                    log("Could not open cloudflared quick tunnel, retrying")
                    time.sleep(15)
                    continue
                started_at = time.time()
                last_reg = 0.0
                log(f"Tunnel open: {url}")

            if time.time() - last_reg > 600:
                register(url)
                last_reg = time.time()
                log(f"Registered origin with {FRONT}")

            if server_up():
                drain_queue()
        except Exception as exc:
            log(f"Watchdog loop error {type(exc).__name__}: {exc}")

        time.sleep(45)


if __name__ == "__main__":
    main()
