#!/bin/bash
# Memora one-time setup (macOS). Safe to re-run.
set -e
cd "$(dirname "$0")"

say() { printf "\n\033[1m%s\033[0m\n" "$1"; }

say "1/5  Checking tools"
command -v python3 >/dev/null || { echo "Install Python 3.10+ first (python.org or: brew install python)"; exit 1; }
if ! command -v ffmpeg >/dev/null; then
  if command -v brew >/dev/null; then brew install ffmpeg; else echo "Install ffmpeg (brew install ffmpeg)"; exit 1; fi
fi
command -v ollama >/dev/null && echo "ollama: found" || echo "ollama: not found (optional, recommended): https://ollama.com/download"
command -v cloudflared >/dev/null && echo "cloudflared: found" || echo "cloudflared: not found (needed to save from anywhere): brew install cloudflared"

say "2/5  Python packages (.venv)"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
echo "installed"

say "3/5  Your settings"
[ -f .env ] || cp .env.example .env
[ -f memora.config.json ] || cp memora.config.example.json memora.config.json
echo "edit memora.config.json to choose your own buckets (travel, recipes, AI...)"

say "4/5  Your private key (~/.memora/key)"
mkdir -p ~/.memora
if [ ! -s ~/.memora/key ]; then
  openssl rand -hex 24 > ~/.memora/key
  chmod 600 ~/.memora/key
  echo "created. You will paste it into Cloudflare once (SETUP.md step 5)."
else
  echo "already there, kept"
fi

say "5/5  Local AI models"
if command -v ollama >/dev/null; then
  ollama pull qwen3:4b-instruct || true
  echo "optional, for screenshots: ollama pull gemma4:e4b"
fi

say "Done. Start the dashboard:  ./scripts/start.sh   then open http://localhost:8787"
echo "Next: SETUP.md step 4 (Notion) and step 5 (Cloudflare)."
