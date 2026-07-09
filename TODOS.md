# TODOS

## Generic mention constraints (T5 follow-up)

- **Priority:** P1
- **Description:** Extract category constraints that name a class rather than one card: "a Level 4 or lower monster that mentions it", "a FIRE monster", "a \"Blue-Eyes\" monster". These are real relationships but resolve to `dst_label` (a filter), not a single `dst` card id.
- **Note:** The "monster that mentions X" case is a *query over the mention graph already built by T5*, so it stacks on top of the concrete-mention pass rather than competing with it.
- **Scope:** Needs a small grammar for the class phrases; deferred out of the T5 core per design decision.

## Master Duel Support (v1.5)

- **Priority:** P1
- **Description:** Add `banlist_md` population. Requires solving YGOPRODeck API limitation: MD uses different card IDs than TCG/OCG.
- **Blocker:** YGOPRODeck API currently returns no MD banlist data. Solution: cross-index via card name (lossy for renames) or use external ID-mapping source.
- **Scope:** Research + schema already prepared (banlist_md column exists, NULL in v1)
- **Timeline:** Post-launch iteration, deferred per user request

## Hosted app + mobile (post-dogfood)

- **Priority:** P1
- **Description:** Next.js web app on Vercel + React Native (Expo) mobile, both against the FastAPI API on a persistent host (Fly/Railway/Render); card images to object storage/CDN.
- **Note:** The `/api/*` contract (OpenAPI at `/docs`) and the library-core split are already in place from T6c, so this is a client + hosting effort, not a rewrite.
- **Scope:** Deferred until the local htmx builder has been dogfooded enough to trust the advisor.

## Advisor ranking tuning (from dogfood)

- **Priority:** P2
- **Description:** Tune mention weights, tiebreaks, and staples list based on real-deck usage. Consider surprise/inverse-frequency ranking so obvious archetype cards don't dominate.
- **Context:** Outside voice (eng review) predicted named-only edges skew toward older cards; watch for it while dogfooding. Weights live in `advise.py` (INBOUND_WEIGHT/OUTBOUND_WEIGHT); staples in `staples.py`.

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

- **v0.3.0.0 (2026-07-09):** T6 advisor + deck builder (advise/deck/report/serve/ui) and T7 self-hosted images. Sectioned mention-weighted advisor, `.ydk` legality, thin FastAPI, zero-build htmx UI. 103 tests, 97% coverage. Dogfood gate passed on a real Blue-Eyes deck.
- **v0.2.0.0 (2026-07-03):** T5 edge extraction — archetype-membership + quote-anchored `mentions` passes, `extract`/`stats` CLI commands. 46 tests, 98% coverage. Live: 12,065 edges from 14,422 cards.
- **v0.1.0.0 (2026-07-03):** T1–T4 ingest pipeline. 33 tests, 98% coverage, all safety regressions verified.

