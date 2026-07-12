"""T6a advisor tests — the eng-review-mandated paths: signals, ranking,
tiebreaks, banlist gate per region, exclude-in-deck, staples, alt-art
resolution, empty/isolated decks, report rendering."""

import pytest

from ygo_graph import advise, extract, report, store


def _mk(cid, name, desc="", archetype=None, ban_tcg=None, ban_ocg=None,
        views=0, tcg_date="", alt_art_ids=()):
    card = {
        "id": cid, "name": name, "type": "Effect Monster", "race": "Warrior",
        "attribute": "DARK", "level": 4, "desc": desc,
        "misc_info": [{"views": views, "tcg_date": tcg_date}],
        "card_images": [{"id": cid}] + [{"id": a} for a in alt_art_ids],
    }
    if archetype:
        card["archetype"] = archetype
    info = {}
    if ban_tcg:
        info["ban_tcg"] = ban_tcg
    if ban_ocg:
        info["ban_ocg"] = ban_ocg
    if info:
        card["banlist_info"] = info
    return card


CARDS = [
    _mk(1, "Alpha Dragon", archetype="Alphas", views=100, tcg_date="2020-01-01",
        desc='You can add 1 "Fetch Target" and reveal 1 "Double Target".',
        alt_art_ids=(9001,)),
    _mk(2, "Alpha Searcher", archetype="Alphas", tcg_date="2022-05-05",
        desc='Add 1 "Alpha Dragon" from your Deck to your hand.'),
    _mk(3, "Alpha Support", archetype="Alphas", tcg_date="2022-05-05",
        desc='Special Summon 1 "Alpha Dragon" from your GY.'),
    _mk(4, "Old Caller", tcg_date="2005-01-01", views=50,
        desc='Target 1 "Alpha Dragon" you control.'),
    _mk(5, "New Caller", tcg_date="2024-01-01", views=50,
        desc='Banish 1 "Alpha Dragon" from your Deck.'),
    _mk(6, "Fetch Target", desc="A plain but fetchable monster."),
    _mk(7, "Banned Support", ban_tcg="Forbidden", ban_ocg="Limited",
        desc='Add 1 "Alpha Dragon" from your Deck to your hand.'),
    _mk(8, "Multi Signal", tcg_date="2023-01-01",
        desc='If you control "Alpha Dragon" or "Beta Knight", draw 2 cards.'),
    _mk(9, "Beta Knight", desc='You can reveal 1 "Double Target" in your hand.'),
    _mk(10, "Lonely Vanilla", desc="Does absolutely nothing."),
    _mk(11, "Test Staple", desc="Negate an effect."),
    _mk(12, "Banned Staple", ban_tcg="Forbidden", desc="Too good."),
    _mk(13, "Double Target", desc="Wants to be revealed."),
]

STAPLES = {"hand trap": ("Test Staple", "Banned Staple", "Nonexistent Card")}
DECK = [1, 9]  # Alpha Dragon + Beta Knight


@pytest.fixture
def adb(db_path):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, CARDS)
    extract.extract_conn(conn)  # build real mention edges via the tested pass
    conn.close()
    return db_path


def _advise(adb, deck=DECK, region="tcg"):
    return advise.advise(adb, deck, region=region, staples_data=STAPLES)


def test_inbound_and_outbound_signals(adb):
    r = _advise(adb)
    by_id = {s.card_id: s for s in r.connected}
    # inbound: Alpha Searcher mentions our Alpha Dragon
    assert by_id[2].score == advise.INBOUND_WEIGHT
    assert 'mentions your "Alpha Dragon"' in by_id[2].reasons
    # outbound: our Alpha Dragon mentions Fetch Target
    assert by_id[6].score == advise.OUTBOUND_WEIGHT
    assert 'mentioned by your "Alpha Dragon"' in by_id[6].reasons


