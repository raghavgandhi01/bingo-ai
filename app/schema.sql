-- Phase 1 Foundation Schema for Bingo AI
-- Enables pgvector for 768-dimension meaning-search fingerprints.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    department TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'inactive')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_touched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source_session_id UUID NULL,
    tags TEXT[] NOT NULL DEFAULT '{}',
    labels TEXT[] NOT NULL DEFAULT '{}',
    embedding vector(768) NULL,
    compressed BOOLEAN NOT NULL DEFAULT FALSE,
    drive_file_id TEXT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_items_user_state ON items (user_id, state);
CREATE INDEX IF NOT EXISTS idx_items_user_dept ON items (user_id, department);
CREATE INDEX IF NOT EXISTS idx_items_last_touched ON items (last_touched_at);

CREATE TABLE IF NOT EXISTS inbox (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    raw_text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'gemini',
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'processed', 'failed')),
    error_message TEXT NULL,
    item_id UUID NULL REFERENCES items(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_inbox_user_status ON inbox (user_id, status);

CREATE TABLE IF NOT EXISTS links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    from_item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    to_item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_links_from ON links (from_item_id);
CREATE INDEX IF NOT EXISTS idx_links_to ON links (to_item_id);

CREATE TABLE IF NOT EXISTS settings (
    user_id TEXT NOT NULL DEFAULT 'owner',
    key TEXT NOT NULL,
    value JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS job_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    job_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ok', 'error', 'skipped')),
    details TEXT NOT NULL DEFAULT '',
    ran_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_job_log_ran_at ON job_log (ran_at DESC);
