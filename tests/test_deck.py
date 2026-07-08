"""T6a deck I/O tests — .ydk parse/serialize (legality validation is T6b)."""

from ygo_graph import deck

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
