-- ygo-graph SQLite schema (v1). Idempotent: safe to run on every connect.

CREATE TABLE IF NOT EXISTS cards (
  id            INTEGER PRIMARY KEY,      -- YGOPRODeck passcode
  name          TEXT NOT NULL,
  type          TEXT,
  race          TEXT,
  attribute     TEXT,
  level         INTEGER,
  archetype     TEXT,                     -- structured membership (single, v1)
  desc          TEXT,
  banlist_tcg   TEXT,                     -- 'Forbidden'/'Limited'/'Semi-Limited'/NULL(=Unlimited)
  banlist_ocg   TEXT,
  banlist_md    TEXT,                     -- always NULL in v1 (not in API)
  content_hash  TEXT NOT NULL,
  raw_json      TEXT NOT NULL,            -- full card object, schema-drift insurance
  updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cards_archetype ON cards(archetype);

CREATE TABLE IF NOT EXISTS sync_state (
  id                INTEGER PRIMARY KEY CHECK (id = 1),
  database_version  TEXT,
  last_update       TEXT,
  synced_at         TEXT,
  card_count        INTEGER
);

-- Saved decks (T8c). `user_id` is a placeholder for the hosted/multi-user
-- future; today everything is the single local user (NULL).
CREATE TABLE IF NOT EXISTS decks (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     TEXT,
  name        TEXT NOT NULL,
  ydk         TEXT NOT NULL,
  region      TEXT NOT NULL DEFAULT 'ocg',
  updated_at  TEXT NOT NULL
);

-- Created now, populated in the extraction phase (T5+).
CREATE TABLE IF NOT EXISTS edges (
  src        INTEGER NOT NULL,
  dst        INTEGER,
  dst_label  TEXT,                        -- archetype/name targets not yet card-resolved
  type       TEXT NOT NULL,               -- archetype_member | mentions | archetype_ref
  verb       TEXT,                        -- searches|summons|revives|discards|material|treated_as|NULL
  weight     REAL DEFAULT 1.0,
  confidence REAL DEFAULT 1.0,
  source     TEXT,
  FOREIGN KEY (src) REFERENCES cards(id)
);
-- The advisor filters on both endpoints ("edges into my deck" / "edges out of it").
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst);
