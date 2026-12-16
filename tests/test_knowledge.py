import json

from app.agent import channels, knowledge, terms
from app.config import AppSettings, settings


def test_term_edges():
    ids = {t.id for t in terms.load_terms()}
    for t in terms.load_terms():
        assert set(t.related) <= ids
        assert all(key in ids and label for key, label in t.relations)
        assert knowledge.neighborhood(t.term, settings, 0)["nodes"][0]["text"]


def test_expansion():
    graph = knowledge.neighborhood("A字撑", settings, 2)
    assert any(n["id"] == "bloomers" and n["depth"] == 2 for n in graph["nodes"])
    assert len({n["id"] for n in graph["nodes"]}) == len(graph["nodes"])
    assert not knowledge.term_hits("痛包是什么", settings)
    assert not knowledge.term_hits("裙撑怎么洗", settings)
    assert {e["ref"] for e in channels.recall("own", "补货和再贩有什么区别")} == {
        "term-restock#0",
        "term-zaifan#0",
    }
    assert any("易混淆" in e["text"] for e in channels.recall("own", "补货有哪些相关术语"))


def test_filters(tmp_path):
    cfg = AppSettings(data_dir=tmp_path)
    ctx = channels.RecallContext(cfg)
    cfg.lolibrary_dir.mkdir(parents=True, exist_ok=True)
    rows = [{"brand": "Angelic Pretty", "category": "JSK", "slug": x} for x in "abc"]
    cfg.lolibrary_catalog_path.write_text("\n".join(map(json.dumps, rows)))
    path = cfg.lolibrary_dir / "details.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"slug": s, "ok": True, "release_year": y, "colors": [c]})
            for s, y, c in [("c", 2024, "Pink"), ("b", 2021, "Black"), ("a", 2021, "Pink")]
        )
    )
    hits = channels.recall("lolibrary", "AP 在2021年有哪些粉色 JSK？", ctx)
    assert [x["ref"] for x in hits] == ["a"]
    assert not channels.recall("lolibrary", "AP 2022年粉色 JSK", ctx)
    for q in ("AP JSK 多少钱", "AP 草莓粉色 JSK", "AP 黑色和粉色 JSK", "Cape 粉色 JSK"):
        assert knowledge.filters(q, cfg) is None


def test_api(client):
    url = "/api/kb/graph"
    assert "裙撑" in client.get(url).json()["terms"]
    assert client.get(url, params={"q": "裙撑"}).json()["edges"]
    assert client.get(url, params={"depth": 3}).status_code == 422
