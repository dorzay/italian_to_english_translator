from extract import block_html


def span(text, font="Georgia-Bold", flags=16):
    return {"text": text, "font": font, "flags": flags, "size": 10, "origin": (0, 10), "bbox": (0, 0, 10, 10)}


def test_style_change_inside_parentheses_adds_no_space():
    line = {"spans": [span("Ectopia renale ("), span("renal ectopia", "Georgia-BoldItalic", 18), span(") vs Ptosi")]}
    assert block_html({"lines": [line]}) == "<b>Ectopia renale (<i>renal ectopia</i>) vs Ptosi</b>"


def test_adjacent_bold_runs_merge_keeping_source_spacing():
    joined = {"lines": [{"spans": [span("Rene"), span("normale")]}]}
    spaced = {"lines": [{"spans": [span("Rene "), span("normale")]}]}
    assert block_html(joined) == "<b>Renenormale</b>"
    assert block_html(spaced) == "<b>Rene normale</b>"
