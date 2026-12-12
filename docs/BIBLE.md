# BINGO AI — Project Bible

> Single source of truth for Bingo AI. Updated at the end of every step.

---

## 1. Status

- **Current Phase:** Phase 4 — Built & Verified (Voice check Step 4.4 ready); Next: Phase 5 — Lifecycle and safety copy
- **Current Step:** Phase 4.1–4.9 Complete (`manage_plan` with 10 actions, Deadlines, Goals, Primary/Secondary Today, Tasks/Everyday, Plan Versions, Completed Wins, 3-day Dump/Research cycle, Base Layer).
- **What works:** 7 MCP tools (`get_briefing`, `search`, `plan_assist`, `get_item`, `capture`, `manage_plan`, `log_session`), single-call preloaded briefing, rich search, batched `manage_plan`, clean read/write `ToolAnnotations`, all `primary` tasks in Today, `<3` low-Today prompt, 2-second Groq fast helpers (`reasoning_effort='low'` on `120b`), deterministic fallbacks, plan version snapshots, 1-line Completed Wins, 3-day Dump/Research cycle, and 7/7 unit tests + live Neon test.
- **What is broken / missing:** Ready for owner's ~20 voice test prompts on `manage_plan` (Step 4.4 — split out `plan_assist` only if needed); `forget` tool and Google Drive backups come in Phase 5; Telegram reminders/6h checks come in Phase 6.

---

## 2. Next step

1. Owner runs quick voice test on `manage_plan` actions in Gemini Live (if Gemini garbles `focus` / `suggest_today`, split them out into `plan_assist`).
2. Start **Phase 5: Lifecycle and safety copy**:
   - Build `forget` tool (permanent delete after 1 confirmation).
   - Set up Google Drive access (click-by-click) + nightly full database backup & restore test.
   - Add nightly storage diet / `dormant` check + log pruning + 70% DB storage alert.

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
- `app/mcp_server.py` — `FastMCP` StreamableHTTP tool server (`get_briefing`, `capture`, `search`, `get_item`, `manage_plan`, `log_session`) with `ToolAnnotations` and English/Hinglish/Hindi triggers.
- `app/ai_clients.py` — Groq (`openai/gpt-oss-120b`, `reasoning_effort='low'`) classifier, summarizer, and 2-second planning helpers + Gemini Embedding 2 (`gemini-embedding-2`, 768-dim) client.
- `app/planning_service.py` — Planning & Progress engine (Deadlines, Goals, Primary/Secondary Today, Tasks/Everyday, Plan Versions, Completed Wins, 2s Groq fallbacks, Base Layer).
- `app/worker.py` — Background inbox processor (also creates structured task/deadline/goal rows & base facts), duplicate proposal detector, and 30-minute idle session closer.
- `app/search_service.py` — Hybrid meaning + exact-word search (active items first, then dormant, completed wins, inbox, and threads).
- `app/oauth.py` — Stateless single-owner OAuth 2.0 + PKCE endpoints for Gemini Custom Apps.
- `app/main.py` — FastAPI app with Bearer/JWT auth middleware, OAuth routes, REST endpoints (`/health`, `/items`, `/cron/idle-sessions`), and mounted `/mcp` server.
- `tests/test_api.py` — Automated pytest suite for auth refusal and item save/read.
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

