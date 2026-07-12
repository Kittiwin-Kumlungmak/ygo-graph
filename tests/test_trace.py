"""T8c tracer tests — explore + combos, with edges inserted directly so verb
direction, archetype expansion, banlist-attach-not-filter, and treated_as
exclusion are tested independently of the classifier."""

import pytest

from ygo_graph import store, trace


CARDS = [
    {"id": 1, "name": "Seeker", "type": "Effect Monster", "desc": "x"},
    {"id": 2, "name": "FamOne", "type": "Effect Monster", "archetype": "Fam", "desc": "x"},
    {"id": 3, "name": "FamTwo", "type": "Effect Monster", "archetype": "Fam", "desc": "x"},
    {"id": 4, "name": "Payoff", "type": "Effect Monster", "desc": "x"},
    {"id": 5, "name": "FusionBoss", "type": "Fusion Monster", "desc": "x"},
    {"id": 6, "name": "MatCard", "type": "Effect Monster", "desc": "x"},
    {"id": 7, "name": "BanBoss", "type": "Effect Monster", "desc": "x",
     "banlist_info": {"ban_tcg": "Forbidden"}},
]
# (src, dst, dst_label, type, verb)
EDGES = [
    (1, None, "Fam", "archetype_ref", "searches"),   # Seeker searches a Fam card
    (2, 4, None, "mentions", "summons"),             # FamOne summons Payoff
    (2, 7, None, "mentions", "summons"),             # FamOne summons BanBoss (Forbidden)
    (5, 6, None, "mentions", "material"),            # FusionBoss summoned using MatCard
    (6, 4, None, "mentions", "searches"),            # MatCard searches Payoff
    (1, 4, None, "mentions", "treated_as"),          # identity — excluded from lines
]


@pytest.fixture
def g(db_path):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, CARDS)
        conn.executemany(
            "INSERT INTO edges (src, dst, dst_label, type, verb, weight, confidence, source) "
            "VALUES (?, ?, ?, ?, ?, 1.0, 1.0, 'test')",
            EDGES,
        )
    conn.close()
    return db_path


def _conn(db_path):
    return store.connect(db_path)


def test_explore_expands_archetype_and_labels_verb(g):
    conn = _conn(g)
    res = trace.explore(conn, 1, region="tcg")
    conn.close()
    by_id = {n.card_id: n for n in res.neighbors}
    assert set(by_id) == {2, 3}                    # Fam members
    assert by_id[2].verb == "searches"
    assert by_id[2].direction == "out"             # Seeker DOES searches -> FamOne
    assert by_id[2].via_archetype == "Fam"


def test_explore_shows_inbound_for_a_payoff(g):
    # Payoff (4) has no outgoing verb edges, but FamOne summons it and MatCard
    # searches it — a vanilla payoff's whole story is inbound.
    conn = _conn(g)
    res = trace.explore(conn, 4, region="tcg")
    conn.close()
    inbound = {n.card_id: n for n in res.neighbors if n.direction == "in"}
    assert inbound[2].verb == "summons"            # FamOne summons THIS
    assert inbound[6].verb == "searches"           # MatCard searches THIS


def test_explore_attaches_banlist_never_filters(g):
    conn = _conn(g)
    res = trace.explore(conn, 2, region="tcg")     # FamOne summons Payoff + BanBoss
    conn.close()
    by_id = {n.card_id: n for n in res.neighbors}
    assert 7 in by_id                              # Forbidden card still shown
    assert by_id[7].banlist_status == "Forbidden"  # status attached for the badge


def test_explore_excludes_treated_as(g):
    conn = _conn(g)
    res = trace.explore(conn, 1, region="tcg")
    conn.close()
    # Seeker -> 4 is treated_as (identity); must not appear as a neighbor.
    assert 4 not in {n.card_id for n in res.neighbors}


def test_combos_narration_and_loop(g):
    conn = _conn(g)
    lines = trace.combos(conn, [1, 4], region="tcg")   # deck = Seeker + Payoff
    conn.close()
    # Seeker searches a Fam card (FamOne, NEW) -> FamOne summons Payoff (in deck) -> loop
    loop = next(ln for ln in lines if ln.loops_to_deck)
    text = loop.narrate()
    assert 'Seeker searches a "Fam" card (FamOne)' in text
    assert "FamOne Special Summons Payoff" in text
    assert loop.steps[-1].target_id == 4


def test_combos_material_direction_reads_forward(g):
    conn = _conn(g)
    lines = trace.combos(conn, [5, 4], region="tcg")   # deck = FusionBoss + Payoff
    conn.close()
    text = next(ln for ln in lines).narrate()
    # material must read "FusionBoss is Summoned using MatCard", not backwards.
    assert "FusionBoss is Summoned using MatCard" in text
    assert "MatCard searches Payoff" in text


def test_combos_requires_a_new_card(g):
    conn = _conn(g)
    # deck already contains every reachable card -> no discovery line.
    lines = trace.combos(conn, [1, 2, 3, 4], region="tcg")
    conn.close()
    assert all(any(s.target_new for s in ln.steps) for ln in lines)


def test_region_validation(g):
    conn = _conn(g)
    with pytest.raises(ValueError, match="unknown region"):
        trace.explore(conn, 1, region="md")
    conn.close()
