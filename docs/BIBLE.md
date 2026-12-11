# BINGO AI — Project Bible

> Single source of truth for Bingo AI. Updated at the end of every step.

---

## 1. Status

- **Current Phase:** Phase 1 — Complete; Ready for Phase 2 — Connect Gemini (GATE)
- **Current Step:** Phase 1.6 Complete (live Render + Neon verified, tests passing, Bible updated).
- **What works:** Neon PostgreSQL database (`pgvector` + 5 core tables), FastAPI backend with Bearer-token auth on all endpoints, live Render deployment at `https://bingo-ai-cyyd.onrender.com`, saving and reading items, and 3/3 automated tests.
- **What is broken / missing:** No MCP tools or Gemini connection yet (starts in Phase 2).

---

## 2. Next step

Start **Phase 2: Connect Gemini (GATE)**:
1. Build the MCP endpoint (`POST /mcp` StreamableHTTP) with initial `get_briefing` (fixed text), `capture` (saves to `inbox`, replies `"Saved"` fast), and `search` (exact-word search).
2. Give owner click-by-click steps to connect the MCP server in Gemini (`gemini.google.com` -> Settings -> Connected Apps -> Custom apps) and set up standing instructions.
3. Run the 20 typed + 20 voice scenarios to verify ≥90% tool-calling accuracy.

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
- `app/schema.sql` — PostgreSQL + `pgvector` schema (`items`, `inbox`, `links`, `settings`, `job_log`).
- `app/main.py` — FastAPI app with Bearer-token auth and `/health`, `POST /items`, `GET /items/{id}`.
- `tests/test_api.py` — Automated pytest suite for auth refusal and item save/read.
- `docs/BIBLE.md` — This file: single source of truth for architecture, state, and specs.
- `docs/DECISIONS.md` — Log of all project decisions, dates, and owner approvals.
- `docs/CHANGELOG.md` — Step-by-step history of what changed (newest at the bottom).
- `docs/IDEAS.md` — Out-of-scope ideas parked for after Version 1.
- `docs/OWNER_GUIDE.md` — Plain-language guide for the owner.

---

## 4. Architecture

- **Web App (Render Free Tier):** `https://bingo-ai-cyyd.onrender.com` — Python 3 + FastAPI + Uvicorn. Every endpoint requires `Authorization: Bearer <OWNER_API_TOKEN>`.
- **Database (Neon Free Tier, Asia Pacific Singapore):** PostgreSQL with `pgvector` enabled (`vector(768)`).
- **Accounts status:**
  - Database account (Neon): **Ready & Live**
  - Hosting account (Render): **Ready & Live** (`https://bingo-ai-cyyd.onrender.com`)
  - Groq account: *Later (Phase 3)*
  - Google Drive access: *Later (Phase 5)*
  - Telegram bot: *Later (Phase 6)*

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

- **`items`**: Main memory table. Fields: `id` (UUID), `user_id`, `department`, `kind`, `title`, `summary`, `content`, `state` (`active`/`inactive`), `created_at`, `last_touched_at`, `source_session_id`, `tags`, `labels`, `embedding` (`vector(768)`), `compressed` (bool), `drive_file_id`, `metadata` (JSONB).
- **`inbox`**: Raw input queue before background processing. Fields: `id`, `user_id`, `raw_text`, `source`, `status` (`new`/`processed`/`failed`), `error_message`, `item_id`, `created_at`, `processed_at`.
- **`links`**: Connections between items. Fields: `id`, `user_id`, `from_item_id`, `to_item_id`, `reason`, `created_at`.
- **`settings`**: Key-value JSONB settings per `user_id`. Fields: `user_id`, `key`, `value`, `updated_at`.
- **`job_log`**: Scheduler and worker run history. Fields: `id`, `user_id`, `job_name`, `status` (`ok`/`error`/`skipped`), `details`, `ran_at`.

---

## 7. Tool contract

Approved by owner on 2026-12-11 (Step 0.5). Exact JSON schemas and examples will be added as each tool is implemented in Phases 2–5.

