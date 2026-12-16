"""KG-003 兼容样本，只用仓库词表和合成的来源记录。"""

import json

import pytest

from app.agent import dress, kg, knowledge, terms
from app.config import AppSettings, settings


def sample_app(tmp_path, rows, *, wrapped=True):
    app = AppSettings(content_dir=tmp_path)
    path = terms.terms_path(app)
    path.parent.mkdir()
    data = {"version": 2, "terms": rows} if wrapped else rows
    path.write_text(json.dumps(data), encoding="utf-8")
    return app


def entry(key, **fields):
    return {"id": key, "term": key.upper(), "match": [key], "kb_ref": f"term-{key}#0", **fields}


def test_shared_ref_keeps_both_nodes():
    dictionary = terms.load_terms()
    assert len(dictionary) == 38
    graph = knowledge.neighborhood("JSK 和 OP", settings, 0)
    assert [(n["id"], n["ref"]) for n in graph["nodes"]] == [
        ("jsk", "term-jsk-op#0"),
        ("op", "term-jsk-op#0"),
    ]
    assert set(graph["nodes"][0]) == {"id", "name", "ref", "text", "depth"}


@pytest.mark.parametrize("wrapped", [True, False])
def test_old_term_fields_and_graph(tmp_path, wrapped):
    rows = [
        entry("alpha", related=["beta", "gamma"]),
        entry("beta", relations={"alpha": "类型"}),
        entry("gamma"),
    ]
    app = sample_app(tmp_path, rows, wrapped=wrapped)
    alpha, beta, _ = terms.load_terms(app)
    assert alpha.related == ("beta", "gamma")
    assert beta.relations == (("alpha", "类型"),)
    assert knowledge.neighborhood("alpha", app)["edges"] == [
        {"source": "alpha", "target": "beta", "label": "属于"},
        {"source": "alpha", "target": "gamma", "label": "相关"},
    ]
    assert knowledge.neighborhood("gamma", app)["edges"] == [
        {"source": "gamma", "target": "alpha", "label": "相关"}
    ]


def test_real_dictionary_reloads_without_dropping_edges(tmp_path, caplog):
    raw = json.loads(terms.terms_path().read_text(encoding="utf-8"))["terms"]
    original = terms.load_dictionary()
    copy = terms.load_dictionary(sample_app(tmp_path, list(reversed(raw))))
    keys = {row["id"]: "term:" + row["id"] for row in raw}
    assert {t.id: t.key for t in original.terms} == {t.id: t.key for t in copy.terms} == keys
    assert not [record for record in caplog.records if record.name == terms.__name__]
    explicit = sum(
        len(labels) if isinstance(labels, list) else 1
        for row in raw
        for labels in row.get("relations", {}).values()
    )
    assert len(original.edges) == len(copy.edges) == explicit + sum(len(row.get("related", [])) for row in raw)
    entities = {t.id: kg.term_entity(t) for t in original.terms}
    assert entities["jsk"].key == "term:jsk"
    assert entities["op"].key == "term:op"
    assert entities["jsk"].evidence.ref == entities["op"].evidence.ref == "term-jsk-op#0"


def test_source_records_keep_slug_and_scope():
    brands = [kg.brand_entity(b) for b in dress.load_brands(AppSettings(brand_scope="jp"))]
    assert all(b.region == "JP" for b in brands)
    assert kg.alias_index(brands)["ap"] == ("brand:ap",)
    assert any(b.region == "CN" for b in dress.load_brands(AppSettings(brand_scope="all")))
    row = {"slug": "ap-demo-jsk", "url": "https://example.org/demo", "title": "Demo"}
    record = kg.lolibrary_entity(row)
    assert record.key == "lolibrary:ap-demo-jsk"
    assert record.id == record.evidence.ref == row["slug"]
    assert record.evidence.url == row["url"]
    assert record.evidence.source_kind == "third_party"
    assert record.evidence.review == "unreviewed"
    assert kg.lolibrary_entity({**row, "title": "改名"}).key == record.key
    other = kg.lolibrary_entity({"slug": "other"})
    assert other.name is None and other.evidence.url is None
    with pytest.raises(ValueError, match="catalog.jsonl:8.*slug"):
        kg.lolibrary_entity({"title": "Demo"}, "catalog.jsonl:8")


