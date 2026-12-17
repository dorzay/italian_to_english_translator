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


def chars(text, word_gap=6.5):
    """Character boxes of letter-spaced text: a space before a new word leaves a gap, letter spacing does not."""
    out, x = [], 0.0
    for i, c in enumerate(text):
        out.append({"c": c, "bbox": (x, 0, x + 5, 10)})
        x += 5 + (word_gap if c == " " and i + 1 < len(text) and text[i - 1] == " " else 0)
    return out


def test_letter_spaced_heading_is_closed_up_into_words():
    from extract import unspace
    assert unspace(chars("C A P I T O L O  1 :  G L O M E R U L I"), 11) == "CAPITOLO 1: GLOMERULI"


def test_ordinary_text_with_short_words_is_left_alone():
    from extract import unspace
    assert unspace(chars(") / Stadio A ("), 11) == ") / Stadio A ("
    assert unspace(chars("a e i o u sono vocali"), 11) == "a e i o u sono vocali"


def test_table_text_comes_one_block_per_cell():
    import pymupdf
    from extract import table_cells, text_dict, in_areas
    doc = pymupdf.open()
    page = doc.new_page()
    xs, ys = (50, 200, 350, 500), (100, 130, 160)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]))
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y))
    for r, row in enumerate([("Parametro", "Rene normale", "Rene atrofico"), ("Peso", "150 grammi", "ridotto")]):
        for c, word in enumerate(row):
            page.insert_text((xs[c] + 4, ys[r] + 20), word, fontsize=10)
    areas, cells = table_cells(page)
    texts = ["".join(s["text"] for l in cell["lines"] for s in l["spans"]).strip() for cell in cells]
    assert texts == ["Parametro", "Rene normale", "Rene atrofico", "Peso", "150 grammi", "ridotto"]
    assert all(cell["box"] for cell in cells)
    outside = [l for b in text_dict(page)["blocks"] if b["type"] == 0 for l in b["lines"] if not in_areas(l["bbox"], areas)]
    assert outside == []  # the page's own lines inside the table are dropped, so nothing is translated twice
