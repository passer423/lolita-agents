"""KG-002 的已入库内容、拒收条件与商品字段边界。"""

import json
from collections import Counter
from shutil import copytree

import pytest

from app.agent import dress, kg, terms
from app.agent.ontology import load_vocabulary
from app.config import AppSettings, settings


@pytest.fixture(scope="module")
def vocab():
    return load_vocabulary()


def test_inventory_and_strict_aliases(vocab):
    assert Counter(e.kind for e in vocab.entities.values()) == {
        "style": 8,
        "fabric": 9,
        "motif": 8,
        "element": 9,
    }
    assert len({row.id for row in vocab.concepts.values()}) == len(vocab.concepts)
    for key, row in vocab.concepts.items():
        assert vocab.entities[key].key == key
        for value in (row.zh, row.en, *row.aliases):
            assert vocab.resolve(value) == key
        assert row.sources and all(source in vocab.sources for source in row.sources)
    for location in vocab.sources.values():
        if not location.startswith("https://"):
            assert (settings.content_dir / location).is_file()


def test_motifs_use_glossary_translations(vocab):
    pairs = {(item["cn"], en) for item in dress.load_glossary() for en in item["en"]}
    for key, row in vocab.concepts.items():
        if key.startswith("motif:"):
            for name in (row.zh, *row.aliases):
                assert (name, row.en.lower()) in pairs


def test_term_links_keep_original_references_and_entity_kinds(vocab):
    dictionary = {term.key: term for term in terms.load_terms()}
    assert dictionary.keys().isdisjoint(vocab.entities)
    assert dictionary and all(key.startswith("term:") for key in dictionary)
    linked = {
        (kg.entity_key("term", row.term_id), key)
        for key, row in vocab.concepts.items()
        if row.term_id
    }
    assert len(vocab.edges) == len(linked)
    assert {(edge.source, edge.target) for edge in vocab.edges} == linked
    for edge in vocab.edges:
        kg.validate_edge(edge, dictionary.keys() | vocab.entities.keys())
        term = dictionary[edge.source]
        row = vocab.concepts[edge.target]
        assert edge.label == "指代设计元素"
        assert term.term == row.zh and row.en in term.match
        assert edge.evidence.ref == term.kb_ref
        assert vocab.sources[row.id] == f"kb/{term.kb_ref.partition('#')[0]}.md"
    assert vocab.resolve("フリル") == "element:ruffle"
    assert vocab.resolve("柄图") is None


def test_only_explicit_values_preserve_order_and_multiple_labels(vocab):
    fields = {
        "style": ["甜系", "Sailor Lolita", "Sweet Lolita"],
        "fabric": ["棉", "Polyester", "斜纹", "刺绣"],
        "motif": [" ＳＴＲＡＷＢＥＲＲＹ ", "草莓", "兔", "蝴蝶结"],
        "element": ["Bow", "草莓", "Embroidery", "印花"],
    }
    assert vocab.normalize_fields(fields) == {
        "style": ("style:sweet", "style:sailor"),
        "fabric": ("fabric:cotton", "fabric:polyester", "fabric:twill"),
        "motif": ("motif:strawberry", "motif:rabbit"),
        "element": ("element:bow", "element:embroidery", "element:printing"),
    }
    assert vocab.concepts["fabric:cotton"].subtype == "fiber"
    assert vocab.concepts["fabric:twill"].subtype == "weave"
    assert vocab.concepts["element:embroidery"].subtype == "technique"


def test_no_facts_from_title_or_unclassified_text(vocab):
    record = {
        "slug": "demo",
        "title": "Strawberry Sweet Lolita Cotton Bow JSK",
        "tags": [],
        "features": [],
        "style": "",
        "motif": [],
        "fabric": None,
    }
    assert kg.lolibrary_entity(record).name == record["title"]
    assert vocab.normalize_fields(record) == {"style": (), "fabric": (), "motif": (), "element": ()}
    assert record["fabric"] is None and record["motif"] == []
    assert vocab.normalize_fields({"fabric": "未知材质", "motif": "Strawberry JSK"})["fabric"] == ()
    assert vocab.resolve("Strawberry JSK") is None
    assert vocab.normalize_fields({"motif": "Strawberry"})["motif"] == ("motif:strawberry",)


def test_unresolved_names_never_become_strict(vocab):
    lace = ("element:lace-trim", "fabric:lace-fabric")
    assert vocab.conflicts == {"lace": lace, "蕾丝": lace, "ribbon": ("element:bow",)}
    for value in ("蕾丝", "LACE", "Ribbon"):
        assert vocab.resolve(value) is None
        assert vocab.resolve(value, "element") is None
    assert vocab.resolve("Lace Fabric") == "fabric:lace-fabric"
    assert vocab.resolve("Lace Trim") == "element:lace-trim"


@pytest.fixture
def sample(tmp_path):
    for name in ("ontology", "terms"):
        copytree(settings.content_dir / name, tmp_path / name)
    return AppSettings(content_dir=tmp_path)


def edit_element(app, row_id, **changes):
    path = app.content_dir / "ontology" / "element.json"
    rows = json.loads(path.read_text(encoding="utf8"))
    next(row for row in rows if row["id"] == row_id).update(changes)
    path.write_text(json.dumps(rows), encoding="utf8")


def test_colliding_strict_aliases_go_to_candidates(sample):
    edit_element(sample, "bow", aliases=["Ｒｕｆｆｌｅ"])
    loaded = load_vocabulary(sample)
    assert loaded.conflicts["ruffle"] == ("element:bow", "element:ruffle")
    assert loaded.resolve("ruffle", "element") is None


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"id": "cotton"}, "重复 ID"),
        ({"id": " bow"}, "element.json"),
        ({"sources": []}, "element.json"),
        ({"sources": ["missing"]}, "未知来源"),
        ({"subtype": "fiber"}, "非法子类"),
        ({"term_id": "missing"}, "term_id.*未知起点"),
        ({"aliases": [" "]}, "element.json"),
    ],
)
def test_invalid_rows_are_rejected(sample, changes, reason):
    edit_element(sample, "bow", **changes)
    with pytest.raises(ValueError, match=reason):
        load_vocabulary(sample)