| Tool | Purpose | Who triggers it |
|---|---|---|
| `get_briefing` | Start-of-chat summary: owner's rules, open Deadlines, Goals, Today, relevant items | Automatic (Gemini calls at start of chat) |
| `capture` | Instantly saves raw input (thoughts, tangents, research findings) to inbox; sorted in background | Automatic (Gemini calls for anything worth keeping) |
| `search` | Finds items by meaning and exact words (active first, then inactive) | Automatic (Gemini calls before saying "I don't know") |
| `get_item` | Opens one full item by id; counts as "selected" to reactivate inactive items | Automatic (Gemini calls when using a search result) |
| `manage_plan` | Single tool with `action`: `add`, `update`, `complete`, `drop`, `snooze`, `split`, `set_reminder`, `suggest_today`, `approve_today`, `next_step` | Automatic on natural requests (approving Today asks owner) |
| `log_session` | Saves short chat recap: title, key points, decisions, open items (server writes fallback after 30m idle) | Semi-automatic (on wrap-up or "log this session") |
| `forget` | Permanent delete from DB (and later Drive) | Manual confirmation required before deleting |

---

## 8. Settings

### Hidden settings (names only — values live in `.env` and Render Environment Variables)
- `DATABASE_URL` — Neon PostgreSQL connection string (`postgresql://...`).
- `OWNER_API_TOKEN` — Secret Bearer token required on every API endpoint.
- `OWNER_USER_ID` — Single-owner identifier (`owner`).

### Owner-changeable settings (defaults from ROADMAP.md Section 3)
| # | Setting | Default | Current value |
|---|---|---|---|
| 1 | How a task gets into Today | System suggests, owner approves | Default |
| 2 | Auto-save vs confirm | Save raw at once; ask before delete/merge | Default |
| 3 | Reminder pushiness | Ladder in Phase 6 | Default |
| 4 | Task splitting | Auto for tasks > ~30 min (toggleable) | Default |
| 5 | Capture by replying to Telegram bot | Yes | Default |
| 6 | Dump/Research overlap | One item with both labels | Default |
| 7 | Owner facts, people, session history | Shared base layer | Default |
| 8 | Quiet hours and time zone | No reminders 22:00–08:00 (ask owner) | Country: India, TZ: IST (+05:30), Quiet hours: None, Daily brief: 3x/day |
| 9 | What "forget" means | Permanent delete from DB + Drive after 1 confirmation | Default |
| 10 | Completed items | Marked done, then 7-day rule | Default |
| 11 | "Tied to the system" | Linked to open Deadline, Goal, or Today entry | Default |
| 12 | Keep open tasks active until done | OFF (ask owner in Phase 4) | OFF |

---

## 9. How to run, test, and deploy

- **Run locally:** `.\.venv\Scripts\python -m uvicorn app.main:app --reload`
- **Run unit tests:** `.\.venv\Scripts\python -m pytest -v`
- **Deploy:** Push to `main` on `https://github.com/RaghavNITAP/bingo-ai.git` (Render auto-deploys from `main`).

---

## 10. Test results

- **2026-12-11 (Unit tests, `pytest -v`):** 3/3 passed in 0.62s (`test_unauthenticated_requests_are_refused`, `test_wrong_token_is_refused`, `test_health_and_save_read_item`).
- **2026-12-11 (Live Neon + Render integration test):**
  - `GET /health` without token: `401` (0.67s)
  - `GET /health` with wrong token: `401`
  - `GET /health` with valid token: `200 {"status": "ok", "database": "connected"}` (0.33s warm)
  - `POST /items` -> `201`, `GET /items/{id}` -> `200` (test row cleaned up afterward).

---

## 11. Known problems and risks

- Owner's sleep and wake times are not fixed — resolved by setting quiet hours to **None** and daily brief to **3x/day** (all changeable settings).
- Gemini consumer **Custom apps (MCP)** documentation mentions a US-region requirement — owner needs to verify if it is visible in their India account before we build Phase 1–2.

---

## 12. Backups

*Not configured yet (planned for Phase 5).*
