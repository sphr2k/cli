import sphr2k_cli.fzf as fzf


def test_select_multi_maps_back(monkeypatch):
    items = [{"name": "a"}, {"name": "b"}]
    monkeypatch.setattr(fzf, "iterfzf", lambda labels, **kw: [labels[1]])
    out = fzf.select_multi(items, fmt=lambda i: i["name"])
    assert out == [{"name": "b"}]


def test_select_one_none(monkeypatch):
    monkeypatch.setattr(fzf, "iterfzf", lambda labels, **kw: None)
    assert fzf.select_one([{"name": "a"}]) is None


def test_select_multi_empty():
    assert fzf.select_multi([]) == []
