# BINGO AI — Project Bible

> Single source of truth for Bingo AI. Updated at the end of every step.

---

## 1. Status

- **Current Phase:** Live Production (Phases 0–6 + Dashboard + Telegram/Scheduler Bug-Fix Pass complete)
- **Current Step:** Clean Neon database populated with owner data; scheduled messages, Telegram inline controls, reply tracking, short-command guard, and exact IST confirmations live on `main` (pending final `Remove & Re-add` connector sync if desired).
- **What works:** All 7 MCP tools (`get_briefing`, `full_overview`, `capture`, `search`, `get_item`, `manage_plan`, `log_session`) with uniform `readOnlyHint=True, idempotentHint=True`, dedicated `scheduled_messages` & repeating `settings.brief_times` (separate from `deadlines`), Telegram inline buttons (`✓ Done`, `Move`, `Snooze 1h`, `Delete`), Telegram reply-to-message targeting, short-command `"Which one?"` guard, exact IST date/time confirmations, Groq `openai/gpt-oss-120b` (`reasoning_effort='low'`) background sorting & 2s planning assists, Gemini Embedding 2 (768-dim) search, Google Drive nightly backups, and responsive Buttermilk + 3D neural `/dashboard`.
- **What is broken / missing:** Optional `Remove & Re-add` refresh of the Gemini Custom App connector if needed to pull updated tool descriptions.

---

## 2. Next step

1. Owner does one final **Remove & Re-add** of Bingo in `gemini.google.com/customize/connectors` so Gemini picks up `full_overview`.
2. Discuss and design the optional simple web dashboard (Phase 8.4) if desired.

---

## 3. Directory map

