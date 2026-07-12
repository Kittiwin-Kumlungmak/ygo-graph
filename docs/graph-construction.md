# How ygo-graph builds its knowledge graph

This doc explains the method behind ygo-graph: how raw card data becomes a
queryable graph, why it's built this way, and what tradeoffs that implies.
Written for understanding the system, not as an API reference (see the code
for that).

## 1. What "knowledge graph" means here

A knowledge graph is just two things: **nodes** (entities) and **edges**
(typed relationships between them), usually with weights or confidence scores
attached to edges. ygo-graph's nodes are Yu-Gi-Oh cards. Its edges are
relationships like "belongs to archetype X" or "this card's text mentions
that card by name."

Two things distinguish this from a typical relational table:

1. **Edges are typed and directional.** Not every relationship means the same
   thing — an archetype-membership edge and a "card text mentions this other
   card" edge have different implications for deckbuilding, so they're tagged
   separately (`type` column) rather than flattened into one join table.
2. **Traversal is the query pattern.** You don't look up one card — you start
   from a decklist and walk edges outward ("what connects to what I already
   have?") to find candidates. That's graph reasoning, not row lookup.

**Why SQLite, not a graph database (Neo4j, etc.)?** At this scale (~14k cards,
tens of thousands of edges), a dedicated graph database buys nothing — a
`(src, dst, type, weight)` table with indexes supports the traversal queries
this project needs, and SQLite is a single file, zero infra, trivial to ship
and version. Graph databases earn their keep at graph sizes or query
complexity (deep multi-hop traversal, live write-heavy graphs) this project
doesn't have. If that changes later, the `edges` table is the seam where a
migration would happen — nothing upstream needs to know.

## 2. The pipeline, end to end

```
YGOPRODeck API  →  SQLite (nodes)  →  extraction pass  →  SQLite (edges)  →  advisor queries
   [T1]              [T2/T3/T4]           [T5]              [T5]              [v1.1+]
```

**T1 — Fetch (`api.py`).** Two endpoints: `checkDBVer` (cheap version stamp)
and `cardinfo.php?misc=yes` (full card dump — id, name, type, race, attribute,
level, archetype, description text, banlist status per region).

**T2 — Store (`store.py`, `schema.sql`).** Cards land in a `cards` table.
Each row gets a `content_hash` — a SHA-256 over the fields that matter
(name, type, race, attribute, level, archetype, desc, banlist status),
computed with sorted-key JSON so it's stable across runs. This hash is the
whole incremental-update story: on the next sync, a card whose hash hasn't
changed doesn't need to be touched, re-extracted, or re-diffed downstream.

**T3 — Sync (`sync.py`).** Orchestrates T1→T2 with a safety-first shape:
skip the pull entirely if the version stamp hasn't changed; abort (never
delete) if a pull looks truncated or suspiciously small; do the whole
new+modified upsert in one transaction so a mid-write failure leaves the
store exactly as it was. This matters because a corrupted card table would
silently corrupt every edge extracted from it downstream — garbage in,
garbage graph.

**T4 — CLI (`cli.py`).** `python -m ygo_graph sync` — the operator interface
to the above.

**T5 — Extract (planned, not yet built).** This is where nodes become a
*graph*: reading each card's `desc` field and turning name/archetype mentions
into rows in the `edges` table. This is the part covered in depth below,
since it's the actual "graph construction" step — T1–T4 just gets you clean,
versioned nodes.

## 3. The edges model

```sql
CREATE TABLE edges (
  src        INTEGER NOT NULL,   -- card id this edge originates from
  dst        INTEGER,            -- resolved target card id (nullable)
  dst_label  TEXT,               -- unresolved target (archetype/name string)
  type       TEXT NOT NULL,      -- 'archetype_member' | 'mentions' | ...
  weight     REAL DEFAULT 1.0,   -- how strong is this relationship
  confidence REAL DEFAULT 1.0,   -- how sure is the extractor that this edge is real
  source     TEXT,               -- which extraction pass produced this
  FOREIGN KEY (src) REFERENCES cards(id)
);
```

