# Instructions for AI coding agents (Claude Code, Codex, Cursor...)

The user wants Memora set up on their Mac. Follow `SETUP.md` in order and do the work yourself. Stop only where a step needs something only the user can do or give.

## You do
- Run `./setup.sh` and fix anything it reports missing (Homebrew `ffmpeg`, `cloudflared`; suggest installing Ollama from ollama.com).
- Ask the user what they save (travel, recipes, AI tools, fitness...) and their time zone. Then write `memora.config.json` with 5 to 8 buckets that fit them.
- Ask who or what they save for: separate pages, projects, businesses or accounts (v2 categories). If more than one, write them to `"brands"` (add a catch-all like "Miscellaneous") and ask whether they want an optional one-liner with each save (`"ask_note": true`). If they save for just one thing, keep a single brand: the shortcut then stays one tap (v1).
- Start the Hub with `./scripts/start.sh` (in the background) and test it with a public YouTube link through `POST http://localhost:8787/api/save` (`{"url": "..."}`).
- For Cloudflare: copy `wrangler.toml.example` to `wrangler.toml`, create the KV namespace, put the id in `wrangler.toml`, then deploy. Write the deployed URL into `.env` as `MEMORA_FRONT_URL`.
- Run `./scripts/install_autostart.sh`, then build the shortcut with `.venv/bin/python ios-shortcut/build_shortcut.py`.

## The user does (ask, then wait)
- Create the Notion integration, share their page with it, and give you the page link + token (or paste them into the dashboard at http://localhost:8787 themselves).
- `npx wrangler login` (browser sign-in to their free Cloudflare account).
- For `npx wrangler secret put MEMORA_KEY`: pipe the key in (`cat ~/.memora/key | npx wrangler secret put MEMORA_KEY`). Never print the key in chat.
- Install the shortcut on their iPhone (Files → iCloud Drive → Memora, or AirDrop).

## Never
- Commit or print `.env`, `~/.memora/key`, `wrangler.toml` or anything in `ios-shortcut/dist/`. The built shortcut contains the key.
- Set `MEMORA_BIND=0.0.0.0` unless the user chose same-Wi-Fi mode.

Done = a link shared from the iPhone shows up as a filled-in row in their Notion database.