- `ROADMAP.md` — Master project roadmap and builder rules (do not edit without owner).
- `.gitignore` — Keeps `.env`, `.venv/`, and temporary files out of git.
- `.env.example` — Template listing required environment variable names (no secrets).
- `requirements.txt` — Python dependencies for FastAPI, Uvicorn, psycopg, Pydantic, and pytest.
- `render.yaml` — Render web service configuration.
- `app/__init__.py` — Python package marker.
- `app/config.py` — Loads `DATABASE_URL`, `OWNER_API_TOKEN`, `OWNER_USER_ID` from environment/`.env`.
- `app/db.py` — Opens PostgreSQL connections and applies `schema.sql` idempotently.
- `app/models.py` — Pydantic request/response models (`HealthResponse`, `ItemCreate`, `ItemResponse`).
- `app/schema.sql` — PostgreSQL + `pgvector` schema (`items`, `scheduled_messages`, `deadlines`, `goals`, `tasks`, `inbox` with `reply_to_message_id`, `sent_notifications` with `telegram_message_id`/`item_id`, `links`, `settings`, `job_log`).
- `app/mcp_server.py` — `FastMCP` StreamableHTTP tool server (`get_briefing` [Today-only], `full_overview` [Today + Goals + Deadlines], `capture`, `search`, `get_item`, `manage_plan`, `log_session`) with uniform safe `ToolAnnotations` and English/Hinglish/Hindi triggers.
- `app/ai_clients.py` — Groq (`openai/gpt-oss-120b`, `reasoning_effort='low'`) classifier, summarizer, Telegram intent parser (`action`/`capture`/`clarify`), and 2-second planning helpers + Gemini Embedding 2 (`gemini-embedding-2`, 768-dim) client.
- `app/planning_service.py` — Planning & Progress engine (Deadlines defaulting to `23:59 IST`, standalone `scheduled_message` entries, repeating `settings.brief_times`, Goals, Primary/Secondary Today with `< 2` threshold, Tasks/Everyday, Completed Wins, exact IST confirmations, Base Layer).
- `app/lifecycle_service.py` — Nightly housekeeping (60d dormant -> `history` shrink, log pruning, 70% of 1 GB storage alert).
- `app/backup_service.py` — Google Drive full database JSON export, upload, download, and snapshot integrity verification.
- `app/notifier.py` — Swappable `MessageSender` interface + `TelegramSender` with retries, failure logging, inline action keyboards (`✓ Done`, `Move`, `Snooze 1h`, `Delete`), `answer_callback`, and `edit_message`.
- `app/scheduler_service.py` — Smart wake-timer proactive scheduler: delivers `scheduled_messages` (`pending` -> `sent` or repeats `daily`/`weekly`, never triggers missed deadlines), reads dynamic `settings.brief_times` (`09:00, 14:00, 20:30` default), runs `1h`/missed deadline & `ping_at` alerts with inline action buttons, 6h `< 2` Today check, and 3-day digests.
- `app/dashboard_service.py` — Direct dashboard data & edit service (full items, links, wins, history, base_layer).
- `app/static/dashboard.html` — `#FEEBBE` buttermilk + `#FFFDF9` card 3-pane primary dashboard (`IBM Plex Mono` + `DM Sans`) + 1-click deep-space 3D glowing neural constellation (`three` + `3d-force-graph`).
- `.github/workflows/nightly.yml` — GitHub Actions nightly schedule (`02:30 IST`) calling `/cron/nightly` and `/cron/backup`.
- `.github/workflows/tick.yml` — GitHub Actions 2-hour backup cron calling `/cron/tick`.
- `app/worker.py` — Background inbox processor, Telegram `reply_to_message_id` item lookup, deterministic short-command guard (`"Which one?"` — never dumps short commands into Dump), standalone reminder -> `scheduled_messages` routing, duplicate proposal detector, and 30-minute idle session closer.
- `app/search_service.py` — Hybrid meaning + exact-word search (active items first, then dormant, completed wins, inbox, and threads).
- `app/oauth.py` — Stateless single-owner OAuth 2.0 + PKCE endpoints for Gemini Custom Apps.
- `app/main.py` — FastAPI app with Bearer/JWT auth middleware, OAuth routes, Telegram text & inline `callback_query` webhook handler, REST endpoints (`/ping`, `/health`, `/items`, `/dashboard/*`, `/cron/*`), and mounted `/mcp` server.
- `tests/test_api.py` — Automated pytest suite (18 unit tests covering auth, MCP, planner, scheduler, inline callbacks, reply targeting, short-command guard, IST confirmations, and dashboard).
- `docs/BIBLE.md` — This file: single source of truth for architecture, state, and specs.
- `docs/DECISIONS.md` — Log of all project decisions, dates, and owner approvals.
- `docs/CHANGELOG.md` — Step-by-step history of what changed (newest at the bottom).
- `docs/IDEAS.md` — Out-of-scope ideas parked for after Version 1.
- `docs/OWNER_GUIDE.md` — Plain-language guide for the owner.

---

## 4. Architecture

- **Web App (Render Free Tier):** `https://bingo-ai-cyyd.onrender.com` — Python 3 + FastAPI + Uvicorn + `FastMCP` StreamableHTTP (`/mcp`). Protected by Bearer token auth + stateless single-owner OAuth 2.0 + PKCE (`/oauth/authorize`, `/oauth/token`, `/.well-known/*`).
- **Database (Neon Free Tier, Asia Pacific Singapore):** PostgreSQL with `pgvector` enabled (`vector(768)`).
- **Accounts status:**
  - Database account (Neon): **Ready & Live**
  - Hosting account (Render): **Ready & Live** (`https://bingo-ai-cyyd.onrender.com`)
  - Groq account (`openai/gpt-oss-120b`): **Ready & Live**
  - Google AI Studio (`gemini-embedding-2`, 768 dims): **Ready & Live**
  - Google Drive access: **Ready & Verified** (`Bingo Backups` folder via OAuth refresh token)
  - Telegram bot: **Ready & Verified** (owner-only chat ID + swappable `TelegramSender`)

---

## 5. Verified facts

*Researched 2026-12-11 via web search:*

