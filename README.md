# 🧠 Memora

**Save any reel, video or link with one tap, and find it again.**

We all save things: Instagram saves, links we send ourselves on WhatsApp, group chats, browser tabs. Then the day you need one, it's gone.

Memora fixes that with one button in your iPhone's Share Sheet:

```
Any reel / video / link  →  Share  →  "Save to Memora"  →  🔗 banner  →  done
```

A few seconds later it's a row in your own Notion database, already filled in.

## See it work

| 1 · Tap **Share → Save to Memora** | 2 · It's already in Notion |
|:---:|:---:|
| <img src="docs/demo/step1-phone.gif" alt="On an Instagram reel: Share, then Save to Memora, and the Link Saved banner drops" width="300"> | <img src="docs/demo/step2-phone.gif" alt="The Notion app opens the Research Bank with the reel just saved, every field filled in" width="300"> |

<sub>Both steps as one video: <a href="docs/demo/phone-demo.mp4">phone-demo.mp4</a></sub>

And on the computer, the whole vault:

<p align="center">
  <a href="docs/demo/notion.mp4"><img src="docs/demo/notion.gif" alt="Memora research bank in Notion: every saved link with its AI summary, bucket, creator, tool or repo, transcript and virality score" width="900"></a>
  <br><sub>My own research bank: every row was saved from the phone with one tap. <a href="docs/demo/notion.mp4">Full-quality video</a></sub>
</p>

Every save fills in:

| Column | What goes in it |
|---|---|
| Title | What the video is actually about |
| Bucket | Your own categories (Travel, Recipes, AI Tools, Fitness... you choose) |
| Extracted Tool / Repo | The tool, app or GitHub repo they mention, found even when they hide it behind "comment for link" |
| AI Summary | 2 to 3 lines on what it is and why it matters |
| Transcript | What was said in the video |
| Virality Score | 0 to 100, from views, likes and comments |
| Source URL, Creator, Platform, Date Added | So you can always get back to it |

## Versions

| | What the shortcut does |
|---|---|
| **v1** | One tap. Every save goes into one list, no categories. Good for trying Memora out. |
| **v2** (latest) | Asks **"Save to which category?"** (your own list, for example Work / Side project / Personal / Miscellaneous), then an optional one-liner. The category goes in Notion's **Brand** column and your line in **My Note**, so one database holds everything and each category is one filter away. |

Your AI agent asks you for your categories during setup. With only one category the shortcut stays one tap, exactly like v1. See [CHANGELOG.md](CHANGELOG.md).

## How it works

1. **The iPhone shortcut** sends the link the moment you tap it. No app to install.
2. **Your computer** does the heavy lifting:
   - `yt-dlp` grabs the video.
   - **Whisper** (running on your machine) turns the speech into text.
   - `ffmpeg` takes a few screenshots.
   - A **small local AI model through Ollama** reads everything and sorts it into your buckets. Gemini is only used as a fallback if you add a key.
3. **Notion** is where everything lands, so you get search, filters, mobile apps and sharing for free.
4. **Cloudflare (free)** gives your computer a fixed address, so you can save from anywhere. If your computer is asleep, saves wait in a queue and get processed when it wakes up.

Why a shortcut + Notion? There are many ways to build this. This is the easiest one if you've never automated anything: no new app, no dashboard to learn.

## Set it up

### Option A: let your AI agent do it (easiest)

Open this repo in **Claude Code**, **Codex**, Cursor or any coding agent and say:

> Set up Memora for me. Follow SETUP.md.

It will run the setup and ask you for the few things only you can provide: a Notion token and a free Cloudflare login.

### Option B: do it yourself (about 20 minutes)

Follow **[SETUP.md](SETUP.md)**, step by step.

**You need:**
- A Mac (to build and sign the iPhone shortcut; the server itself is plain Python).
- An iPhone.
- A free Notion account.
- A free Cloudflare account, only if you want to save from anywhere.

## Make it yours

Edit `memora.config.json`:

```json
{
  "brands": ["Work", "Side project", "Personal", "Miscellaneous"],
  "ask_note": true,
  "buckets": ["✈️ Travel", "🍳 Food & Recipes", "🛠️ Tools & Apps", "🎓 Learn / Tutorial"],
  "collections": ["Watch Later", "Try This", "Reference"],
  "lanes": ["Trend", "Evergreen"]
}
```

Every list becomes a dropdown in Notion. You pick the category (`brands`) on your phone; the AI picks one bucket, collection and lane for every save.

Once it's one clean database, you can:
- send it to **Obsidian**
- export it to **Excel**
- build a small app that answers "what was that AI tool I saved last week?"

## Privacy

- The transcript and the sorting happen **on your own computer**.
- Your Notion token stays in `.env` on your computer.
- Your shortcut talks only to **your** Cloudflare Worker, and every request is checked against your own private key.
- Nothing is sent to anyone else.

## Files

```
server/            the Memora Hub (Python): extract, transcribe, sort, write to Notion
  config.py        reads your memora.config.json
  memora_online.py keeps the Hub + tunnel alive, drains the offline queue
cloudflare-worker/ the free "front door" that receives saves and queues them while you sleep
ios-shortcut/      builds and signs YOUR "Save to Memora" shortcut
scripts/           start.sh (run now), install_autostart.sh (run in background at login)
setup.sh           one-time install
```

## ⭐ If this helped

Star the repo. It honestly keeps me building.

Made by [Rozgaar Rhythms](https://github.com/rozgaarrhythms) · *Build with AI · In Your Sleep · Episode 1*
