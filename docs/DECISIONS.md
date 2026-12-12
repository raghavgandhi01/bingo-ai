# BINGO AI — Decisions Log

Every design or scope decision is recorded here with date, what was decided, why, and who approved it.

---

## 2026-12-11 — Personal Tool Security Scope (Trimming Heavy Security)
- **What:** Keep a simple secret/token lock on the public web app link, keep API keys in `.env`/host secrets, and keep the 1-line Telegram owner ID check in Phase 6. Trim/skip database Row-Level Security (RLS) in Phase 1.1 and any heavy Phase 8.3 security audit (still verify public link is locked and no secrets are in code). Keep `user_id` on every record for future flexibility.
- **Why:** Bingo AI is a personal single-owner tool and nothing is off-limits to outside companies (Locked Decision 12). Full multi-tenant RLS adds unnecessary complexity for v1.
- **Approved by:** Owner

## 2026-12-11 — Location, Quiet Hours, and Daily Brief Frequency (Step 0.2)
- **What:** Country: India; Time zone: IST (`+05:30`); Quiet hours: **None** (reminders allowed anytime); Daily brief: **3 times a day** (exact times configurable in settings).
- **Why:** Owner's sleep and wake times are not fixed.
- **Approved by:** Owner

## 2026-12-11 — Approved 7 Gemini Tools (Step 0.5)
- **What:** Approved the 7-tool contract (`get_briefing`, `capture`, `search`, `get_item`, `manage_plan`, `log_session`, `forget`).
- **Why:** Keeps the tool list small and unmistakable for Gemini while covering capture, recall, planning, session logging, and forgetting. (`manage_plan` may split out `plan_assist` in Phase 4.4 if voice testing shows it's too crowded.)
- **Approved by:** Owner

## 2026-12-11 — Multilingual (English/Hinglish/Hindi) Tool Synonyms & Avoiding OS-Hijacked Words
- **What:** Avoid Android OS-hijacked words like `"note"`, `"reminder"`, `"remind me"`, `"alarm"`, `"timer"`, and `"calendar event"` in MCP tool descriptions and instructions. Use OS-safe alternatives (`"ping"`, `"nudge"`, `"follow-up"`, `"memory"`, `"entry"`) plus concise, natural English, Hinglish, and Hindi trigger synonyms on all MCP tools (`get_briefing`, `capture`, `search`, `get_item`, `log_session`, and all upcoming Phase 4–5 tools).
- **Why:** In Gemini Live (voice mode) on Android, words like `"note"` and `"reminder"` route to Android's built-in Keep/Tasks/Reminders/Calendar apps, and Live mode relies heavily on tool descriptions.
- **Approved by:** Owner (expanded 2026-12-12)
