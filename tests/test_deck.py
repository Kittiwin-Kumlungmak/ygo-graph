"""Deck tests — .ydk parse/serialize (T6a) + legality validation (T6b)."""

import pytest

from ygo_graph import deck, store

YDK = """#created by ygo-graph tests
#main
89631139
89631139
89631139
46986414
#extra
3410461
!side
14558127
"""


def test_parse_sections_and_copies():
    d = deck.parse_ydk(YDK)
    assert d.main == [89631139, 89631139, 89631139, 46986414]
    assert d.extra == [3410461]
    assert d.side == [14558127]
    assert d.all_ids == d.main + d.extra + d.side
    assert d.skipped_lines == []


def test_round_trip_stable():
    d = deck.parse_ydk(YDK)
    once = deck.serialize_ydk(d)
    assert deck.serialize_ydk(deck.parse_ydk(once)) == once


def test_malformed_lines_skipped_not_fatal():
    d = deck.parse_ydk("#main\n89631139\nnot-a-passcode\n123abc\n#extra\n")
    assert d.main == [89631139]
    assert d.skipped_lines == ["not-a-passcode", "123abc"]


def test_ids_before_any_section_are_skipped():
    d = deck.parse_ydk("99999999\n#main\n89631139\n")
    assert d.main == [89631139]
    assert d.skipped_lines == ["99999999"]


def test_crlf_blank_lines_and_case_insensitive_markers():
    d = deck.parse_ydk("#MAIN\r\n89631139\r\n\r\n!SIDE\r\n14558127\r\n")
    assert d.main == [89631139]
    assert d.side == [14558127]


def test_empty_sections_and_comments():
    d = deck.parse_ydk("#comment only\n#main\n#extra\n!side\n")
    assert d.main == [] and d.extra == [] and d.side == []
    assert d.skipped_lines == []


def test_load_ydk_reads_file(tmp_path):
    p = tmp_path / "deck.ydk"
    p.write_text(YDK, encoding="utf-8")
    assert deck.load_ydk(p).main[0] == 89631139


# --- T6b: legality validation (banlist copy caps are the critical set) ------

def _card(cid, name, ctype="Effect Monster", ban_tcg=None, ban_ocg=None, alt=()):
    c = {"id": cid, "name": name, "type": ctype, "desc": "x",
         "card_images": [{"id": cid}] + [{"id": a} for a in alt]}
    info = {k: v for k, v in (("ban_tcg", ban_tcg), ("ban_ocg", ban_ocg)) if v}
    if info:
        c["banlist_info"] = info
    return c


FILLERS = [_card(1000 + i, f"Filler {i}") for i in range(45)]
SPECIALS = [
    _card(1, "Banned One", ban_tcg="Forbidden", ban_ocg="Limited"),
    _card(2, "Semi One", ban_tcg="Semi-Limited"),
    _card(3, "Fusion Guy", ctype="Fusion Monster"),
    _card(4, "Some Spell", ctype="Spell Card"),
    _card(5, "Some Token", ctype="Token"),
    _card(6, "Some Skill", ctype="Skill Card"),
    _card(500, "Alt Hero", alt=(9500,)),
]


@pytest.fixture
def vconn(db_path):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, FILLERS + SPECIALS)
    yield conn
    conn.close()


def _deck(main=None, extra=None, side=None):
    return deck.Deck(main=main or [], extra=extra or [], side=side or [])


def _legal_main(n=40):
    return [1000 + i for i in range(n)]


def _codes(result):
    return [i.code for i in result.issues]


def test_legal_deck_passes(vconn):
    r = deck.validate(vconn, _deck(main=_legal_main(), extra=[3], side=[1041]))
    assert r.legal and r.issues == ()
    assert "legal" in r.summary()


def test_main_size_bounds(vconn):
    assert "main_size" in _codes(deck.validate(vconn, _deck(main=_legal_main(39))))
    too_big = _legal_main(45) + [1000 + i for i in range(16)]  # 61 entries
    assert "main_size" in _codes(deck.validate(vconn, _deck(main=too_big)))


def test_extra_and_side_size_bounds(vconn):
    r = deck.validate(vconn, _deck(main=_legal_main(), extra=[3] * 16))
    assert "extra_size" in _codes(r)
    r2 = deck.validate(vconn, _deck(main=_legal_main(), side=[1041] * 16))
    assert "side_size" in _codes(r2)


def test_copy_cap_default_three(vconn):
    r = deck.validate(vconn, _deck(main=_legal_main(37) + [1040] * 4))  # 4 copies
    assert "copy_cap" in _codes(r)
    assert '4x "Filler 40"' in r.summary()


def test_copy_cap_forbidden_limited_semi_per_region(vconn):
    # Forbidden in TCG: even ONE copy is illegal…
    r = deck.validate(vconn, _deck(main=_legal_main(39) + [1]), region="tcg")
    assert "copy_cap" in _codes(r)
    # …but the same card is Limited in OCG: one copy legal, two copies not.
    r_ocg1 = deck.validate(vconn, _deck(main=_legal_main(39) + [1]), region="ocg")
    assert "copy_cap" not in _codes(r_ocg1)
    r_ocg2 = deck.validate(vconn, _deck(main=_legal_main(38) + [1, 1]), region="ocg")
    assert "copy_cap" in _codes(r_ocg2)
    # Semi-Limited (TCG): two copies fine, three not.
    assert "copy_cap" not in _codes(
        deck.validate(vconn, _deck(main=_legal_main(38) + [2, 2])))
    assert "copy_cap" in _codes(
        deck.validate(vconn, _deck(main=_legal_main(37) + [2, 2, 2])))


def test_copy_cap_counts_across_sections_and_alt_arts(vconn):
    # 3 canonical copies in main + 1 ALT-ART copy in side = 4 of the same card.
    r = deck.validate(vconn, _deck(main=_legal_main(37) + [500] * 3, side=[9500]))
    assert "copy_cap" in _codes(r)
    assert '4x "Alt Hero"' in r.summary()


def test_zone_typing(vconn):
    # Extra Deck monster in main…
    r = deck.validate(vconn, _deck(main=_legal_main(39) + [3]))
    assert "extra_in_main" in _codes(r)
    # …spell in extra…
    r2 = deck.validate(vconn, _deck(main=_legal_main(), extra=[4]))
    assert "main_in_extra" in _codes(r2)
    # …fusion in extra is fine.
    assert deck.validate(vconn, _deck(main=_legal_main(), extra=[3])).legal


def test_unplayable_types_flagged(vconn):
    r = deck.validate(vconn, _deck(main=_legal_main(38) + [5, 6]))
    codes = _codes(r)
    assert codes.count("unplayable") == 2


def test_unknown_id_reported(vconn):
    r = deck.validate(vconn, _deck(main=_legal_main(39) + [99999999]))
    assert "unknown_id" in _codes(r)


def test_validate_unknown_region_rejected(vconn):
    with pytest.raises(ValueError, match="unknown region"):
        deck.validate(vconn, _deck(main=_legal_main()), region="md")
