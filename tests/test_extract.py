"""T5 extraction tests: archetype pass, mention pass, and the tricky cases
(longest-match, self-mention, nested quotes, prefix false-positives)."""

from ygo_graph import extract, store


def _seed(db_path, cards):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, cards)
    conn.close()


CARDS = [
    # Short name that is a prefix of a longer card name (longest-match probe).
    {"id": 1, "name": "Alpha", "archetype": "Alphas", "desc": "A base monster."},
    {"id": 2, "name": "Alpha Dragon", "archetype": "Alphas",
     "desc": 'Reveal 1 "Alpha" in your hand; Special Summon this card.'},
    # Mentions the LONGER name (must beat the "Alpha" prefix) and also "Alpha".
    {"id": 3, "name": "Caller",
     "desc": 'Add 1 "Alpha Dragon" from your Deck; you can also reveal "Alpha".'},
    # Self-mention only -> no edge; no archetype -> isolated.
    {"id": 4, "name": "Gamma",
     "desc": 'You can only use this effect of "Gamma" once per turn.'},
    # Nested-quote name, no archetype, mentions nothing -> isolated.
    {"id": 5, "name": 'Maxx "C"', "desc": "Draw 1 card."},
    # Mentions the nested-quote name.
    {"id": 6, "name": "Handtrap", "desc": 'Send "Maxx "C"" to the GY.'},
    # Quoted ARCHETYPE name ("Alphas") that is not itself a card -> no mention,
    # and must NOT prefix-match the card "Alpha". No archetype -> isolated.
    {"id": 7, "name": "Sentinel", "desc": 'Special Summon 1 "Alphas" monster.'},
]


def test_archetype_edges(db_path):
    _seed(db_path, CARDS)
    extract.extract(db_path)
    conn = store.connect(db_path)
    rows = conn.execute(
        "SELECT src, dst_label FROM edges WHERE type='archetype_member' ORDER BY src"
    ).fetchall()
    conn.close()
    assert [(r["src"], r["dst_label"]) for r in rows] == [(1, "Alphas"), (2, "Alphas")]


def test_mention_longest_match_beats_prefix(db_path):
    _seed(db_path, CARDS)
    extract.extract(db_path)
    conn = store.connect(db_path)
    dsts = {r["dst"] for r in conn.execute(
        "SELECT dst FROM edges WHERE type='mentions' AND src=3"
    )}
    conn.close()
    # Caller mentions Alpha Dragon (id 2, longest) AND Alpha (id 1).
    assert dsts == {1, 2}


def test_self_mention_excluded(db_path):
    _seed(db_path, CARDS)
    extract.extract(db_path)
    conn = store.connect(db_path)
    n = conn.execute("SELECT COUNT(*) FROM edges WHERE type='mentions' AND src=4").fetchone()[0]
    conn.close()
    assert n == 0


def test_nested_quote_name_matched(db_path):
    _seed(db_path, CARDS)
    extract.extract(db_path)
    conn = store.connect(db_path)
    dsts = {r["dst"] for r in conn.execute(
        "SELECT dst FROM edges WHERE type='mentions' AND src=6"
    )}
    conn.close()
    assert dsts == {5}  # Handtrap mentions Maxx "C" (id 5)


def test_quoted_archetype_is_not_a_prefix_false_positive(db_path):
    _seed(db_path, CARDS)
    extract.extract(db_path)
    conn = store.connect(db_path)
    n = conn.execute("SELECT COUNT(*) FROM edges WHERE type='mentions' AND src=7").fetchone()[0]
    conn.close()
    # "Alphas" is an archetype, not a card, and must NOT match the card "Alpha".
    assert n == 0


def test_result_counts_and_isolated(db_path):
    _seed(db_path, CARDS)
    result = extract.extract(db_path)
    assert result.cards == 7
    assert result.archetype_edges == 2
    # Caller: {1,2}=2, Alpha Dragon: {1}=1, Handtrap: {5}=1  -> 4 mentions.
    assert result.mention_edges == 4
    # Gamma(4), Maxx "C"(5)? Maxx "C" is mentioned by Handtrap so NOT isolated.
    # Isolated (no edge in or out): Gamma(4), Sentinel(7). Alpha/AlphaDragon have
    # archetype edges; Caller/Handtrap have outgoing; Alpha & Maxx"C" are dst of
    # incoming mentions.
    assert result.isolated == 2


def test_extract_is_idempotent(db_path):
    _seed(db_path, CARDS)
    first = extract.extract(db_path)
    second = extract.extract(db_path)
    assert (first.archetype_edges, first.mention_edges) == \
           (second.archetype_edges, second.mention_edges)
    conn = store.connect(db_path)
    total = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    conn.close()
    assert total == first.archetype_edges + first.mention_edges


def test_reextract_reflects_card_changes(db_path):
    _seed(db_path, CARDS)
    extract.extract(db_path)
    # A later sync rewrites Gamma to now quote another card.
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, [{"id": 4, "name": "Gamma",
                                   "desc": 'Add 1 "Alpha" from your Deck.'}])
    conn.close()
    extract.extract(db_path)
    conn = store.connect(db_path)
    dsts = {r["dst"] for r in conn.execute(
        "SELECT dst FROM edges WHERE type='mentions' AND src=4")}
    conn.close()
    assert dsts == {1}


def test_stats_shape(db_path):
    _seed(db_path, CARDS)
    extract.extract(db_path)
    s = extract.stats(db_path)
    assert s.by_type == {"archetype_member": 2, "mentions": 4}
    assert s.total_edges == 6
    assert s.archetypes == 1  # only "Alphas"
    assert s.isolated == 2
    # Alpha (id 1) is mentioned by Caller and Alpha Dragon -> top with degree 2.
    assert s.top_mentioned[0] == ("Alpha", 2)


def test_summaries_render(db_path):
    _seed(db_path, CARDS)
    r = extract.extract(db_path)
    text = r.summary()
    assert "archetype_member" in text and "mentions" in text
    s = extract.stats(db_path).summary()
    assert "most-mentioned" in s and "Alpha" in s


def test_stats_empty_graph(db_path):
    _seed(db_path, [{"id": 1, "name": "Lonely", "desc": "Does nothing."}])
    extract.extract(db_path)
    s = extract.stats(db_path)
    assert s.total_edges == 0
    assert s.by_type == {}
    assert s.isolated == 1
    assert s.top_mentioned == []
