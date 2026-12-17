import typeset


def words(text):
    return typeset.parse(text)


def test_punctuation_after_a_closing_tag_stays_glued():
    assert words("on the <b>loc</b>, a") == [[("on", 0)], [("the", 0)], [("loc", 1), (",", 0)], [("a", 0)]]


def test_space_before_a_tag_still_separates_words():
    assert len(words("the <b>location</b>")) == 2


def test_entities_are_unescaped_and_superscripts_flagged():
    assert words("&quot;foam&quot; x<sup>2</sup>") == [[('"foam"', 0)], [("x", 0), ("2", 4)]]


def test_fit_wraps_to_the_slot_count_by_shrinking_when_no_room():
    text = words("This is a fairly long sentence that does not fit one short line of text at full size")
    lines, scale = typeset.fit(text, [300.0], False, 10)
    assert len(lines) == 1 and scale < 1


def test_a_small_overshoot_is_absorbed_by_a_slight_shrink():
    text = words("This is a fairly long sentence that does not fit one short line of text at full size")
    lines, scale = typeset.fit(text, [300.0], False, 10, spill=2)
    assert len(lines) == 1 and 0.9 <= scale < 1


def test_fit_spills_to_extra_lines_instead_of_shrinking_a_lot_when_there_is_room():
    text = words("This sentence is clearly much too long for a single short line, so it has to wrap onto another line below")
    lines, scale = typeset.fit(text, [250.0], False, 10, spill=2)
    assert scale == 1.0 and 1 < len(lines) <= 3


def test_missing_glyphs_fall_back_to_a_symbol_font():
    assert not typeset.font(True, 0).has_glyph(ord("α"))  # PT Serif has no Greek
    runs = typeset.segments("α", True, 0)
    assert runs and runs[0][1] is not typeset.font(True, 0)


def test_with_no_room_below_a_line_shrinks_past_the_usual_minimum_rather_than_overflow():
    text = words("According to the layer of the wall from which they originate and the direction of growth, the following are distinguished:")
    full = typeset.line_width(typeset.layout(text, [1e6], True, 11)[0], True, 11)
    lines, scale = typeset.fit(text, [0.68 * full], True, 11)  # needs about 0.68: below MIN_SCALE
    assert len(lines) == 1 and typeset.MIN_SCALE > scale >= 0.61