1. **Gemini App Custom MCP Connection:**
   - Consumer `gemini.google.com` supports custom MCP servers under **Settings -> Connected Apps -> Custom apps -> Add a custom app** (requires personal Google account, Gemini Apps Activity turned ON, HTTPS StreamableHTTP endpoint—no `localhost` or legacy SSE). Custom headers/API credentials can be entered under Advanced features, or OAuth 2.0.
   - **Important regional note:** Google's documentation notes a US-location / English-interface requirement for some rollouts. Owner must verify whether "Custom apps" appears in their India account.
   - *Source:* Google Gemini Help / community setup guides (checked 2026-12-11).
2. **Gemini Standing Instructions & Voice Mode:**
   - **Gems** hold persistent standing instructions (system prompts) across chats.
   - **Gemini Live / Voice Mode** has platform boundaries with custom Gems and works best with short, direct replies (no filler phrases). We will test voice vs. text reliability directly in the **Phase 2 Gate**.
   - *Source:* Google Gemini Gems & Live documentation (checked 2026-12-11).
3. **Free Hosting (Always Awake):**
   - **Cloudflare Workers (Python / FastAPI via `workers-py` ASGI):** Truly never sleeps (V8/Wasm edge isolates, no cold-start spin-down), but runs on Pyodide/WebAssembly so heavy C-extension Python packages may not work.
   - **Render (Free Tier):** Sleeps after 15 min idle (30–60s cold start); 750 free hours/month; can be kept awake with a 10-min external ping (e.g., cron-job.org / UptimeRobot).
   - **Koyeb (Free Tier):** Scales to zero after 1 hour idle (1–5s wake-up).
   - *Source:* Cloudflare Workers Python docs, Render docs, Koyeb docs (checked 2026-12-11).
4. **Free Database & 5-Minute Scheduler:**
   - **Supabase (Free Tier):** 500 MB storage, 2 active projects, supports `pgvector` and `pg_cron`, **but pauses after 7 days** of zero external HTTP/API activity (`pg_cron` alone may not prevent pausing).
   - **Neon (Free Tier):** 1 GB storage, supports `pgvector`, **never pauses** for inactivity (scales to zero after 5 min idle with ~1–2s wake-up), **no `pg_cron`**.
   - **Scheduler (every 5 min):** Best handled reliably via an external free cron (e.g., **GitHub Actions** `*/5 * * * *` or **cron-job.org** calling a protected `/cron/tick` endpoint), which also prevents Supabase/Render from sleeping.
   - *Source:* Supabase & Neon free-tier documentation (checked 2026-12-11).
5. **Groq Free Tier Limits:**
   - Organization-wide limits on chat/text models: ~10–30 RPM, ~100–1,000 RPD, **8,000 TPM**, **200,000 TPD** (exact numbers vary by model in Groq Console). Keep prompts short to stay well under 8,000 TPM / 200,000 TPD.
   - *Source:* Groq Console / API rate limits documentation (checked 2026-12-11).
6. **Free Search Fingerprints (Embeddings):**
   - **Google Gemini Embedding (`gemini-embedding-001` via Google AI Studio free tier):** ~100 RPM / 30k TPM free, supports Matryoshka truncation down to **768 dimensions** (default 3,072; 768 saves database space as required by ROADMAP.md).
   - **Alternative:** Jina AI Embeddings free tier (`jina-embeddings-v5-text-nano`, **768 dimensions**, ~100 RPM / 100k TPM).
   - *Source:* Google AI Studio & Jina AI documentation (checked 2026-12-11).

---

## 6. Data model

Defined in `app/schema.sql` (PostgreSQL + `pgvector`). RLS is intentionally omitted per owner decision (2026-12-11), while `user_id` is included on every table.

