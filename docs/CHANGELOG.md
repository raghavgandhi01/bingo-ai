# BINGO AI — Changelog

Newest entries at the bottom.

---

- **2026-12-11 (Phase 0, Step 0.1):** Initialized git repository, created `.gitignore`, and created initial `docs/` files (`BIBLE.md`, `DECISIONS.md`, `CHANGELOG.md`, `IDEAS.md`, `OWNER_GUIDE.md`). Recorded owner's security scope decision in `DECISIONS.md`.
- **2026-12-11 (Phase 0, Steps 0.2 & 0.4):** Recorded owner location/time zone (India, IST +05:30), no quiet hours, and 3x/day brief in `DECISIONS.md` and `BIBLE.md`. Researched and documented current facts/limits for Gemini MCP, Gemini Gems/Voice, free hosting (Cloudflare Workers / Render / Koyeb), free PostgreSQL+pgvector (Supabase / Neon), Groq free tier, and free embeddings in `BIBLE.md`.
- **2026-12-11 (Phase 0, Step 0.5):** Confirmed Gemini Custom Apps is available in India; owner approved the 7-tool contract. Updated `BIBLE.md`, `DECISIONS.md`, and `CHANGELOG.md`.
- **2026-12-11 (Phase 0, Step 0.3):** Owner created Neon (database) and Render (hosting) accounts. Phase 0 complete.
- **2026-12-11 (Phase 1, Steps 1.1–1.6):** Created PostgreSQL+`pgvector` schema (`items`, `inbox`, `links`, `settings`, `job_log`), FastAPI backend with Bearer-token auth, unit tests (3/3 passed), pushed to GitHub (`main`), deployed to Render (`https://bingo-ai-cyyd.onrender.com`), and verified live auth + Neon save/read. Phase 1 complete.
