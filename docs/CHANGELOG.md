# BINGO AI — Changelog

Newest entries at the bottom.

---

- **2026-12-11 (Phase 0, Step 0.1):** Initialized git repository, created `.gitignore`, and created initial `docs/` files (`BIBLE.md`, `DECISIONS.md`, `CHANGELOG.md`, `IDEAS.md`, `OWNER_GUIDE.md`). Recorded owner's security scope decision in `DECISIONS.md`.
- **2026-12-11 (Phase 0, Steps 0.2 & 0.4):** Recorded owner location/time zone (India, IST +05:30), no quiet hours, and 3x/day brief in `DECISIONS.md` and `BIBLE.md`. Researched and documented current facts/limits for Gemini MCP, Gemini Gems/Voice, free hosting (Cloudflare Workers / Render / Koyeb), free PostgreSQL+pgvector (Supabase / Neon), Groq free tier, and free embeddings in `BIBLE.md`.
- **2026-12-11 (Phase 0, Step 0.5):** Confirmed Gemini Custom Apps is available in India; owner approved the 7-tool contract. Updated `BIBLE.md`, `DECISIONS.md`, and `CHANGELOG.md`.
- **2026-12-11 (Phase 0, Step 0.3):** Owner created Neon (database) and Render (hosting) accounts. Phase 0 complete.
- **2026-12-11 (Phase 1, Steps 1.1–1.6):** Created PostgreSQL+`pgvector` schema (`items`, `inbox`, `links`, `settings`, `job_log`), FastAPI backend with Bearer-token auth, unit tests (3/3 passed), pushed to GitHub (`main`), deployed to Render (`https://bingo-ai-cyyd.onrender.com`), and verified live auth + Neon save/read. Phase 1 complete.
- **2026-12-11 (Phase 2, Steps 2.1–2.5):** Added `/mcp` StreamableHTTP server (`get_briefing`, `capture`, `search`) and stateless OAuth 2.0 + PKCE flow for Gemini Custom Apps. Connected to Gemini (`gemini.google.com`), verified typed and voice capture/retrieval on desktop & mobile, applied `readOnlyHint=True` on non-destructive tools and stronger anti-Google-Tasks routing descriptions. Phase 2 GATE passed.
- **2026-12-11 (Phase 2 tuning):** Updated `app/mcp_server.py` tool descriptions (`get_briefing`, `capture`, `search`) to remove `"note"` and add natural English, Hinglish, and Hindi voice/Live trigger synonyms. Recorded rule in `DECISIONS.md`.
- **2026-12-11 (Phase 3, Steps 3.1–3.7):** Connected Groq (`openai/gpt-oss-120b`) and Gemini Embedding 2 (`gemini-embedding-2`, 768 dims). Added background inbox worker with strict JSON validation + `dump` fallback, hybrid meaning+keyword search (active first), duplicate merge proposals, `get_item`, `log_session` + subject threads + 30-min idle fallback, and real `get_briefing`. 5/5 unit tests and live meaning-search test passed. Phase 3 complete.
- **2026-12-12 (Phase 3 tuning):** Removed `"reminder"` / `"remind me"` and built-in Android app names from `app/mcp_server.py` tool descriptions, replacing them with OS-safe triggers (`"ping"`, `"nudge"`, `"follow up"`, `"bata dena"`, `"ping kar dena"`). Updated `DECISIONS.md`.
