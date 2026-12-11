# BINGO AI — Project Bible

> Single source of truth for Bingo AI. Updated at the end of every step.

---

## 1. Status

- **Current Phase:** Phase 0 — Complete; Ready for Phase 1 — Foundation
- **Current Step:** Phase 0.3 Complete (Neon database & Render hosting accounts ready).
- **What works:** Project folder, git repository, docs structure, verified service facts, owner preferences, 7-tool contract approval, Neon account, and Render account.
- **What is broken / missing:** No database tables, backend code, or live deployment yet (starts in Phase 1).

---

## 2. Next step

Start **Phase 1: Foundation**:
1. Design and create the database tables in Neon (with `pgvector` enabled).
2. Build the FastAPI backend skeleton with owner-token authentication, health check, save item, and read item.
3. Deploy to Render, test the live public link, and update the Bible.

---

## 3. Directory map

- `ROADMAP.md` — Master project roadmap and builder rules (do not edit without owner).
- `.gitignore` — Keeps `.env` secrets and temporary build files out of git.
- `docs/BIBLE.md` — This file: single source of truth for architecture, state, and specs.
- `docs/DECISIONS.md` — Log of all project decisions, dates, and owner approvals.
- `docs/CHANGELOG.md` — Step-by-step history of what changed (newest at the bottom).
- `docs/IDEAS.md` — Out-of-scope ideas parked for after Version 1.
- `docs/OWNER_GUIDE.md` — Plain-language guide for the owner.

---

## 4. Architecture

Not built yet. Planned flow:
- **Owner** talks/types in **Gemini AI Pro app** -> connects via **MCP** to **our web app** -> uses **Groq** (background sorting/summarizing + 3 fast actions) and **Database** -> **5-minute scheduler** sends **Telegram** reminders.
- **Accounts status:**
  - Database account (Neon): **Ready**
  - Hosting account (Render): **Ready**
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

*To be designed in Phase 1 per ROADMAP.md Section 7.*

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

### Hidden settings (names only — values live in `.env`)
*None yet.*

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

*Not applicable yet (no code in Phase 0).*

---

## 10. Test results

*No tests run yet.*

---

## 11. Known problems and risks

- Owner's sleep and wake times are not fixed — resolved by setting quiet hours to **None** and daily brief to **3x/day** (all changeable settings).
- Gemini consumer **Custom apps (MCP)** documentation mentions a US-region requirement — owner needs to verify if it is visible in their India account before we build Phase 1–2.

---

## 12. Backups

*Not configured yet (planned for Phase 5).*
