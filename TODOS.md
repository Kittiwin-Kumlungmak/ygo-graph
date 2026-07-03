# TODOS

## Edge Extraction (T5)

- **Priority:** P0
- **Description:** Implement dictionary-based edge extraction to populate the edges table with archetype memberships and generic card references (e.g., "Level 1 FIRE" in trap descriptions).
- **Implementation:** Longest-match word-boundary dictionary extraction over card name + description fields. Pre-populate with known archetypes from schema. Support both archetype resolution (card → archetype id) and lazy name references (dst_label only, resolved later).
- **Tests required:** Archetype matching, edge weight calibration, false positive minimization
- **Scope:** Full extraction pipeline; may require cross-pass iteration (v1.5 if complex)

## Master Duel Support (v1.5)

- **Priority:** P1
- **Description:** Add `banlist_md` population. Requires solving YGOPRODeck API limitation: MD uses different card IDs than TCG/OCG.
- **Blocker:** YGOPRODeck API currently returns no MD banlist data. Solution: cross-index via card name (lossy for renames) or use external ID-mapping source.
- **Scope:** Research + schema already prepared (banlist_md column exists, NULL in v1)
- **Timeline:** Post-launch iteration, deferred per user request

## Deckbuilding Advisor (v1.1+)

- **Priority:** P0
- **Description:** Query interface to recommend synergistic cards for a given deck. Combines banlist constraints (region-specific), archetype membership, and generic reference edges.
- **Implementation:** Multi-factor ranking: archetype synergy (high), banlist status (hard gate), reference weight (medium). Start with all-fields search, then refine by user filter.
- **Tests required:** Ranking correctness, banlist application, edge case handling
- **Scope:** CLI command `ygo-graph advise [--deck FILE] [--region TCG|OCG|MD]`

## API/Service Layer (future)

- **Priority:** P2
- **Description:** Expose deckbuilding logic as HTTP API (FastAPI or similar) for front-end integration.
- **Scope:** Out of scope for v1; defer to v2+

## Retry/Backoff on API Calls

- **Priority:** P3
- **Description:** Add exponential backoff for transient failures on YGOPRODeck API. Currently fail-fast (acceptable at 2 requests/sync).
- **Implementation:** `tenacity` library or custom exponential backoff. 3 retries, 30s timeout max.
- **Scope:** Nice-to-have; current fail-fast acceptable

## Distribution / GitHub Actions

- **Priority:** P3
- **Description:** Create release workflow to publish package to PyPI and create GitHub Releases.
- **Implementation:** `.github/workflows/release.yml` triggered on VERSION tag push.
- **Scope:** Deferred; current usage is local/dev

---

## Completed

- **v0.1.0.0 (2026-07-03):** T1–T4 ingest pipeline. 33 tests, 98% coverage, all safety regressions verified.

