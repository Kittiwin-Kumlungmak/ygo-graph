# Changelog

All notable changes to ygo-graph will be documented in this file.

## [0.1.0.0] — 2026-07-03

### Added

- **T1 API client** (`api.py`): YGOPRODeck API integration with `check_db_version()` and `fetch_all_cards()` for retrieving the full card database.
- **T2 SQLite store** (`store.py`): Relational schema with multi-region banlist support (TCG, OCG, MD). Content-hash-based change detection for incremental updates.
- **T3 Sync orchestration** (`sync.py`): Atomic transactional upsert with critical safety guards:
  - `checkDBVer` gate to skip unnecessary pulls
  - Partial-pull guard prevents accidental wipe on suspicious shrinkage (<50% of existing cards)
  - Full ACID compliance with automatic rollback on write failure
  - Removed cards reported but not deleted (prevents orphaned edges in v1.5+)
- **T4 CLI** (`cli.py`): `python -m ygo_graph sync [--db PATH]` for incremental database refresh.
- **Comprehensive test suite**: 33 tests covering all T1–T4 layers, including regression-tier safety checks:
  - Empty pull rejection
  - Suspicious shrink rejection
  - Mid-transaction failure rollback
  - Banlist flattening and raw JSON preservation

### Technical Details

- **Python 3.11+** with `sqlite3` stdlib and `requests` for clean, testable API integration.
- **Deterministic versioning**: Content hashing uses canonical JSON (sorted keys) over tracked fields only (id, name, type, race, attribute, level, archetype, desc, ban_tcg, ban_ocg).
- **Schema**: 3-table design:
  - `cards`: 14 columns (id, name, type, race, attribute, level, archetype, desc, banlist_tcg, banlist_ocg, banlist_md, content_hash, raw_json, updated_at)
  - `sync_state`: single-row state tracker
  - `edges`: future-proofed for T5+ edge extraction (archetype membership, generic references)

### Not in Scope

- Edge extraction / dictionary-based reference resolution (T5+)
- Master Duel banlist support (API limitation; deferred to v1.5 pending ID-mapping solution)
- Distribution pipeline (GitHub Actions release)
- Retry/backoff on API calls (fail-fast acceptable at 2 requests/sync)

### Test Coverage

- **98% branch coverage** (only `__main__.py` shim uncovered — conventional pattern)
- **33 tests, 0.34s runtime**
- All API error paths tested (non-200, malformed JSON, empty responses, network errors)
- All store operations idempotent and transactionally safe
- Critical safety regressions: empty pull, suspicious shrink, mid-write failure all verified

