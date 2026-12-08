# Memora setup, step by step

Takes about 20 minutes. You can stop after step 4 and still save from the dashboard. Steps 5 to 7 add the one-tap iPhone button that works from anywhere.

---

## 1. Get the code

```bash
git clone https://github.com/rozgaarrhythms/memora.git
cd memora
```

## 2. Install

```bash
./setup.sh
```

This script:
- installs `ffmpeg` (with Homebrew) if it's missing
- installs the Python packages into `.venv`
- creates your `.env` and `memora.config.json`
- creates your private key in `~/.memora/key`
- downloads the small local AI model if you have [Ollama](https://ollama.com/download)

**Recommended:** install Ollama first. Without it, Memora needs a Gemini API key (step 4) to sort your links.

## 3. Choose your categories and buckets

Open `memora.config.json` and change the lists to whatever you save:
- `"brands"`: **your categories**, the big "who is this for" split. One per page, project, business or
  account you save for, for example `["Work", "Side project", "Personal", "Miscellaneous"]`.
  With more than one, the shortcut asks **"Save to which category?"** every time (v2).
  Keep just one (`["Personal"]`) for the one-tap v1 behaviour.
- `"ask_note": true` makes the shortcut ask for an optional one-liner (why you saved it). It lands in the
  **My Note** column. Tap Done with it empty to skip.
- `"buckets"`: the topics inside them: travel, recipes, AI tools, workouts, design inspiration... The AI picks one.
- set `"timezone"`, for example `"Europe/London"`

Changed your categories later? Rebuild the shortcut (step 6) and install it again. New categories show up in
Notion's **Brand** column on their own.

## 4. Connect Notion

1. Go to **notion.so/profile/integrations** → **New integration** (internal), and copy the token (`ntn_...`).
2. In Notion, create an empty page, for example "Memora". Open it, then **••• → Connections → add your integration**.
3. Start Memora:
   ```bash
   ./scripts/start.sh
   ```
   It opens **http://localhost:8787**.
4. Under **Connect Notion**, paste the page link and the token, then click **Create my Notion database**. Memora builds the database with all the columns inside that page.
5. Optional: put a Gemini key in `.env` (`GEMINI_API_KEY=`) as a cloud fallback.

**Test it:** paste any YouTube or Instagram link in the dashboard and click **Save & Sort Now**. A row appears in Notion within about a minute.

## 5. Your free Cloudflare "front door" (save from anywhere)

This gives your computer a fixed web address. Your iPhone can then reach it from any network, and it keeps saves in a queue while your computer sleeps.

```bash
brew install cloudflared              # the tunnel
cd cloudflare-worker
cp wrangler.toml.example wrangler.toml
npx wrangler login                    # free Cloudflare account
npx wrangler kv namespace create KV   # copy the id it prints into wrangler.toml
npx wrangler secret put MEMORA_KEY    # paste the contents of ~/.memora/key
npx wrangler deploy                   # prints https://memora.<you>.workers.dev
cd ..
```

Put that address in `.env`:

```
MEMORA_FRONT_URL=https://memora.<you>.workers.dev
```

Then keep Memora running in the background. It starts at login and restarts if it stops:

```bash
./scripts/install_autostart.sh
```

**Check it:** open `https://memora.<you>.workers.dev/health`. You should see `"origin_registered": true` within a minute.

## 6. Build your iPhone shortcut

```bash
.venv/bin/python ios-shortcut/build_shortcut.py
```

This builds and signs **Save to Memora** with your address and your key. If you use iCloud Drive, it copies the shortcut there.
- On your iPhone: **Files → iCloud Drive → Memora → tap the file → Add Shortcut**.
- Or AirDrop `ios-shortcut/dist/Save to Memora.shortcut` to your phone.

⚠️ The built file contains your private key. Don't share it or commit it. It's already git-ignored.

## 7. Use it

On any reel, video, post or web page: **Share → Save to Memora**. If you set up categories, pick one and add a
one-liner (or skip it). A banner drops, and the row lands in Notion about a minute later.

Filter or group your Notion view by **Brand** to get one list per category.

Tip: in the Share Sheet, tap **Edit Actions** and move Save to Memora to the top.

---

## No Cloudflare? Same-Wi-Fi mode

If you only save at home, skip step 5:

1. In `.env`, set `MEMORA_BIND=0.0.0.0`, then restart `./scripts/start.sh`.
2. Find your computer's IP address (System Settings → Wi-Fi → Details), for example `192.168.1.20`.
3. Build the shortcut with:
   ```bash
   .venv/bin/python ios-shortcut/build_shortcut.py --endpoint http://192.168.1.20:8787/api/save
   ```

Saves only work while your phone and computer are on the same Wi-Fi.

## Troubleshooting

| Problem | Fix |
|---|---|
| The banner shows but nothing reaches Notion | Is the Hub running? Open http://localhost:8787. Check `~/.memora/online.log`. |
| `403 Forbidden` | The key in Cloudflare (`MEMORA_KEY`) doesn't match `~/.memora/key`. Put it again, then rebuild the shortcut. |
| Rows have no summary | Ollama isn't running (`ollama serve`) and there's no `GEMINI_API_KEY`. |
| Instagram has no transcript | Some reels block downloads. You still get the title, caption, creator and link. |
| New rows seem missing in Notion | Sort the view by **Date Added**, newest first. New rows land at the bottom of an unsorted view. |
