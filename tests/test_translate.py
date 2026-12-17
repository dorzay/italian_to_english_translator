import json

import translate_pdf as T


def test_after_a_re_extraction_only_new_blocks_are_sent_and_in_one_batch(tmp_path, monkeypatch):
    calls = []

    def fake_ask(src, *args, **kw):
        calls.append(dict(src))
        return {k: "EN " + v for k, v in src.items()}

    monkeypatch.setattr(T, "ask", fake_ask)
    monkeypatch.setattr(T, "check", lambda src, data: set())
    chunks, out = tmp_path / "chunks", tmp_path / "out"
    chunks.mkdir()
    out.mkdir()
    memo = {"vecchio uno": "old one", "vecchio due": "old two"}  # translated by an earlier run
    for n, blocks in enumerate([{"a": "vecchio uno", "b": "nuovo uno"}, {"c": "nuovo due"}, {"d": "vecchio due", "e": "nuovo tre"}]):
        (chunks / f"{n:03d}.json").write_text(json.dumps(blocks))
    paths = sorted(chunks.glob("*.json"))

    T.translate_new_blocks(paths, out, memo, "sonnet", "medium", "", jobs=1)
    assert calls == [{"b": "nuovo uno", "c": "nuovo due", "e": "nuovo tre"}]

    for p in paths:
        T.translate_chunk(p, out, "sonnet", "medium", "", memo)
    assert len(calls) == 1  # every chunk was filled from memo
    assert json.loads((out / "000.json").read_text()) == {"a": "old one", "b": "EN nuovo uno"}
    assert json.loads((out / "002.json").read_text()) == {"d": "old two", "e": "EN nuovo tre"}
