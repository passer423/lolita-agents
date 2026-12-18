"""KG-007 用冻结的合成输入发布隔离库，不读写本机运行索引。"""

import shutil
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from app.agent import channels, graph, kg, kg_build, kg_query
from app.config import AppSettings
from app.routers import kb
from eval import graph_eval
from eval.graph_cases import FIXTURE, VERSION, load_golden


@pytest.fixture()
def published(workdir):
    app = AppSettings(content_dir=workdir / "content", data_dir=workdir, brand_scope="jp", _env_file=None)
    shutil.copytree(FIXTURE / "content", app.content_dir)
    shutil.copytree(FIXTURE / "lolibrary", app.lolibrary_dir)
    kg_build.run("build", app, version=VERSION)
    return app


def test_same_frozen_cases(published):
    rows = graph_eval.evaluate(load_golden(), published, runner=graph_eval.published)
    assert len(rows) == 50
    assert [r["id"] for r in rows if r["status"] != "ok"] == []


def test_graph_contract_and_auth(client, published, monkeypatch):
    monkeypatch.setattr(kb, "settings", published)
    url = "/api/kb/graph"
    assert "裙撑" in client.get(url).json()["terms"]
    for depth in (0, 1, 2):
        data = client.get(url, params={"q": "OP", "depth": depth}).json()
        assert data["version"] == VERSION
        assert max(n["depth"] for n in data["nodes"]) == depth
        assert set(data["nodes"][0]) == {"id", "ref", "name", "text", "depth"}
        assert bool(data["edges"]) == bool(depth)
    data = client.get(url, params={"q": "AP 2021年粉色 JSK"}).json()
    assert data["filters"] == {"brand": "Angelic Pretty", "year": "2021", "color": "Pink", "category": "JSK"}
    assert [r["slug"] for r in data["items"]] == ["demo-snow"]
    for query in ("AP 2024至2021年 JSK", "AP 粉色蕾丝 JSK", "AP、CN Demo 粉色 JSK", "裙撑三跳"):
        assert client.get(url, params={"q": query}).status_code == 422
    client.cookies.clear()
    assert client.get(url).status_code == 401


def test_full_list_and_stream_match(published):
    q = "AP、IW 2021年到2024年 黑色或粉色 JSK 和 OP"
    result = kg_query.query(q, published)
    slugs = ["demo-dawn", "demo-moon-op", "demo-moon21", "demo-moon24", "demo-night", "demo-snow"]
    assert not result["truncated"] and result["total"] == len(slugs)
    assert [item["slug"] for item in result["items"]] == slugs
    for item in result["items"]:
        for p in item["paths"]:
            assert p["path"][0] == "lolibrary:" + item["slug"]
            assert p["evidence"][0]["ref"] == item["slug"]
            assert p["evidence"][0]["url"] == item["url"]
    ctx = channels.RecallContext(published)
    reply = graph.run(q, ctx=ctx, planner=None)
    final = list(graph.stream(q, ctx=ctx, planner=None))[-1]
    assert final["type"] == "final" and not final["citation_problems"]
    assert final["answer"] == reply["answer"]
    assert "共 6 条档案，展示 3 条" in reply["answer"]
    assert [e["ref"] for e in reply["evidence"]] == slugs[:3]
    assert all(e["source_kind"] == "third_party" and e["truncated"] for e in reply["evidence"])
    assert final["evidence"] == reply["evidence"]


def test_same_release_missing_fields_and_conflicts(published):
    def items(q):
        return kg_query.query(q, published)["items"]

    assert items("AP 2021年粉色 JSK 货号 M-1") == []
    assert items("AP 2024年货号 M-1 原价为 18000 日元 JSK") == []
    assert items("IW 2022年粉色 JSK") == []
    assert items("AP 藏青色 OP")[0]["year"] == ""
    assert items("AP 2025年 OP")[0]["colors"] == []
    assert items("AP 2025年粉色 OP") == []
    assert [i["slug"] for i in items("AP 2021年或2024年货号 M-1 JSK")] == ["demo-moon21", "demo-moon24"]
    # 文件更改不改变已发布的商品字段。
    published.lolibrary_catalog_path.write_text("", encoding="utf8")
    assert items("AP 2021年黑色 JSK")[0]["slug"] == "demo-moon21"


