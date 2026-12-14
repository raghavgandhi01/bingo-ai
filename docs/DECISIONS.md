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

## 2026-12-12 — Phase 4 Simplified Planning, Primary/Secondary Today, Wins Log, and Dormant Lifecycle
- **What:**
  1. **Goals:** Drop `horizon` (no short/medium/long labels). Keep title, description, status.
  2. **Tasks:** Every task has a Goal tag or `everyday`, PLUS priority `primary` or `secondary`. Remove `snooze_count` and per-item `firmness`.
  3. **Today's List:** Automatically shows ALL open `primary` tasks (clean titles only — no sub-steps, no tiny first step). Tiny first step is shown only when focusing/opening one task (`focus` / `get_item`). Sub-steps are shown only when explicitly asked (`show_substeps`).
  4. **Low Today (< 3 primary tasks):** Prompt owner during chat (`get_briefing` / `suggest_today`) and every 6 hours via Telegram (Phase 6) to promote `secondary` tasks or add new ones.
  5. **Completion ("Wins"):** Finished tasks, deadlines, and goals are cleared from active lists (removing heavy body + embedding to save storage) and logged as a 1-line `"Completed: <title>"` win for motivation/ego boost. Missed deadlines are flagged for owner decision (never moved silently).
  6. **Dump & Research:** Default 3-day cyclic bring-back (1–2 due items surfaced per window) unless owner says `forget` or `dormant`.
  7. **Lifecycle & Storage (replacing 7-day auto-inactive):** Active `primary`/`secondary` tasks and goals never auto-expire after 7 days. Storage is kept tiny by shrinking completed items to 1-line wins and compressing `dormant` Dump/Research items (after Drive backup in Phases 5 & 7).
  8. **Updated `manage_plan` actions:** `add`, `update`, `complete`, `drop`, `split`, `show_substeps`, `focus`, `suggest_today`, `approve_today`, `set_ping`.
- **Why:** Reduces organizing friction, keeps Today clutter-free yet complete, preserves motivation via a wins log, and keeps storage lean without losing open tasks.
- **Approved by:** Owner

## 2026-12-12 — Uniform Read-Only Tool Annotations (`readOnlyHint=True, idempotentHint=True`)
- **What:** Reverted the `plan_assist` split and `get_briefing` preloading back to the `4e784bd` Phase 4 design, and set uniform `ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)` across all 6 MCP tools (`get_briefing`, `capture`, `search`, `get_item`, `manage_plan`, `log_session`).
- **Why:** Bingo AI is strictly a single-owner personal assistant; the owner requested that Gemini treat all tools uniformly as read-only (`readOnlyHint=True`, `idempotentHint=True`) to avoid repeated Allow/Deny confirmation dialogs without altering the existing 6-tool behavior.
- **Approved by:** Owner

## 2026-12-12 — Uniform Read-Only Tool Annotations (`readOnlyHint=True, idempotentHint=True`)
- **What:** Reverted the `plan_assist` split and `get_briefing` preloading back to the `4e784bd` Phase 4 design, and set uniform `ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)` across all 6 MCP tools (`get_briefing`, `capture`, `search`, `get_item`, `manage_plan`, `log_session`).
- **Why:** Bingo AI is strictly a single-owner personal assistant; the owner requested that Gemini treat all tools uniformly as read-only (`readOnlyHint=True`, `idempotentHint=True`) to avoid repeated Allow/Deny confirmation dialogs without altering the existing 6-tool behavior.
- **Approved by:** Owner

## 2026-12-12 — Separate `get_briefing` (Today-only) and `full_overview` (Today + Goals + Deadlines)
- **What:**
  1. `get_briefing` now returns ONLY Today (`primary` tasks + deadlines literally due today + missed deadlines), plus rules/resurfaced items/wins/threads — removing active Goals and future Deadlines.
  2. Added `full_overview` (with uniform `readOnlyHint=True, idempotentHint=True` and rich English/Hinglish/Hindi triggers) returning 3 distinct sections: **Today**, **Goals**, and **Deadlines** (due today, upcoming, missed).
  3. Kept general/`secondary` tasks out of both tools (only fetched separately when asked).
- **Why:** Prevents Today's checklist from mixing with broader Goals and future Deadlines while keeping a dedicated one-call overview of all three.
- **Approved by:** Owner

## 2026-12-12 — Phase 5: Drop `forget` Tool & Add `history` + 60-Day Dormant Shrink
- **What:**
  1. Dropped the `forget` MCP tool completely (replaced `forget` in the 7-tool list with `full_overview`, keeping all 7 tools uniformly `readOnlyHint=True, idempotentHint=True` with zero destructive prompts).
  2. Added a lightweight `history` table (`id`, `user_id`, `kind`, `title`, `summary_line`, `drive_file_id`, `archived_at`). Items marked `dormant` for **60 days** automatically shrink into a 1-line `history` record (and heavy body/embedding are cleared).
  3. Kept nightly Google Drive full database backup + restore test, automatic log pruning, and 70% of 1 GB storage alert.
