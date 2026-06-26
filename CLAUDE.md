# CLAUDE.md

Instructions for Claude Code. When someone opens this project and asks for help,
follow this file. Reply in the user's language.

## What this project is

A Telegram bot, "Voice to Task": voice message → transcription (OpenAI Whisper) →
structured document (Anthropic Claude) → text + PDF in the chat → optionally a task
in Jira (or another tracker). Human-facing docs: `README.md` (English) / `README.uk.md` (Ukrainian).

Stack: Python 3.12, python-telegram-bot, openai, anthropic, jira, reportlab.

## File map

- `bot.py` — entry point, Telegram handlers, the whole conversation flow (buttons, modes, statuses, dates).
- `brief_generator.py` — `transcribe_audio()` (Whisper) and `generate_brief()` (Claude), plus the three system prompts (`DESIGN_BRIEF_PROMPT`, `TASK_FOR_ME_PROMPT`, `DEV_TICKET_PROMPT`). The Claude model id lives here.
- `jira_client.py` — Jira connection, epic lookup, date parsing from the `jira_meta` block, issue creation. Workspace-specific constants `STATUSES` and `START_DATE_FIELD` live here.
- `pdf_maker.py` — Markdown → PDF (ReportLab).
- `.env.example` — key template. Real values go in `.env` (git-ignored).

## Primary job: get a new user from clone to a running bot

This is the experience the project owner designed: the user clones the repo, opens
Claude Code, and says "set this up for me." Drive the whole setup yourself — don't
make them read docs. Walk these steps:

1. **Environment.** Check Python 3.12+. Create a venv and install deps:
   `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt`.
2. **`.env`.** If missing, `cp .env.example .env`. Then help fill it in. **Ask for the
   keys one at a time**, and for each one give a short, concrete "where to get it"
   instruction (the links are in `.env.example`). Never invent key values.
3. **Cost note (do this while collecting keys).** Two paid APIs are used: OpenAI
   (Whisper transcription) and Anthropic (Claude generation). Before quoting any
   numbers, **look up the current prices** — use WebSearch / WebFetch on the providers'
   pricing pages (platform.openai.com/pricing and anthropic.com/pricing), or the
   `claude-api` skill if available. Then tell the user in 2–3 sentences roughly what
   one voice message costs (transcription + one document generation) so they know what
   they're signing up for. Don't hardcode prices into any file — they go stale; look
   them up live each time. Also mention **hosting**: running locally is free, but keeping
   the bot online 24/7 means deploying to a cloud host (Railway / Heroku / a VPS — see
   `Procfile`, `runtime.txt`), a small monthly cost. Telegram and Jira's free tier are free.
4. **Minimum to run:** `TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
   `ALLOWED_USER_IDS`. Without a tracker the bot already works (voice → document → PDF).
5. **Ask about integration (see next section) BEFORE finishing.**
6. **Run:** `python bot.py`. Tell the user to press `/start` in Telegram and send a voice message.

## Ask the user which task tracker to connect

The bot ships with a Jira integration, but it's optional and swappable. Before you
finish setup, ask the user a single clear question — which of these they want:

- **Jira** — already built in. Help them fill the `JIRA_*` vars in `.env`, then tune
  the workspace-specific bits in `jira_client.py` (see below).
- **Another platform** (Trello, Asana, Linear, ClickUp, Notion, monday.com, …) — there's
  no built-in integration, but you can build one. Mirror the shape of `jira_client.py`
  (connect, list projects/boards, create an item, set status/dates) and wire it into
  the same buttons in `bot.py`. Ask which platform, then implement it against that
  platform's API.
- **None** — skip it. The bot returns the document + PDF + transcript and stops there.
  Leave the `JIRA_*` vars empty; the Jira buttons simply won't do anything.

Don't assume Jira — ask, then act on the answer.

### If they keep Jira

Jira is configured differently in every workspace, so help adjust `jira_client.py`:

- `STATUSES` (around lines 25–29) — the column names on the user's board. Currently
  `Backlog`, `Дизайн`, `В процессе проверки`. Replace with their real status names.
- `START_DATE_FIELD` (around line 32) — the custom-field id for "Start date"
  (currently `customfield_10015`); it may differ for them.
- `JIRA_DEFAULT_PROJECT` — the project key, set in `.env`.

If they don't know their status names or custom-field id, help them find these via the
Jira REST API with their token (e.g. `/rest/api/3/field` and
`/rest/api/3/project/{key}/statuses`).

## Rules

- **Never commit `.env`, and never put real keys in code, `.env.example`, or the README.**
  All secrets live only in `.env`, which is already in `.gitignore`.
- Don't make up key values or ids — ask the user, or show them how to get each one.
- The output format is controlled by the prompts in `brief_generator.py`; edit those if
  the user wants different documents.
- Look up live pricing each time rather than trusting numbers written in any file.