@pytest.mark.parametrize(
    ("question", "status"),
    [
        ("AP 1998年粉色 JSK", "no_result"),
        ("AP 粉色 JSK 价格低于一万", "unsupported"),
        ("AP、未知品牌 2021年 JSK", "unsupported"),
        ("AP 2021年 JSK 不含粉色", "unsupported"),
        ("AP 2021年粉色", "unsupported"),
        ("AP 粉色", "unsupported"),
        ("AP Pink lace JSK", "unsupported"),
        ("AP Moon 系列的款式和发售版本", "unknown"),
    ],
)
def test_constraints_never_fall_through(published, question, status):
    ctx = channels.RecallContext(published)
    assert not channels.recall("lolibrary", question, ctx)
    reply = graph.run(question, ctx=ctx, planner=None)
    assert reply["refused"] and not reply["evidence"] and reply["stopped_reason"] == status


def test_distinct_paths_retain_origins(published):
    question = "OP 的最短两跳终点和路径有哪些？"
    ctx = channels.RecallContext(published)
    reply = graph.run(question, ctx=ctx, planner=None)
    assert "共 3 条最短路径" in reply["answer"]
    assert all(e["source_kind"] == "own_content" and e["channel"] == "own" for e in reply["evidence"])
    paths = [p for e in reply["evidence"] for p in e["paths"]]
    assert len(paths) == 3
    assert sum(p["path"][-1] == "term:blouse" for p in paths) == 2
    assert all(len(p["evidence"]) == 2 and all(p["evidence"]) for p in paths)
    assert not any(e["target"] == "op" for e in kg_query.query("泡泡袖", published)["edges"])
    assert {e["label"] for e in kg_query.query("JSK 的搭配关系", published)["edges"]} == {"搭配"}


def test_cycle_diamond_and_duplicate_sources(monkeypatch):
    edges = [
        kg.Edge(a, b, "参见", kg.Evidence("own_content", f"decl[{i}]"))
        for i, (a, b) in enumerate([("a", "b"), ("a", "b"), ("a", "c"), ("b", "a"), ("b", "d"), ("c", "d")])
    ]
    labels = [{"参见"}] * 2
    dist, _, paths = kg_query._walk(["a"], edges, 2, labels)
    assert dist == {"a": 0, "b": 1, "c": 1, "d": 2}
    assert len(paths["a"]) == 1 and len(paths["d"]) == 2
    assert len(paths["d"][0]["evidence"][0]) == 2
    monkeypatch.setattr(kg_query, "MAX_PATHS", 4)
    with pytest.raises(kg_query.Unsupported):
        kg_query._walk(["a"], edges, 2, labels)


def test_reviewed_series_to_design_to_release():
    # 虚构的品牌档案明确列出系列归属和两次发售批次，链接只作合成占位。
    def source(location):
        return kg.Evidence(
            "third_party", location, url=f"https://example.invalid/{location}", review="approved"
        )

    first = kg.Edge("series:demo-moon", "design:ap-jsk-m1", "系列包含款式", source("lineup/ap/jsk/M-1"))
    a = kg.Edge(first.target, "release:batch-a", "款式发售版本", source("release/M-1/2021-03-14"))
    b = kg.Edge(first.target, "release:batch-b", "款式发售版本", source("release/M-1/2024-10-01"))
    paths = kg_query.series_paths(first.source, [first, a, b])
    assert [p["path"][-1] for p in paths] == [a.target, b.target]
    assert paths[0]["evidence"][1][0]["url"] == a.evidence.url
    for bad in (
        replace(a, evidence=replace(a.evidence, review="unreviewed")),
        replace(a, evidence=replace(a.evidence, url=None)),
        replace(a, source=a.target),
    ):
        assert not kg_query.series_paths(first.source, [first, bad])


def test_failed_snapshot_is_terminal(client, monkeypatch, published):
    monkeypatch.setattr(kb, "settings", published)
    q = "AP 2021年粉色 JSK"
    with closing(sqlite3.connect(published.graph_db_path)) as db, db:
        db.execute("UPDATE product_fields SET parsed='2020' WHERE name='release_year'")
    response = client.get("/api/kb/graph", params={"q": q})
    assert response.status_code == 503
    assert str(published.data_dir) not in response.text
    reply = graph.run(q, ctx=channels.RecallContext(published), planner=None)
    assert reply["stopped_reason"] == "unavailable" and not reply["evidence"]


def test_scope_and_reference_drift(published):
    with pytest.raises(kg_query.Unavailable):
        kg_query.query("AP 2021年粉色 JSK", published.model_copy(update={"brand_scope": "all"}))
    doc = published.kb_dir / "term-demo-support.md"
    doc.write_text(doc.read_text(encoding="utf8") + "新版", encoding="utf8")
    with pytest.raises(kg_query.Unavailable):
        kg_query.query("裙撑", published)