- **Why:** A dedicated delete tool (`forget`) risks triggering Gemini permission popups; `manage_plan` already supports `drop`/`dormant`, and shrinking 60-day dormant items to 1-line `history` keeps Neon well below 70% of 1 GB for years.
- **Approved by:** Owner

## 2026-12-12 — Skip Phase 7 Compression & Phase 8.1 Failure Drills (Version 1 Complete)
- **What:**
  1. Skipped separate Phase 7 per-item Drive compression (keeping Phase 5's nightly full-DB Google Drive backup + `completed_wins` + 60-day `dormant` -> 1-line `history` shrink, since Neon is at ~0.93% of 1 GB).
  2. Skipped Phase 8.1 failure drills per owner preference.
  3. Completed `OWNER_GUIDE.md` and final `BIBLE.md` review. Simple web dashboard deferred to discuss next.
- **Why:** Owner confirmed 1-line `history` + nightly Drive backups already solve storage and safety cleanly without risking Groq compression dropping details.
- **Approved by:** Owner

## 2026-12-13 — Redesigned Telegram Scheduler, Silent Background Actions, `23:59` Default, and Removing `dormant`
- **What:**
  1. **Tier A Instant Alerts:** Standalone Telegram alerts fire ONLY at the target minute for custom `ping_at`, **`1h before`** deadlines, and **`Missed`** deadlines (removed separate `7d / 3d / 1d / morning` sweeps).
  2. **Daily Briefs (`09:00, 14:00, 20:30 IST`):** Thrice-daily summary shows Today's primary tasks + only deadlines due **under 48 hours** (plus missed).
  3. **6-Hour Low-Today Check (Option B):** Standalone Telegram check every 6h only when Today has `< 2` primary tasks (`0` or `1`), listing 3–5 top secondary candidates to pull in (no suggestion when `2+` primary tasks exist).
  4. **Every 3 Days (10:00 IST):** One Full Overview message (active Goals + all Deadlines) + one combined Dump & Research digest covering items from the **past 10 days**.
  5. **Dateless Deadline Default:** Date-only deadlines default to **`23:59 IST`** (end of night); explicit times are preserved.
  6. **Silent Background Telegram Actions:** Messages sent to the Telegram bot execute real DB actions (finish, delete, move deadline, promote, ping, or capture new) quietly in the background without chatty replies.
  7. **Removed `dormant`:** Replaced dormant tracking with the automatic 10-day window on Dump/Research digests; kept **Finish (`✓ Done`)** -> Wins and **Delete (`Drop`)** -> clean removal without adding a Win.
- **Approved by:** Owner

## 2026-12-14 — Scheduled Messages Table, Inline Telegram Actions, Reply Tracking, Short-Command Guard & Exact IST Confirmations
- **What:**
  1. **Dedicated `scheduled_messages` Table (Separate from Deadlines):** Requests like `"ping me / send me / remind me at [time]"` save into `scheduled_messages` (`status`: `pending` -> `sent` or `repeat_rule`: `daily`/`weekly`) and never produce `"Missed"` deadline alerts. Repeating daily briefings live in `settings` (`key='brief_times'`, default `09:00, 14:00, 20:30` IST), never as a deadline row.
  2. **Telegram Inline Action Buttons:** Every bot message about a specific item includes inline buttons (`✓ Done`, `Move`, `Snooze 1h`, `Delete`), handled securely via owner-only `callback_query` webhooks (`act:<op>:<uuid>`).
  3. **Reply-to-Message Targeting:** Bot alerts store `(telegram_message_id, item_id)` in `sent_notifications`, and incoming Telegram `reply_to_message.message_id` is saved on `inbox` so replies like `"done"`, `"delete it"`, `"snooze"`, or a new date/time act directly on that exact message's item.
  4. **Short-Command Clarify Guard:** Short command-like Telegram messages (`"delete it"`, `"done"`, `"move it"`, `"finish"`, etc.) without a clear target reply with `"Which one?"` instead of ever falling back into Dump.
  5. **Exact IST Schedule Confirmation:** Adding/updating a `scheduled_message`, `deadline`, `set_ping`, or `brief_times` returns exact formatted IST date and time (`scheduled_for` and `confirmation_text`) to confirm back to the owner.
  6. **Test Data Cleanup:** Purged remaining `"Delete it"` inbox rows and stale notification previews (`dump_digest:2026-12-13`, `brief:2026-12-14:0900`) while keeping owner's live goals (`5`), tasks (`7`), links (`2`), and base facts (`2`) intact.
- **Why:** Prevents accidental `"Missed"` alarms on simple pings, keeps daily briefings configurable without polluting deadlines, stops ambiguous short Telegram replies from turning into Dump noise, and gives 1-tap Telegram item control.
- **Approved by:** Owner