- **`items`**: Main memory table. Fields: `id` (UUID), `user_id`, `department`, `kind`, `title`, `summary`, `content`, `state` (`active`/`inactive`/`dormant`), `created_at`, `last_touched_at`, `source_session_id`, `tags`, `labels`, `embedding` (`vector(768)`), `compressed` (bool), `drive_file_id`, `next_resurface_at` (3-day cyclic bring-back for Dump/Research), `metadata` (JSONB).
- **`deadlines`**: Hard due dates (default `23:59 IST` when only a date is given). Fields: `item_id` (PK/FK), `user_id`, `due_at`, `status` (`open`/`done`/`missed`), `importance`, `ping_at`.
- **`scheduled_messages`**: One-time or repeating standalone Telegram messages/pings (separate from deadlines; never trigger missed-deadline alerts). Fields: `id`, `user_id`, `message`, `send_at`, `repeat_rule` (`daily`/`weekly`/NULL), `status` (`pending`/`sent`/`cancelled`), `item_id` (optional FK), `created_at`.
- **`goals`**: Active aims (no horizon). Fields: `item_id` (PK/FK), `user_id`, `description`, `status` (`active`/`done`/`dropped`).
- **`tasks`**: Actionable items. Fields: `item_id` (PK/FK), `user_id`, `goal_id`, `deadline_id`, `bucket` (`goal`/`everyday`), `priority` (`primary`/`secondary`), `status`, `size`, `estimated_minutes`, `tiny_first_step`, `sub_steps` (JSONB, hidden until asked), `ping_at`.
- **`plan_versions`**: Old plan snapshots when a goal/task plan changes. Fields: `id`, `user_id`, `item_id`, `version_num`, `old_core`, `change_reason`, `created_at`.
- **`completed_wins`**: Lean 1-line ego-boost records kept after clearing finished tasks/deadlines/goals. Fields: `id`, `user_id`, `kind`, `title`, `win_text`, `completed_at`.
- **`history`**: Lean 1-line recall records for items `dormant` for 60+ days. Fields: `id`, `user_id`, `kind`, `title`, `summary_line`, `drive_file_id`, `archived_at`.
- **`sent_notifications`**: Deduplication & reply-tracking log (`dedup_key` unique). Fields: `id`, `user_id`, `dedup_key`, `channel`, `message_preview`, `telegram_message_id`, `item_id`, `sent_at`.
- **`inbox`**: Raw input queue before background processing. Fields: `id`, `user_id`, `raw_text`, `source`, `status` (`new`/`processed`/`failed`), `error_message`, `item_id`, `reply_to_message_id`, `created_at`, `processed_at`.
- **`links`**: Connections between items. Fields: `id`, `user_id`, `from_item_id`, `to_item_id`, `reason`, `created_at`.
- **`settings`**: Key-value JSONB settings per `user_id` (includes repeating `brief_times` daily briefing schedule). Fields: `user_id`, `key`, `value`, `updated_at`.
- **`job_log`**: Scheduler and worker run history. Fields: `id`, `user_id`, `job_name`, `status` (`ok`/`error`/`skipped`), `details`, `ran_at`.
- **`threads`**: Subject-grouped conversation threads. Fields: `id`, `user_id`, `subject`, `running_summary`, `last_session_at`, `created_at`.
- **`sessions`**: Conversation recaps (manual via `log_session` or auto-closed after 30m idle). Fields: `id`, `user_id`, `thread_id`, `title`, `summary`, `key_points`, `decisions`, `open_items`, `status`, `last_activity_at`, `created_at`.
- **`base_layer`**: Shared owner rules, facts, and people. Fields: `id`, `user_id`, `category` (`rule`/`fact`/`person`), `key`, `value`, `created_at`, `updated_at`.
- **`duplicate_proposals`**: Proposed merges (>= 0.85 similarity); never auto-merged. Fields: `id`, `user_id`, `item_a_id`, `item_b_id`, `similarity`, `reason`, `status`, `created_at`.

---

## 7. Tool contract

Approved by owner on 2026-12-11 (Step 0.5). Exact JSON schemas and examples will be added as each tool is implemented in Phases 2–5.

