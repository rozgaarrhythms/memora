# Changelog

## v2: categories + one-liner

- The shortcut asks **"Save to which category?"** before saving, from the `"brands"` list in
  `memora.config.json`. Use it to keep one database for several pages, projects or accounts.
- Optional **one-liner** after the category (`"ask_note": true`), saved to Notion's **My Note** column.
- The shortcut now sends a real JSON body, so quotes and emoji in your note are safe.
- During setup, the AI agent asks you for your categories and writes the config.
- One category and `"ask_note": false` gives exactly the v1 shortcut.

## v1: one tap

- Share → Save to Memora → a filled-in Notion row: title, bucket, tool/repo, summary, transcript, virality score.
- Local Whisper + Ollama, free Cloudflare front door with an offline queue.
