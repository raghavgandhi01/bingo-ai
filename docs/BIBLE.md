# BINGO AI — Project Bible

> Single source of truth for Bingo AI. Updated at the end of every step.

---

## 1. Status

- **Current Phase:** Phase 0 — Preparation
- **Current Step:** 0.1 Complete (docs and git initialized); 0.2 In Progress (awaiting owner time zone, country, and quiet-hours preference)
- **What works:** Project folder, git repository, and documentation structure created.
- **What is broken / missing:** No accounts, code, or database created yet.

---

## 2. Next step

1. Confirm owner's time zone, country, and how they want quiet hours / morning brief handled (since sleep/wake times are not fixed).
2. Run Step 0.4 research (verify Gemini MCP connection requirements, standing instructions in Gemini app & voice mode, free host, free database with 5-min timer, Groq free limits, and free embeddings).
3. Propose the 7 Gemini tools in plain language for owner approval (Step 0.5) and give click-by-click setup steps for database + hosting accounts (Step 0.3).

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
  - Database account: *Pending (Phase 0.3)*
  - Hosting account: *Pending (Phase 0.3)*
  - Groq account: *Later (Phase 3)*
  - Google Drive access: *Later (Phase 5)*
  - Telegram bot: *Later (Phase 6)*

---

## 5. Verified facts

*To be populated in Step 0.4 with dates and sources.*

---

## 6. Data model

*To be designed in Phase 1 per ROADMAP.md Section 7.*

---

## 7. Tool contract

*To be proposed and approved by the owner in Step 0.5.*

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
| 8 | Quiet hours and time zone | No reminders 22:00–08:00 (ask owner) | *Pending owner input (flexible sleep/wake)* |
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

- Owner's sleep and wake times are not fixed — quiet hours and morning brief timing need a flexible or owner-chosen rule in Step 0.2.

---

## 12. Backups

*Not configured yet (planned for Phase 5).*