- **`items`**: Main memory table. Fields: `id` (UUID), `user_id`, `department`, `kind`, `title`, `summary`, `content`, `state` (`active`/`inactive`/`dormant`), `created_at`, `last_touched_at`, `source_session_id`, `tags`, `labels`, `embedding` (`vector(768)`), `compressed` (bool), `drive_file_id`, `next_resurface_at` (3-day cyclic bring-back for Dump/Research), `metadata` (JSONB).
- **`deadlines`**: Hard due dates. Fields: `item_id` (PK/FK), `user_id`, `due_at`, `status` (`open`/`done`/`missed`), `importance`, `ping_at`.
- **`goals`**: Active aims (no horizon). Fields: `item_id` (PK/FK), `user_id`, `description`, `status` (`active`/`done`/`dropped`).
- **`tasks`**: Actionable items. Fields: `item_id` (PK/FK), `user_id`, `goal_id`, `deadline_id`, `bucket` (`goal`/`everyday`), `priority` (`primary`/`secondary`), `status`, `size`, `estimated_minutes`, `tiny_first_step`, `sub_steps` (JSONB, hidden until asked), `ping_at`.
- **`plan_versions`**: Old plan snapshots when a goal/task plan changes. Fields: `id`, `user_id`, `item_id`, `version_num`, `old_core`, `change_reason`, `created_at`.
- **`completed_wins`**: Lean 1-line ego-boost records kept after clearing finished tasks/deadlines/goals. Fields: `id`, `user_id`, `kind`, `title`, `win_text`, `completed_at`.
- **`inbox`**: Raw input queue before background processing. Fields: `id`, `user_id`, `raw_text`, `source`, `status` (`new`/`processed`/`failed`), `error_message`, `item_id`, `created_at`, `processed_at`.
- **`links`**: Connections between items. Fields: `id`, `user_id`, `from_item_id`, `to_item_id`, `reason`, `created_at`.
- **`settings`**: Key-value JSONB settings per `user_id`. Fields: `user_id`, `key`, `value`, `updated_at`.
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
| `get_briefing` | Start-of-chat summary: owner's rules, open Deadlines, Goals, Today, relevant items | Automatic (Gemini calls at start of chat) |
| `capture` | Instantly saves raw input (thoughts, tangents, research findings) to inbox; sorted in background | Automatic (Gemini calls for anything worth keeping) |
| `search` | Finds items by meaning and exact words (active first, then inactive) | Automatic (Gemini calls before saying "I don't know") |
| `get_item` | Opens one full item by id; counts as "selected" to reactivate inactive items | Automatic (Gemini calls when using a search result) |
| `manage_plan` | Write planner tool (`add`, `update`, `complete`, `drop`, `split`, `approve_today`, `set_ping`) + `batch` | Automatic on plan writes (approving Today asks owner) |
| `plan_assist` | Read-only planning assistant (`focus`, `suggest_today`, `show_substeps`) | Automatic when asking what's next / suggest Today / sub-steps |
| `log_session` | Saves short chat recap: title, key points, decisions, open items (server writes fallback after 30m idle) | Semi-automatic (on wrap-up or "log this session") |
| `forget` | Permanent delete from DB (and later Drive) | Manual confirmation required before deleting |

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

### Owner-changeable settings (defaults from ROADMAP.md Section 3)
| # | Setting | Default | Current value |
|---|---|---|---|
| 1 | How a task gets into Today | All `primary` tasks show in Today; if <3, suggest `secondary` promotions | Approved (2026-12-12) |
| 2 | Auto-save vs confirm | Save raw at once; ask before delete/merge | Default |
| 3 | Reminder cadence | 6h low-Today check + 3-day Dump/Research cycle (no snooze count/pushiness) | Approved (2026-12-12) |
| 4 | Task splitting | Sub-steps hidden until asked; tiny first step only on focus/open | Approved (2026-12-12) |
| 5 | Capture by replying to Telegram bot | Yes | Default |
| 6 | Dump/Research overlap | One item with both labels | Default |
| 7 | Owner facts, people, session history | Shared base layer | Default |
| 8 | Quiet hours and time zone | No reminders 22:00–08:00 (ask owner) | Country: India, TZ: IST (+05:30), Quiet hours: None, Daily brief: 3x/day |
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

- **2026-12-12 (Phase 4 unit tests, `pytest -v`):** 7/7 passed in 1.01s (auth refusal, REST item save/read, MCP 6-tool list + OAuth PKCE + `manage_plan`, invalid Groq fallback, IST date parser, deterministic split fallback).
- **2026-12-12 (Phase 4 live Neon + Groq 120B integration test):** Goal + Deadline + Primary/Secondary Tasks created; `suggest_today` (2.34s, fallback=False), `approve_today`, `focus` (1.57s, fallback=False), `split` (2.01s, fallback=False), `plan_versions` snapshot on Goal plan change, Deadline replacement, and Goal completion -> 1-line `completed_wins` + child task moved to `everyday` all passed.
- **2026-12-11 (Live Neon + Render integration test):**
  - `GET /health` without token: `401` (0.67s)
  - `GET /health` with wrong token: `401`
  - `GET /health` with valid token: `200 {"status": "ok", "database": "connected"}` (0.33s warm)
  - `POST /items` -> `201`, `GET /items/{id}` -> `200` (test row cleaned up afterward).

---

## 11. Known problems and risks

- Owner's sleep and wake times are not fixed — resolved by setting quiet hours to **None** and daily brief to **3x/day** (all changeable settings).
- Gemini consumer **Custom apps (MCP)** in India: confirmed working (`gemini.google.com/customize/connectors` uses OAuth 2.0 + PKCE).
- **Known Gemini UI limitation (2026-12-12):** Consumer Gemini web/Live enforces manual Allow/Deny on mutating MCP tools and sometimes fails to persist "Always allow" due to a known Gemini profile state bug or mixed read/write schemas. Mitigated by: (1) splitting strictly read-only `plan_assist` (`readOnlyHint=True, idempotentHint=True`) from write `manage_plan`, (2) preloading Today/promotions/`focus`/wins into `get_briefing` and full text into `search` so fewer calls fire, (3) adding `batch` to `manage_plan`, and (4) syncing schemas via `gemini.google.com/devmode` + re-adding connector (`myaccount.google.com/linkedapps`).

---

## 12. Backups

*Not configured yet (planned for Phase 5).*
