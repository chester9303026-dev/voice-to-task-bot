<!-- Language: **English** · [Українська](README.uk.md) -->

# 🎙️ Voice to Task

A Telegram bot that turns a voice message into a structured document (a design brief,
a design task, or a developer ticket) and, optionally, creates a task in Jira — with
client, status and dates.

**How it works:**

```
Voice message in Telegram
   → transcription (OpenAI Whisper)
   → structured document (Anthropic Claude)
   → text + PDF + transcript in the chat
   → (optional) task in Jira or another tracker
```

---

## ✨ Features

- Accepts a voice message or audio file in Telegram
- Transcribes speech (English, Ukrainian, Russian, or a mix — the document language matches the audio)
- Generates one of three formats, chosen by a button:
  - 🎨 **Design brief**
  - 📋 **Design task**
  - 🛠 **Developer ticket**
- Returns the result as text, a PDF, and a `.txt` transcript
- Optionally creates a Jira task: finds the client (epic) from the transcript, detects
  urgency, fills in dates, sets a status
- The tracker is optional and swappable — keep Jira, plug in another platform, or skip it

---

## 🚀 Quick start with Claude Code (recommended)

The easiest path — let [Claude Code](https://claude.com/claude-code) set it up for you:

1. Clone the repo and open the folder:
   ```bash
   git clone <THIS-REPO-URL>
   cd voice-to-task-bot
   claude
   ```
2. Tell Claude: **"set this bot up and run it for me."**

Claude reads [`CLAUDE.md`](CLAUDE.md) and walks you through everything: it creates your
`.env`, tells you where to get each key (with a quick note on what each service costs),
installs dependencies, asks whether you want Jira / another tracker / none, and starts
the bot. You only provide your own keys.

---

## 🔧 Manual setup

### 1. Requirements
- Python 3.12+
- Accounts / keys: Telegram, OpenAI, Anthropic, (optional) Jira

### 2. Install
```bash
git clone <THIS-REPO-URL>
cd voice-to-task-bot

python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Keys
```bash
cp .env.example .env
```
Open `.env` and fill in the values. Where to get each one is documented in `.env.example`:

| Variable | Where to get it |
|---|---|
| `TELEGRAM_BOT_TOKEN` | [@BotFather](https://t.me/BotFather) → `/newbot` |
| `ALLOWED_USER_IDS` | your id from [@userinfobot](https://t.me/userinfobot) |
| `OPENAI_API_KEY` | https://platform.openai.com/api-keys |
| `ANTHROPIC_API_KEY` | https://console.anthropic.com/settings/keys |
| `JIRA_*` | https://id.atlassian.com/manage-profile/security/api-tokens |

### 4. Run
```bash
python bot.py
```
Open your bot in Telegram, press **/start**, and send a voice message.

---

## 💸 Cost

The bot uses two paid APIs — **OpenAI** (Whisper transcription) and **Anthropic**
(Claude generation) — billed per use. A single voice message is cheap (cents), but exact
prices change over time, so check the current rates before you start:

- OpenAI — https://platform.openai.com/pricing
- Anthropic — https://www.anthropic.com/pricing

There's also **hosting**: running the bot on your own computer is free, but to keep it
online 24/7 you'll deploy it to a cloud host (Railway, Heroku, a VPS, …), which is a small
monthly cost — see `Procfile` / `runtime.txt`. Telegram and Jira (free tier) cost nothing.

If you set this up via Claude Code, it will look up the current API prices and give you a
quick estimate.

---

## 🗂 Project structure

| File | Purpose |
|---|---|
| `bot.py` | Telegram logic: buttons, flow, dialog |
| `brief_generator.py` | Whisper (transcription) + Claude (generation) and the prompts |
| `jira_client.py` | Jira: epics, dates, task creation |
| `pdf_maker.py` | Markdown → PDF |
| `.env.example` | Key template |
| `Procfile`, `runtime.txt` | Deployment (Railway / Heroku) |

---

## ⚙️ Connecting a task tracker

The bot ships with **Jira**, but the integration is optional:

- **Keep Jira** — fill the `JIRA_*` vars in `.env`. Jira differs per workspace, so adjust
  a couple of values in `jira_client.py`: `STATUSES` (your board's column names),
  `START_DATE_FIELD` (the "Start date" custom-field id, default `customfield_10015`), and
  `JIRA_DEFAULT_PROJECT` (your project key, set in `.env`).
- **Another platform** (Trello, Asana, Linear, ClickUp, Notion, …) — `jira_client.py` is a
  clean template (connect → list projects → create item → set status/dates). Claude Code
  can build an equivalent module for your platform and wire it into the same buttons.
- **None** — leave the `JIRA_*` vars empty. The bot still does voice → document → PDF; the
  tracker buttons just stay inactive.

> Don't know your Jira status names or custom-field id? Ask Claude Code to find them via
> the Jira REST API with your token.

---

## 🔒 Security

- Real keys live **only** in `.env`, which is git-ignored and **never committed**. The repo
  only contains `.env.example` with empty values.
- Never put real keys into `.env.example`, the code, or the README.
- The bot is private by default: it only answers users listed in `ALLOWED_USER_IDS`.

---

## 🛠 Stack

Python · python-telegram-bot · OpenAI Whisper · Anthropic Claude · Jira · ReportLab
