"""T8a verb-classifier tests — the cases the outside voice measured as risky:
precedence conflicts, negation/except, treated_as identity, material lines,
sentence scoping, multi-occurrence resolution."""

from ygo_graph import verbs


def _v(text, quoted, is_extra=False):
    """Classify the verb for the first occurrence of `"quoted"` in text."""
    needle = f'"{quoted}"'
    start = text.index(needle)
    return verbs.classify(text, start, start + len(needle), is_extra)


def test_searches():
    assert _v('You can add 1 "Alpha" from your Deck to your hand.', "Alpha") == verbs.SEARCHES


def test_summons():
    assert _v('You can Special Summon 1 "Alpha" from your hand.', "Alpha") == verbs.SUMMONS


def test_revives_beats_summons_precedence():
    # "Special Summon ... from GY" is both summon and revive — revive is more specific.
    assert _v('Special Summon 1 "Alpha" from your GY.', "Alpha") == verbs.REVIVES
    assert _v('Special Summon 1 "Alpha" from your Graveyard.', "Alpha") == verbs.REVIVES


def test_discards():
    assert _v('Discard 1 "Alpha" to draw 2 cards.', "Alpha") == verbs.DISCARDS


def test_material_first_line_extra_deck():
    text = '1 "Fallen of Albaz" + 1+ Dragon monsters\r\nCannot be Fusion Summoned except...'
    assert _v(text, "Fallen of Albaz", is_extra=True) == verbs.MATERIAL


def test_material_for_keyword_is_reverse_orientation():
    # "as material" -> the quoted card is USED to make something (opposite of a
    # first-line material list). Distinct verb so narration points the right way.
    assert _v('You can use "Alpha" as Fusion Material for this summon.', "Alpha") \
        == verbs.MATERIAL_FOR


def test_treated_as_identity():
    text = 'This card\'s name is always treated as "Umi" while on the field.'
    assert _v(text, "Umi") == verbs.TREATED_AS


def test_negation_except_clause_is_null():
    # "except X" — X sits in a negated clause -> no verb (don't call it a search).
    text = 'Add 1 "Alpha" from your Deck to your hand, except "Beta".'
    assert _v(text, "Alpha") == verbs.SEARCHES     # the real search
    assert _v(text, "Beta") is None                # the excepted card


def test_negation_cannot_is_null():
    text = 'Cannot be Special Summoned, except by banishing "Alpha" from your GY.'
    assert _v(text, "Alpha") is None


def test_no_verb_returns_none():
    assert _v('While you control "Alpha", this card gains 500 ATK.', "Alpha") is None


def test_sentence_scoping_picks_the_right_effect():
    # Two effects; the verb must come from the span's OWN sentence, not bleed.
    text = 'Draw 1 card. You can add 1 "Alpha" from your Deck to your hand.'
    assert _v(text, "Alpha") == verbs.SEARCHES
    text2 = 'You can add 1 "Beta" from your Deck to your hand. Discard 1 "Alpha".'
    assert _v(text2, "Alpha") == verbs.DISCARDS   # not searches from the first sentence


def test_best_verb_prefers_actions():
    assert verbs.best_verb([None, verbs.TREATED_AS, verbs.SEARCHES]) == verbs.SEARCHES
    assert verbs.best_verb([verbs.MATERIAL, verbs.SUMMONS]) == verbs.SUMMONS
    assert verbs.best_verb([None, None]) is None
    assert verbs.best_verb([]) is None