| Tool | Purpose | Who triggers it |
|---|---|---|
| `get_briefing` | Today-only summary: Today's `primary` tasks + deadlines due today + missed deadlines, rules, wins | Automatic at start of chat / Today questions |
| `full_overview` | Big-picture view of 3 sections: **Today**, **Goals**, **Deadlines** (no secondary tasks) | Automatic on "full overview" / "show everything" |
| `capture` | Instantly saves raw input (thoughts, tangents, research findings) to inbox; sorted in background | Automatic (Gemini calls for anything worth keeping) |
| `search` | Finds items by meaning and exact words (active first, then inactive) | Automatic (Gemini calls before saying "I don't know") |
| `get_item` | Opens one full item by id; counts as "selected" to reactivate inactive items | Automatic (Gemini calls when using a search result) |
| `manage_plan` | Single planner tool with `action`: `add` (tasks, goals, deadlines, `scheduled_message`, `brief_times` rule), `update`, `complete`, `drop`, `split`, `show_substeps`, `focus`, `suggest_today`, `approve_today`, `set_ping`; returns exact IST `scheduled_for` / `confirmation_text` | Automatic on planning/scheduling requests (approving Today asks owner) |
| `log_session` | Saves short chat recap: title, key points, decisions, open items (server writes fallback after 30m idle) | Semi-automatic (on wrap-up or "log this session") |
| `forget` *(omitted)* | Removed from live MCP tools to keep all 7 tools zero-popup (`readOnlyHint=True`); deletes happen via `manage_plan(action="drop")`, dashboard, or Telegram `Delete` | Not exposed in MCP |

---

## 8. Settings

### Hidden settings (names only — values live in `.env` and Render Environment Variables)
- `DATABASE_URL` — Neon PostgreSQL connection string (`postgresql://...`).
- `OWNER_API_TOKEN` — Secret Bearer token required on every API endpoint.
- `OAUTH_CLIENT_ID` — OAuth Client ID for Gemini (`bingo-gemini`, optional override).
- `OAUTH_CLIENT_SECRET` — OAuth Client Secret (defaults to `OWNER_API_TOKEN` if unset).
- `GROQ_API_KEY` — Groq API key for background classification and summarization.
- `GROQ_MODEL` — Groq model ID (`openai/gpt-oss-120b`).
- `GEMINI_EMBEDDING_API_KEY` — Google AI Studio key used only for `gemini-embedding-2` (768 dims).
- `GOOGLE_DRIVE_CLIENT_ID` — Google Cloud OAuth Desktop Client ID for Drive backups.
- `GOOGLE_DRIVE_CLIENT_SECRET` — Google Cloud OAuth Client Secret for Drive backups.
- `GOOGLE_DRIVE_REFRESH_TOKEN` — Offline refresh token for owner's `Bingo Backups` Drive folder.
- `GOOGLE_DRIVE_FOLDER_ID` — Target Google Drive folder ID (`Bingo Backups`).
- `TELEGRAM_BOT_TOKEN` — Telegram bot token from `@BotFather`.
- `TELEGRAM_OWNER_CHAT_ID` — Owner's Telegram chat ID (bot ignores all other users).
- `TELEGRAM_WEBHOOK_SECRET` — Secret header verifying incoming Telegram webhook requests.

### Owner-changeable settings (defaults from ROADMAP.md Section 3)
| # | Setting | Default | Current value |
|---|---|---|---|
| 1 | How a task gets into Today | All `primary` tasks show in Today; if <2, suggest `secondary` promotions | Approved (2026-12-13) |
| 2 | Auto-save vs confirm | Save raw at once; ask before delete/merge | Default (short Telegram commands ask `"Which one?"` instead of saving to Dump) |
| 3 | Reminder cadence | 6h low-Today check + 3-day Dump/Research cycle (no snooze count/pushiness) | Approved (2026-12-13) |
| 4 | Task splitting | Sub-steps hidden until asked; tiny first step only on focus/open | Approved (2026-12-12) |
| 5 | Capture by replying to Telegram bot | Yes | Reply to an item ping acts on that exact item; every item alert includes inline buttons (`✓ Done`, `Move`, `Snooze 1h`, `Delete`) |
| 6 | Dump/Research overlap | One item with both labels | Default |
| 7 | Owner facts, people, session history | Shared base layer | Default |
| 8 | Quiet hours and time zone | No reminders 22:00–08:00 (ask owner) | Country: India, TZ: IST (+05:30), Quiet hours: None, Daily brief: `settings.brief_times` (default `09:00, 14:00, 20:30` IST) |
| 9 | What "forget" means | Permanent delete from DB + Drive after 1 confirmation | Default |
| 10 | Completed items | Cleared from active lists; 1-line `completed_wins` entry kept | Approved (2026-12-12) |
| 11 | "Tied to the system" | Goal tag or `everyday`, plus `primary`/`secondary` | Approved (2026-12-12) |
| 12 | 7-day auto-inactive rule | Replaced: active tasks never auto-expire; Dump/Research use `dormant` + 3-day cycle | Approved (2026-12-12) |

