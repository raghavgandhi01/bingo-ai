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

-- Phase 3 tables: threads, sessions, base_layer, duplicate_proposals

CREATE TABLE IF NOT EXISTS threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    subject TEXT NOT NULL,
    running_summary TEXT NOT NULL DEFAULT '',
    last_session_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_threads_user_subject ON threads (user_id, subject);

CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    thread_id UUID NULL REFERENCES threads(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    key_points JSONB NOT NULL DEFAULT '[]'::jsonb,
    decisions JSONB NOT NULL DEFAULT '[]'::jsonb,
    open_items JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_status ON sessions (user_id, status, last_activity_at DESC);

CREATE TABLE IF NOT EXISTS base_layer (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    category TEXT NOT NULL CHECK (category IN ('rule', 'fact', 'person')),
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, category, key)
);

CREATE TABLE IF NOT EXISTS duplicate_proposals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    item_a_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    item_b_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    similarity REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_dup_proposals_user_status ON duplicate_proposals (user_id, status);

-- Phase 4 tables & lifecycle upgrades: deadlines, goals, tasks, plan_versions, completed_wins

ALTER TABLE items DROP CONSTRAINT IF EXISTS items_state_check;
ALTER TABLE items ADD CONSTRAINT items_state_check CHECK (state IN ('active', 'inactive', 'dormant'));
ALTER TABLE items ADD COLUMN IF NOT EXISTS next_resurface_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS idx_items_resurface ON items (user_id, department, state, next_resurface_at);

CREATE TABLE IF NOT EXISTS deadlines (
    item_id UUID PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'owner',
    due_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'missed')),
    importance TEXT NOT NULL DEFAULT 'normal' CHECK (importance IN ('low', 'normal', 'high', 'critical')),
    ping_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_deadlines_user_due ON deadlines (user_id, status, due_at);

CREATE TABLE IF NOT EXISTS goals (
    item_id UUID PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'owner',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'done', 'dropped'))
);

CREATE INDEX IF NOT EXISTS idx_goals_user_status ON goals (user_id, status);

CREATE TABLE IF NOT EXISTS tasks (
    item_id UUID PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'owner',
    goal_id UUID NULL REFERENCES items(id) ON DELETE SET NULL,
    deadline_id UUID NULL REFERENCES items(id) ON DELETE SET NULL,
    bucket TEXT NOT NULL DEFAULT 'everyday' CHECK (bucket IN ('goal', 'everyday')),
    priority TEXT NOT NULL DEFAULT 'secondary' CHECK (priority IN ('primary', 'secondary')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'dropped')),
    size TEXT NOT NULL DEFAULT 'medium' CHECK (size IN ('tiny', 'small', 'medium', 'large')),
    estimated_minutes INT NULL,
    tiny_first_step TEXT NOT NULL DEFAULT '',
    sub_steps JSONB NOT NULL DEFAULT '[]'::jsonb,
    ping_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_priority ON tasks (user_id, status, priority);
CREATE INDEX IF NOT EXISTS idx_tasks_goal ON tasks (goal_id);

CREATE TABLE IF NOT EXISTS plan_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    version_num INT NOT NULL,
    old_core TEXT NOT NULL,
    change_reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_plan_versions_item ON plan_versions (item_id, version_num DESC);

CREATE TABLE IF NOT EXISTS completed_wins (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    win_text TEXT NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_completed_wins_user ON completed_wins (user_id, completed_at DESC);

-- Phase 5: 1-line recall history for 60-day dormant items

CREATE TABLE IF NOT EXISTS history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    summary_line TEXT NOT NULL,
    drive_file_id TEXT NULL,
    archived_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_history_user_archived ON history (user_id, archived_at DESC);

-- Phase 6: Proactive notifications deduplication log

CREATE TABLE IF NOT EXISTS sent_notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    dedup_key TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL DEFAULT 'telegram',
    message_preview TEXT NOT NULL DEFAULT '',
    telegram_message_id BIGINT NULL,
    item_id UUID NULL REFERENCES items(id) ON DELETE SET NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_sent_notifications_user ON sent_notifications (user_id, sent_at DESC);
ALTER TABLE sent_notifications ADD COLUMN IF NOT EXISTS telegram_message_id BIGINT NULL;
ALTER TABLE sent_notifications ADD COLUMN IF NOT EXISTS item_id UUID NULL REFERENCES items(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_sent_notifications_tg_msg ON sent_notifications (user_id, telegram_message_id);

ALTER TABLE inbox ADD COLUMN IF NOT EXISTS reply_to_message_id BIGINT NULL;

CREATE TABLE IF NOT EXISTS scheduled_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'owner',
    message TEXT NOT NULL,
    send_at TIMESTAMPTZ NOT NULL,
    repeat_rule TEXT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'cancelled')),
    item_id UUID NULL REFERENCES items(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_scheduled_messages_due ON scheduled_messages (user_id, status, send_at);