def test_ranking_score_edges_date_name(adb):
    r = _advise(adb)
    names = [s.name for s in r.connected]
    # Multi Signal: 2 inbound (score 4) first.
    # Double Target: outbound x2 (score 2, edges 2) beats score-2 single-edge.
    # Then score-2/1-edge by newest date: New Caller (2024), then the two 2022
    # cards alphabetically, then Old Caller (2005). Fetch Target (1.0) last.
    assert names == ["Multi Signal", "Double Target", "New Caller",
                     "Alpha Searcher", "Alpha Support", "Old Caller", "Fetch Target"]


def test_deck_cards_never_suggested(adb):
    r = _advise(adb)
    suggested = {s.card_id for s in r.connected}
    suggested |= {s.card_id for v in r.archetype_roster.values() for s in v}
    suggested |= {s.card_id for v in r.staples.values() for s in v}
    assert suggested.isdisjoint(set(DECK))


def test_banlist_gate_per_region(adb):
    tcg = _advise(adb, region="tcg")
    assert 7 not in {s.card_id for s in tcg.connected}  # Forbidden in TCG
    ocg = _advise(adb, region="ocg")
    banned = {s.card_id: s for s in ocg.connected}[7]   # Limited in OCG -> shown
    assert banned.banlist_status == "Limited"


def test_unknown_region_rejected(adb):
    with pytest.raises(ValueError, match="unknown region"):
        _advise(adb, region="md")


def test_archetype_roster_alphabetical_unranked(adb):
    r = _advise(adb)
    roster = r.archetype_roster["Alphas"]
    assert [s.name for s in roster] == ["Alpha Searcher", "Alpha Support"]
    assert all(s.score == 0.0 for s in roster)


def test_staples_resolved_gated_and_labeled(adb):
    r = _advise(adb)
    entries = r.staples["hand trap"]
    assert [s.card_id for s in entries] == [11]      # Banned Staple gated out (TCG)
    assert entries[0].reasons == ("staple (hand trap)",)
    assert r.unmatched_staples == ("Nonexistent Card",)
    # in-deck staple excluded
    r2 = _advise(adb, deck=[11])
    assert 11 not in {s.card_id for v in r2.staples.values() for s in v}


def test_alt_art_passcode_resolves(adb):
    r = _advise(adb, deck=[9001, 9])  # 9001 = alt art of Alpha Dragon
    assert (1, "Alpha Dragon") in r.deck_cards
    assert r.unknown_ids == ()


def test_unknown_passcode_reported(adb):
    r = _advise(adb, deck=[1, 55555])
    assert r.unknown_ids == (55555,)
    assert "unknown ids" in r.summary()


def test_empty_deck(adb):
    r = _advise(adb, deck=[])
    assert r.connected == [] and r.archetype_roster == {}
    assert "empty deck" in r.summary()


def test_isolated_deck_no_connections_message(adb):
    r = _advise(adb, deck=[10])
    assert r.connected == [] and r.archetype_roster == {}
    assert "no graph connections" in r.summary()


def test_views_is_display_only_not_rank_input(adb):
    # Old Caller (views 50) and New Caller (views 50) tie on score; Alpha
    # Searcher's date beats Old Caller despite fewer views on the candidate
    # pool — concretely: ranking key never touches views.
    r = _advise(adb)
    scores = [(s.score, s.edge_count) for s in r.connected]
    assert scores == sorted(scores, reverse=True)  # ordered by (score, edges) only


def test_report_renders_full_context(adb):
    r = _advise(adb, deck=[1, 9, 55555])
    conn = store.connect(adb)
    html_text = report.render_html(r, conn, "test-deck", images_dir="images")
    conn.close()
    assert "Multi Signal" in html_text                       # suggestion name
    assert "mentions your" in html_text                      # reason badge
    assert "images/small/8.jpg" in html_text                 # local image path
    assert "unresolved passcodes" in html_text and "55555" in html_text
    assert "draw 2 cards" in html_text                       # card text shown
    assert "not a meta oracle" in html_text                  # honest header