Two design choices worth calling out:

- **`dst` vs `dst_label`.** Not every reference resolves cleanly to a card id.
  "Level 1 FIRE monster" in a card's text is a real relationship (a support
  card wants that kind of monster) but doesn't name one card — it's a class
  of cards. `dst_label` carries these unresolved/generic references so they
  aren't silently dropped, at the cost of the query layer having to handle
  both cases.
- **`confidence` is separate from `weight`.** `weight` is about deckbuilding
  relevance (how much does this edge matter for synergy). `confidence` is
  about extraction correctness (how likely is this edge to be a false
  positive). Conflating them would make it impossible to later say "trust
  this edge less" without also saying "this relationship matters less" —
  two different failure modes need two different knobs.

## 4. Extraction method: quote-anchored dictionary matching

### "Mentions" is a real game term, not our jargon

Yu-Gi-Oh's own rules define **"mentions"**: a card mentions another card if
that card's name is printed in its text. Konami uses this as a live mechanic —
*Ecclesia and the Dark Dragon* can summon "a Level 4 or lower monster that
mentions" Fallen of Albaz. Whole engines (Albaz/Branded, Tearlaments) are
designed around querying which cards mention which. So the relationship we
extract is not an abstraction we invented; it is a named mechanic players
already reason about, and our edge type is called `mentions` to match.

This is the payoff of building the graph: once mention edges exist, a card
effect like "a monster that mentions Fallen of Albaz" becomes a one-line query
over those edges.

### The two passes

- **Archetype membership — trivial, done first.** The card data already carries
  an `archetype` field. Blue-Eyes White Dragon arrives tagged
  `archetype: "Blue-Eyes"`. We emit one `archetype_member` edge per tagged card
  (`dst_label` = the archetype name, since archetypes are not themselves cards).
  No text scanning, no ambiguity.

- **Mention edges — the interesting pass.** For each card, find the other card
  names printed in its `desc` text and emit a `mentions` edge to each.

### Why we anchor on quotes

Official card text always prints a specific card name **in double quotes**:
*add 1 `"Blue-Eyes White Dragon"` from your Deck*. That quoting is Konami's own
"this is a card name" signal, and we exploit it directly:

1. Build a trie of every card name from the `cards` table.
2. Scan each `desc` for opening `"` characters. At each one, walk the trie to
   take the **longest** card name that matches starting there.
3. If the matched name resolves to a different card, emit a `mentions` edge
   (confidence 1.0 — a quoted exact name is unambiguous).

Anchoring on the opening quote does three things at once:

- **Kills false positives.** We never match a card whose name happens to be a
  common word ("Number", "Token") in running text — only names Konami actually
  quoted as names count. This is the precision-first choice.
- **Handles nested-quote names.** Cards like *Maxx "C"* contain quotes inside
  their own name. Anchoring on the *opening* quote and taking the longest trie
  match reads the full `Maxx "C"` correctly, where a naive "text between two
  quotes" parser would split it.
- **Naturally excludes generic archetype references.** Text like
  `"Blue-Eyes" monster` is quoted too, but no card is named exactly
  "Blue-Eyes" (the card is "Blue-Eyes White Dragon"), so the trie lookup fails
  and no `mentions` edge is created — correctly, because that phrase is a
  *category* constraint, not a mention of one card. Those generic constraints
  are deferred (see below).

**Longest-match still matters:** if both "Dark Magician" (a card) and a longer
card name beginning "Dark Magician ..." could start at the same quote, the
longer, more specific name wins.

**Self-mentions are dropped.** Almost every modern card quotes its own name in
the "You can only use each effect of `"..."` once per turn" clause. `A mentions
A` is noise, so a match resolving back to the source card is discarded — else
the graph gains ~14k junk self-loops.

