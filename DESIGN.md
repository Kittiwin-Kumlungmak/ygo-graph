# Design System — ygo-graph

## Product Context
- **What this is:** A competitive Yu-Gi-Oh deck builder whose hero feature is an interactive **synergy graph** — you build your deck *on* a live network of card relationships (archetype membership + card mentions) drawn from a 14k-card knowledge graph.
- **Who it's for:** Competitive / meta Yu-Gi-Oh players (dogfooded by the builder first).
- **Space/industry:** TCG deck builders (peers: YGOPRODeck, EDOPro/YGO Omega, DuelingBook, Master Duel Meta; MTG: Moxfield, Archidekt).
- **Project type:** Web app (local FastAPI+htmx today → Next.js on Vercel + React Native later, same API).

## Memorable Thing
> **"I didn't know this card could do that."**

The graph is a **telescope, not a mirror**: its job is not to show the synergy
already inside your deck, but to *discover* cards, search lines, and combo
lines the duelist didn't know existed. Every decision below serves that
moment. Competitors show a pile of cards; ygo-graph shows you what you're
missing.

## Aesthetic Direction
- **Direction:** Dark competitive pro-tool, card-forward.
- **Decoration level:** Minimal. Card art is the color; chrome recedes to near-black so 14k pieces of vibrant art and the glowing graph stay legible.
- **Mood:** A duel field at night. Serious, dense, fast. Not a friendly marketing site.
- **Reference feel:** Master Duel's dark UI + Moxfield's speed + a graph tool (Obsidian-style) for the hero.

## Layout & Interaction Model
- **Approach:** **Discovery-first graph.** Two modes, one canvas:
  - **Explore mode (the hero):** an interactive graph telescope. Start from your
    deck or any searched card and walk outward. **Double-click a node to expand**
    its web one hop at a time (progressive disclosure — never a 14k-node
    hairball). A **combo-line rail** (right dock) narrates discovered paths
    step-by-step in duelist language, with a payoff line and one-click add.
  - **Build mode:** fast image-grid zones + search for rapid count edits and
    ratio work. Toggle in the top bar.
  - **Bottom dock (always visible, both modes):** Main/Extra/Side counts,
    monster/spell/trap ratio, legality bar with "banlist as of sync" date. The
    competitive glance never leaves.

### The five discovery principles (Explore mode)
1. **Frontier glows, deck dims.** Emphasis is INVERTED: cards you don't own are
   the bright discovery-blue objects (`#6FD3FF` ring + glow); your own cards are
   dim gold context. The brightest pixel on screen is always something new to you.
2. **Edges say what cards DO.** Never render the *word* "mentions" — edge
   labels are verbs (**searches, Special Summons, revives, discards, material
   for**) or nothing. Unclassified (NULL-verb) edges draw as thin, unlabeled
   links so the web stays complete; the **combo rail narrates verb-classified
   steps only** (every story guaranteed legible). ~1/3 of edges are expected
   to stay unlabeled — that is correct behavior, not a bug.
3. **Combo lines are paths.** Multi-hop chains through the graph ARE combo
   lines. The tracer finds them (deck card → … → payoff), highlights the path
   in gold, and narrates steps in the rail.
4. **Expand, don't drown.** Progressive disclosure via an explicit ⤢ expand
   control on each node (single click stays inspect — no double-click delay);
   expansions are capped (top-12 by rank + "show more") and hub nodes
   (Polymerization-class, degree >25) are rank-damped.
5. **Discovery is one click from action.** Every frontier node and combo step
   has an add button; copy caps + banlist gates enforce at add-time.

### Interaction rules (both modes)
- **Click a card/node = inspect** (detail panel: art, full text, stats, banlist
  per region). **Add = hover `+` or drag** — inspect and add never fight.
- **Copy cap enforced at add-time:** the `+` greys and shows `3/3` (or the
  banlist cap) once reached.
- **Client-side deck state, optimistic render.** Adds/removes update instantly;
  advise/validate calls debounce in the background (fixes the htmx MVP's
  per-action round-trip).
- **Region default: OCG.**
- **Graph rendering:** Cytoscape.js (deck-neighborhood scale, expand-on-click,
  path highlighting). Not Sigma/WebGL — that's for whole-database renders.
- **Max content width:** full-bleed app shell. Border radius: sm 6px
  (cards/nodes), md 8–9px (controls), lg 12–14px (panels).

