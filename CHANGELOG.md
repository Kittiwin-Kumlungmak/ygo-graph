# Changelog

All notable changes to ygo-graph will be documented in this file.

## [0.4.0.0] — 2026-07-09

The discovery data layer — the graph learns what cards DO, so it can surface
combo lines and cards you didn't know existed (the "telescope, not mirror"
hero feature).

### Added

- **T8a archetype-ref edges + verb classification** (`extract.py`, `verbs.py`):
  closes the recall hole a repo-grounded review measured — modern text says
  *"add 1 'Sky Striker' card"* (an archetype), not a card name, so competitive
  decks had zero mention edges. New `archetype_ref` edges (+6,056 live) plus a
  sentence-scoped verb classifier (`searches`/`summons`/`revives`/`discards`/
  `material`/`material_for`/`treated_as`) with precedence, negation guard, and
  identity handling. 74% verb coverage. `edges.verb` column + guarded migration.
  Real Dracotail deck: 0 → 114 discoverable combo lines.
- **T8c discovery tracer** (`trace.py`): `explore(card, region)` returns
  bidirectional 1-hop neighbors (a vanilla payoff like Blue-Eyes White Dragon is
  100% inbound — "who summons/revives this"); `combos(deck, region)` returns
  ranked, shape-deduped, direction-correct combo lines. Hub-damped, banlist
  attached-not-filtered.
- **Discovery + persistence API** (`serve.py`): `GET /api/explore`,
  `POST /api/combos`, saved-deck CRUD (`/api/decks`), `GET /api/status`, and CORS
  on all routes including `/images` (for the future Cytoscape canvas client).
- **DESIGN.md**: discovery-first design system (dark card-forward pro-tool,
  millennium-gold + discovery-blue, verb-labeled edges, combo rail).

### Changed

- Split the `material` verb into `material`/`material_for` so combo narration
  points the right way ("X is Summoned using Y" vs "X is material for Y").

### Notes

- Gate: the combo-line tracer was validated on real decks before building the API
  (`scripts/trace_gate.py`); the user judged the lines sensible/playable.
- Still deferred: the T9 frontend rebuild (Cytoscape Explore mode, Build mode,
  client-side deck state) and generic non-archetype constraints.

## [0.3.0.0] — 2026-07-09

The deckbuilding advisor and builder — the product the graph was built for.

### Added

- **T6a advisor core** (`advise.py`): `advise(deck_ids, region)` produces sectioned
  suggestions — archetype roster (reference, unranked), connected cards
  (mention-weighted: inbound 2.0 / outbound 1.0, ties by edge count → newest print →
  name), and a curated **staples** signal (`staples.py`) so graph-isolated hand
  traps/staples stay visible. Banlist hard-gate per region; in-deck cards excluded;
  `views` is display-only, never a rank input. Alt-art passcodes resolve to canonical
  ids. Emits a self-contained `advise-report.html` (image, text, reason, score per
  suggestion) — the validation artifact for judging quality on real decks.
- **T6b deck I/O + legality** (`deck.py`): forgiving `.ydk` parse/serialize
  (round-trip stable) plus `validate()` — section sizes (main 40-60, extra/side ≤15),
  per-region banlist copy caps (Forbidden/Limited/Semi counted by canonical id across
  all zones so alt-arts can't dodge the cap), Extra-Deck zone typing, and
  Token/Skill-Card rejection. `validate` CLI command.
- **T6c API** (`serve.py`): thin FastAPI layer — `search`, `card detail`, `advise`,
  `validate`, and local image serving with the cropped→full fallback (196 CDN-gap
  cards). All logic delegates to the library; OpenAPI at `/docs` is the contract for
  future web/mobile clients. `ygo-graph serve`.
- **T6d deck-builder UI** (`ui.py`): zero-build htmx frontend (vendored, offline).
  Card search with thumbnails + banlist badges, click-to-add with auto main/extra
  routing, one-copy-per-click removal, live legality bar ("banlist as of sync …"),
  the sectioned advisor panel updating as the deck changes, `.ydk` import/export, and
  region switch. Server holds no session state (deck lives in the form).
- **T7 self-hosted images** (`images.py`): polite, resumable, atomic-write fetcher for
  YGOPRODeck card images (small/cropped/full, alt arts included). `fetch-images`
  command. Live: 43,562 files / 4.6GB self-hosted.
- **Raw card-data browser** (`docs/card-browser.html`) for inspecting stored cards.

### Changed

- Edge type renamed `references` → `mentions` (official game term); documented across
  the graph explainer + design doc.
- `store.py` gained `resolve_ids()` (alt-art passcode resolution) and `REGION_COLUMNS`,
  shared by the advisor and validator. Added `idx_edges_src` / `idx_edges_dst`.
- Dependencies: `fastapi`, `uvicorn`, `python-multipart` (+ `httpx` for tests).

### Notes

- v1 promise is **synergy completeness + legality**, not a meta oracle (no usage data).
  Generic-constraint edges ("a Fusion Normal Spell", "a FIRE monster") remain deferred
  (TODOS) — the curated staples list covers the sharpest gap for now.
- 103 tests, 97% coverage. Dogfood gate on a real Blue-Eyes deck: passed.

## [0.2.0.0] — 2026-07-03

### Added

- **T5 edge extraction** (`extract.py`): rebuilds the `edges` graph from stored cards in two passes.
  - **Archetype membership**: one `archetype_member` edge per card carrying an `archetype` field (target held in `dst_label`).
  - **Mentions**: quote-anchored longest-match over each card's `desc`. Uses Yu-Gi-Oh's own "mentions" mechanic — a card mentions another when its name is printed in the text. A trie of card names finds the longest name after each opening `"`, and requires the closing `"` so a quoted span matches a card name exactly. Handles nested-quote names (`Maxx "C"`), excludes self-mentions, and rejects prefix false-positives ("Alpha" inside "Alphas").
  - Full-rebuild + single transaction = idempotent; re-running yields the identical graph.
- **CLI commands**: `ygo-graph extract` (build the graph) and `ygo-graph stats` (edge counts by type, archetype count, isolated cards, most-mentioned cards).
- **Docs**: `docs/graph-construction.md` design write-up and interactive HTML explainers (`graph-explainer.html`, `extraction-demo.html`) teaching the method.

### Changed

- Edge type renamed `references` → `mentions` across code and docs to match the official game term.

### Notes

- Live run: **12,065 edges** from 14,422 cards (8,699 archetype_member, 3,366 mentions, 646 archetypes, 4,769 isolated). Top mentioned: Polymerization, Dark Magician, Fallen of Albaz.
- Generic category constraints ("a monster that mentions X", "a FIRE monster") are deferred — they query the mention graph rather than name one card. Tracked in TODOS.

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