def test_alias_collisions_keep_candidates_and_avoid_arbitrary_match(tmp_path):
    app = sample_app(tmp_path, [entry("alpha", match=["same", "SAME"]), entry("beta", match=["ＳＡＭＥ"])])
    assert kg.alias_index(map(kg.term_entity, terms.load_terms(app)))["same"] == ("term:alpha", "term:beta")
    assert not terms.matched_terms("same", app)
    brands = [{"id": key, "region": "JP", "name": key, "aliases": ["AB"]} for key in ("abc", "xyz")]
    app.brands_path.write_text(json.dumps(brands), encoding="utf-8")
    assert knowledge.filters("AB 2021 JSK", app) is None
    assert knowledge.filters("abc 2021 JSK", app)["brand"] == "abc"


def test_multiple_labels_direction_and_precedence(tmp_path):
    app = sample_app(
        tmp_path,
        [
            entry("alpha", relations={"beta": ["参见", "对比", "易混淆"], "gamma": "参见"}),
            entry("beta", relations={"alpha": "对比"}, related=["alpha"]),
            entry("gamma", related=["alpha"]),
        ],
    )
    graph = knowledge.neighborhood("alpha", app)
    assert [(e["target"], e["label"]) for e in graph["edges"]] == [
        ("beta", "参见"),
        ("beta", "对比"),
        ("beta", "易混淆"),
        ("gamma", "参见"),
    ]
    assert len(graph["nodes"]) == 3
    assert [e["label"] for e in knowledge.neighborhood("beta", app)["edges"]] == ["对比", "易混淆"]
    assert not knowledge.neighborhood("gamma", app)["edges"]


def test_inverses_retain_source_and_rejected_edges_are_excluded():
    assert kg.RELATIONS["参见"].direction == "forward"
    assert kg.RELATIONS["易混淆"].direction == "symmetric"
    assert kg.RELATIONS["类型"].direction == "inverse"
    for label, spec in kg.RELATIONS.items():
        if spec.inverse:
            inverse = kg.RELATIONS[spec.inverse]
            assert not spec.symmetric
            assert (inverse.source, inverse.target, inverse.inverse) == (spec.target, spec.source, label)
    source = kg.Evidence("own_content", "sample[1]", "term-beta#0")
    edge = kg.Edge("term:alpha", "term:beta", "属于", source)
    assert list(kg.traversal_edges([edge])) == [edge, kg.Edge("term:beta", "term:alpha", "类型", source)]
    rejected = kg.Evidence("own_content", "sample[2]", review="rejected")
    assert not list(kg.traversal_edges([kg.Edge("term:alpha", "term:beta", "对比", rejected)]))


def test_evidence_requires_origin_and_known_review_status():
    with pytest.raises(ValueError, match="来源位置"):
        kg.Evidence("own_content", "")
    with pytest.raises(ValueError, match="demo.*审核状态"):
        kg.Evidence("third_party", "demo", review="unknown")


def test_typed_endpoints_and_category():
    source = kg.Evidence("own_content", "demo[4]")
    category = kg.Entity("category", "jsk", "JSK", source)
    keys = {"term:jsk", category.key, "brand:ap", "lolibrary:demo"}
    assert len(keys) == 4
    kg.validate_edge(kg.Edge("term:jsk", category.key, "指代", source), keys)
    kg.validate_edge(kg.Edge("lolibrary:demo", "brand:ap", "记录品牌", source), keys)
    with pytest.raises(ValueError, match=r"demo\[4\].*目标类型应为 category"):
        kg.validate_edge(kg.Edge("lolibrary:demo", "term:jsk", "记录品类", source), keys)
    with pytest.raises(ValueError, match="起点类型应为 lolibrary"):
        kg.validate_edge(kg.Edge("brand:ap", category.key, "记录品类", source), keys)


def test_bad_edges_report_exact_positions_and_keep_valid_siblings(tmp_path, caplog):
    app = sample_app(
        tmp_path,
        [
            entry(
                "alpha",
                relations={"beta": ["对比", "拼错", None], "alpha": "相关", "bad": "参见"},
                related=["missing", 42],
            ),
            entry("beta", relations=[], related={}),
        ],
    )
    loaded = terms.load_dictionary(app)
    assert len(loaded.edges) == 1
    assert loaded.edges[0].evidence.location.endswith("lolita_terms.json.terms[0].relations['beta'][0]")
    for position, reason in [
        ("[0].relations['beta'][1]", "未知关系"),
        ("[0].relations['beta'][2]", "非空字符串"),
        ("[0].relations['alpha']", "自环"),
        ("[0].relations['bad']", "未知目标"),
        ("[0].related[0]", "未知目标"),
        ("[0].related[1]", "目标必须是非空 ID"),
        ("[1].relations", "期望目标 ID"),
        ("[1].related", "期望 ID 列表"),
    ]:
        assert any(f"lolita_terms.json.terms{position}" in msg and reason in msg for msg in caplog.messages)