**Why this over an ML approach (NER, embeddings) for v1:** the set of valid
targets is *closed and known* — every card name is already in the `cards`
table. No model beats an exact-match lookup against a ground-truth vocabulary
when the vocabulary is fully enumerable. It is deterministic, free to run, and
every edge is explainable ("matched quoted name X → card id Y").

**What is deliberately deferred (not silently ignored):**

- **Generic / category constraints** — "a Level 4 or lower monster that
  mentions it", "a FIRE monster", "a `"Blue-Eyes"` monster". These name a
  *class*, not one card. They are real relationships but need a small grammar,
  and — critically — the "monster that mentions X" case is a *query over the
  mention graph we are building*, so it stacks on top of this pass rather than
  competing with it. Tracked as a TODO.
- **Recall ceiling.** This extracts what is *written*. A support card that
  supports an archetype without naming any card gets no mention edge. Accepted
  in exchange for near-zero false positives.

## 5. Retrieval plan (how this graph gets queried)

The v1.1 deckbuilding advisor's query shape, given a decklist:

1. **Resolve** each decklist card to its id and archetype in the `cards` table.
2. **Traverse** the `edges` table outward from those ids (and from the
   deck's archetype) to collect candidate cards — one hop is enough for most
   synergy signals (archetype members, direct mentions); this is a
   breadth-first walk, not deep traversal, which is part of why SQLite is
   sufficient (§1).
3. **Filter** candidates against banlist status for the user's chosen region
   (`banlist_tcg`/`banlist_ocg`/`banlist_md`) — a hard gate, not a ranking
   factor: a Forbidden card is never a valid suggestion regardless of synergy
   score.
4. **Rank** remaining candidates by a combination of edge `weight` and
   `confidence`, plus (later) a meta-relevance signal not covered by this
   plan.
5. Return top-N with the edge(s) that justify each suggestion — so a
   recommendation is always explainable ("suggested because it's an
   archetype member" / "suggested because 3 of your cards mention it").

## 6. Pros, cons, and what this trades away

**Pros**
- Zero-cost incremental rebuilds: unchanged cards (by content hash) never
  need re-extraction.
- Every edge is explainable and auditable — no black-box scoring.
- No ML infrastructure, no GPU, no model versioning to manage for v1.
- SQLite means the whole graph ships as one file — easy to distribute,
  inspect with any SQLite tool, or fork.

**Cons**
- Recall-limited: relationships not stated in card text are invisible to
  this method (§4).
- Single-hop-friendly, not deep-traversal-friendly: if the advisor later
  needs multi-hop reasoning (e.g. "cards that support cards that support
  this archetype"), SQLite's `edges` table still works but query complexity
  grows linearly with hop depth in a way a native graph engine would handle
  more gracefully.
- No semantic similarity: two cards that are *thematically* similar but
  never mention each other by name get no edge at all. Embeddings-based
  similarity is the natural extension here, deliberately deferred.

## 7. Data science aspects worth naming explicitly

- **Content hashing as a change-detection primitive.** This is the same idea
  behind incremental build systems (Make, Bazel) applied to data: a stable
  hash over the fields that matter lets you skip work on anything unchanged,
  without needing to diff full objects or track dirty flags by hand.
- **Confidence as a first-class column, not a side channel.** Storing
  extraction confidence directly on the edge (rather than, say, a global
  quality threshold applied at extraction time) keeps the option open to
  re-rank or re-filter later without re-running extraction — the signal
  isn't thrown away at write time.
- **Evaluation strategy (planned for T5).** Precision matters far more than
  recall here — a wrong suggestion actively misleads a deckbuilder, while a
  missed one just means the advisor didn't help in that instance. The
  eventual eval: hand-label a sample of extracted edges as correct/incorrect,
  track precision by edge type, and only relax the matching rules if
  precision holds.
- **Where this could grow (v2+ direction, not planned work).** If recall
  becomes the bottleneck, the natural next layer is embedding-based
  similarity edges (`type='semantic_similarity'`) computed once per card and
  cached — additive to this graph, not a replacement for the dictionary
  layer, since exact-match edges will always be higher-confidence than
  learned-similarity ones.