---

## 9. How to run, test, and deploy

- **Run locally:** `.\.venv\Scripts\python -m uvicorn app.main:app --reload`
- **Run unit tests:** `.\.venv\Scripts\python -m pytest -v`
- **Deploy:** Push to `main` on `https://github.com/RaghavNITAP/bingo-ai.git` (Render auto-deploys from `main`).

---

## 10. Test results

- **2026-12-14 (Scheduling, Telegram Inline Controls & Command-Guard Fix Suite, `pytest -v`):** 18/18 unit tests passed in `tests/test_api.py` (covers one-time & repeating `scheduled_messages` lifecycle without missed-deadline alerts, `settings.brief_times`, inline `✓ Done`/`Move`/`Snooze 1h`/`Delete` callback handling, `reply_to_message` item pinning, `"Delete it"`/`"done"` short-command `"Which one?"` guard, and exact IST confirmations); Neon schema migrated and test artifacts (`"Ping on Telegram bot"`, `"Daily Briefing"`, `"Delete it"`) purged while preserving owner's 5 goals, 7 tasks, 2 `base_layer`, and 2 links.
- **2026-12-12 (Phase 4 unit tests, `pytest -v`):** 7/7 passed in 1.01s (auth refusal, REST item save/read, MCP 6-tool list + OAuth PKCE + `manage_plan`, invalid Groq fallback, IST date parser, deterministic split fallback).
- **2026-12-12 (Phase 8.4 Dashboard tests):** 12/12 unit tests passed (`GET /dashboard` HTML shell, `401` without token on `/api/dashboard/data`, `200` with token).
- **2026-12-12 (Phase 6 unit & live Telegram tests):** 11/11 unit tests passed (including deadline ladder `7d/3d/1d/morning/1h` and owner-only Telegram webhook). Live Telegram `sendMessage` delivered to owner's chat ID.
- **2026-12-11 (Live Neon + Render integration test):**
  - `GET /health` without token: `401` (0.67s)
  - `GET /health` with wrong token: `401`
  - `GET /health` with valid token: `200 {"status": "ok", "database": "connected"}` (0.33s warm)
  - `POST /items` -> `201`, `GET /items/{id}` -> `200` (test row cleaned up afterward).

---

## 11. Known problems and risks

- Owner's sleep and wake times are not fixed — resolved by setting quiet hours to **None** and daily brief to **3x/day** (all changeable settings).
- Gemini consumer **Custom apps (MCP)** in India: confirmed working (`gemini.google.com/customize/connectors` uses OAuth 2.0 + PKCE).
- **Known Gemini UI limitation (2026-12-12):** Uniform `readOnlyHint=True, destructiveHint=False, idempotentHint=True` across all 7 tools resolved repeated Allow/Deny confirmation loops; `forget` tool intentionally omitted to preserve zero-popup flow.

---

## 12. Backups

- **What is backed up:** All 14 Neon PostgreSQL tables (`base_layer`, `threads`, `sessions`, `items`, `deadlines`, `goals`, `tasks`, `plan_versions`, `links`, `inbox`, `duplicate_proposals`, `completed_wins`, `history`, `settings`) as dated JSON snapshots.
- **Where:** Owner's Google Drive (`Bingo Backups` folder) via `POST /cron/backup` and `.github/workflows/nightly.yml` (`02:30 IST`).
- **Restore verified:** Yes (2026-12-12) — uploaded `bingo-backup-2026-12-12_100416.json` (`111,464` bytes) and downloaded/verified all 14 table counts matched 100%.