### Data the design demands (backend prerequisites)
- **Edge verb classification (new extraction pass):** classify each mention edge
  by the text around the quoted name — "add 1 X from your Deck" → `searches`;
  "Special Summon 1 X" → `summons`; "from your GY" → `revives`; fusion-material
  lines → `material_for`; discard-cost lines → `discards`. Small keyword grammar
  over existing data; stored on the edge (e.g. `verb` column or subtype).
  Unlocks principles 2–3.
- **Combo tracer (new query):** path walk over existing edges from deck cards,
  2–3 hops, ranked by payoff (ends at a deck card or high-degree card) and by
  how many NEW cards the line introduces. Pure graph-walk on current data.

## Typography
- **Display / UI:** **Satoshi** (700/900) — geometric, modern, has spine without shouting. Buttons, tabs, card names, section labels.
- **Body / card text:** **DM Sans** (400/500) — dense YGO card text stays readable small.
- **Data / counts / legality:** **Geist Mono** (400/500/600, tabular figures) — deck counts, copy caps, confidence, dates. Fallback: JetBrains Mono.
- **Loading:** Satoshi via Fontshare; DM Sans + Geist Mono via Google Fonts. Self-host before Vercel launch.
- **Scale (px):** 11 (mono meta), 12–13 (UI/labels), 15 (body/card text), 18 (detail title), 32–40 (display).

## Color
- **Approach:** Restrained — one signature accent, everything else neutral; card art carries the color.
- **Background:** `#0E0F13`
- **Surface:** `#161922` · **Surface raised:** `#1E222D` · **Border:** `#2A2F3C`
- **Text:** `#ECEEF3` · **Muted:** `#8A91A3` · **Faint:** `#5A6072`
- **Accent — Millennium gold:** `#E8B54A` (active tab/region, primary buttons, focus, combo-line highlight, copy-count badge). Unmistakably Yu-Gi-Oh, the opposite of AI-slop purple.
- **Discovery blue:** `#6FD3FF` — the frontier color: rings/glow on cards you don't own, hot edge-verb labels, Explore-mode active state. Gold = what's yours / the traced line; **blue = what you haven't found yet.** These two must never swap roles.
- **Graph edges (functional):** archetype `#3FB8A0` (teal, solid) · mention-verb edges `#8B84E8` (violet, dashed) when unclassified; frontier edges take discovery blue; the active combo path takes gold.
- **Semantic:** legal `#5FBF77` · illegal / banlist `#E5654B`.
- **Dark mode:** dark IS the default and primary. A light theme is out of scope for v1 (card art and the graph read best on dark).

## Spacing
- **Base unit:** 4px.
- **Density:** Compact — competitive players want to see a lot at once.
- **Scale:** 2xs(2) xs(4) sm(8) md(12) lg(16) xl(24) 2xl(32) 3xl(48).

## Motion
- **Approach:** Minimal-functional everywhere, **except the graph.**
- **Graph:** intentional physics — nodes settle, edges draw in, the web re-forms when a card is added. This is the hero; motion sells "living web."
- **Easing:** enter(ease-out) exit(ease-in) move(ease-in-out). **Duration:** micro 80–120ms (hover/`+`), short 150–250ms (panel/detail), graph physics medium 300–500ms.

## Decisions Log
| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-07-09 | Initial design system | /design-consultation, grounded in competitor research (Moxfield speed, YGOPRODeck baseline, Cytoscape for graphs) |
| 2026-07-09 | Dark card-forward + millennium-gold accent | Card art is the color; gold is on-brand and anti-slop |
| 2026-07-09 | Graph-first layout (user choice) | Serves the memorable thing; bottom deck-dock keeps ratios/legality one glance away as the risk-mitigation |
| 2026-07-09 | Client-side deck state | Fixes the per-action round-trip that made the htmx MVP slow |
| 2026-07-09 | **Rev 2: discovery-first reframe** (user direction) | The graph's purpose is discovering NEW cards/combo lines, not mirroring in-deck synergy. Emphasis inverted (frontier glows, deck dims), verb-labeled edges, combo-line tracer, Explore/Build modes, discovery-blue added to the palette. Backend prerequisites: edge verb classification + combo tracer. |
| 2026-07-11 | **Rev 2.1: eng-review amendments** | Outside voice measured a recall hole (archetype-text refs = 0 edges → 0 combo lines on real modern decks): archetype_ref extraction is now a T8 prerequisite. Rail is verb-only; NULL-verb edges draw unlabeled. Explicit ⤢ expand control replaces double-click; hub caps/damping added. Explore never hides Forbidden (badge + gated add instead). |
