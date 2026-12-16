"""术语词典：匹配、规范改写与定义题门禁。

这些用例只用仓库里的 ``content/terms/lolita_terms.json``，不联网、不读索引，
确保「词典写错了/和 KB 脱节了」能在单元测试层面直接暴露。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.agent import channels, graph, kg, knowledge, terms
from app.config import settings
from scripts.ingest_kb import split_front_matter

ROOT = Path(__file__).resolve().parents[1]


def hit(ref: str, text: str = "内容") -> dict:
    return {"chunk_id": ref, "author": "知识库", "text": text}


def test_dictionary_entries_point_to_existing_kb_entries():
    path = ROOT / "content" / "terms" / "lolita_terms.json"
    declared = json.loads(path.read_text(encoding="utf-8"))["terms"]
    dictionary = terms.load_dictionary()
    ids = {entry["id"] for entry in declared}
    assert 100 <= len(declared) == len(ids) == len(dictionary.terms)
    loaded_edges = {(edge.source, edge.target, edge.label) for edge in dictionary.edges}
    for entry, term in zip(declared, dictionary.terms, strict=True):
        assert term.id == entry["id"]
        assert term.term and term.match
        assert re.fullmatch(r"term-[a-z0-9-]+#0", term.kb_ref), term.kb_ref
        doc_id = term.kb_ref.partition("#")[0]
        document = ROOT / "content" / "kb" / f"{doc_id}.md"
        meta, body = split_front_matter(document.read_text(encoding="utf-8"))
        assert meta["id"] == doc_id and meta["source"] and body, term.id
        for target, labels in entry.get("relations", {}).items():
            assert target in ids
            for label in [labels] if isinstance(labels, str) else labels:
                assert (term.key, kg.entity_key("term", target), label) in loaded_edges
        for target in entry.get("related", []):
            assert target in ids
            assert (term.key, kg.entity_key("term", target), "相关") in loaded_edges


def test_removed_terms_are_not_in_dictionary():
    """黑lo/白lo 已确认不作为 lolita 术语收录，防止以后又被加回来。"""
    names = {term.term for term in terms.load_terms()}
    assert "黑lo" not in names
    assert "白lo" not in names


@pytest.mark.parametrize("text, expected", [
    ("痛lo是什么意思", "痛lo"),
    ("痛 lo 是什么意思", "痛lo"),
    ("痛LO是什么意思", "痛lo"),
    ("痛 包 是什么", "痛包"),
    ("JSK 和 OP 有什么区别", "JSK"),
    ("jumper skirt 是什么", "JSK"),
    ("尾款什么时候补", "定金和尾款"),
])
def test_matches_variants(text, expected):
    assert expected in [term.term for term in terms.matched_terms(text)]


@pytest.mark.parametrize("text", ["open 是什么", "sky 是什么", "shopping 是什么"])
def test_latin_terms_require_word_boundary(text):
    """两三个字母的缩写不能当子串匹配，否则 "op" 会命中 "open"。"""
    assert terms.matched_terms(text) == []


@pytest.mark.parametrize(("question", "term_id"), [
    ("Cutsew是什么", "cutsew"),
    ("カットソー是什么", "cutsew"),
    ("Overskirt是什么", "overskirt"),
    ("胸下腰线是什么", "empire-waist"),
    ("Waist Ties是什么", "waistties"),
    ("受注生産是什么", "made-to-order"),
])
def test_new_surfaces_resolve_to_one_definition(question, term_id):
    assert [term.id for term in terms.matched_terms(question)] == [term_id]


def test_new_definitions_distinguish_layering_terms():
    inner = hit("term-underskirt#0")
    outer = hit("term-overskirt#0")
    support = hit("term-petticoat#0")
    assert terms.filter_own_hits("Underskirt是什么", [outer, support, inner]) == [inner]
    assert terms.filter_own_hits("Overskirt是什么", [support, inner, outer]) == [outer]
    comparison = knowledge.term_hits("内搭衬裙和裙撑有什么区别", settings)
    assert [item["chunk_id"] for item in comparison] == ["term-underskirt#0", "term-petticoat#0"]


def test_new_aliases_keep_latin_word_boundaries():
    assert terms.matched_terms("waistcoat 和 vested 是什么") == []


@pytest.mark.parametrize(("question", "intent", "first"), [
    ("二手品相是什么", channels.INTENT_DEFINITION, "own"),
    ("请问，「二手品相」的定义是什么？", channels.INTENT_DEFINITION, "own"),
    ("什么是二手品相？", channels.INTENT_DEFINITION, "own"),
    ("什么是Ｃｕｔｓｅｗ？", channels.INTENT_DEFINITION, "own"),
    ("补货和再贩有什么区别", channels.INTENT_DEFINITION, "own"),
    ("闲鱼上这条二手裙要不要收？", channels.INTENT_OPERATIONAL, "real"),
    ("二手品相是什么意思？这条二手裙该不该买？", channels.INTENT_OPERATIONAL, "real"),
    ("卖家说的二手品相是什么，没细节图", channels.INTENT_OPERATIONAL, "real"),
    ("二手评价是什么", channels.INTENT_OPERATIONAL, "real"),
])
def test_term_definition_intent_controls_merge_order(monkeypatch, question, intent, first):
    def handler(channel):
        def recall(*args, **kwargs):
            return [{"channel": channel, "source_kind": channels.CHANNEL_SOURCE_KIND[channel]}]
        return recall

    for channel in ("own", "real"):
        monkeypatch.setitem(channels._HANDLERS, channel, handler(channel))
    evidence = channels.recall("own", question) + channels.recall("real", question)
    assert [item["intent"] for item in evidence] == [intent, intent]
    assert graph._normalize(evidence)[0]["channel"] == first


def test_canonical_query_unifies_spacing_and_case():
    assert terms.canonical_query("痛 lo 是什么") == "痛lo 是什么"
    assert terms.canonical_query("痛LO是什么") == "痛lo是什么"
    assert terms.canonical_query("jumper skirt 是什么") == "JSK 是什么"
    assert terms.canonical_query("痛lo是什么") == ""


def test_alias_queries_do_not_rewrite_the_same_span_twice():
    aliases = terms.alias_queries("痛 lo 是什么")
    assert aliases
    assert all(alias.count("日常") <= 1 for alias in aliases)
    assert all(alias.count("轻装") <= 1 for alias in aliases)


def test_gate_drops_other_term_entries():
    """问痛包时，不能拿痛 lo 的词条当答案。"""
    result = terms.filter_own_hits("痛包是什么", [hit("term-tonglo#0")])
    assert result == []


def test_gate_keeps_the_asked_term_entry():
    kept = hit("term-tongbao#0")
    assert terms.filter_own_hits("痛包是什么", [kept]) == [kept]


def test_gate_keeps_non_term_content():
    """术语门禁只挡其它术语词条，不挡洗护/指南这类普通内容。"""
    kept = hit("care-lace#0")
    assert terms.filter_own_hits("痛lo是什么意思", [kept]) == [kept]


def test_gate_keeps_both_entries_in_comparison_question():
    """JSK 和 OP 共用一个对比词条，不能把其中任何一个当成「别的术语」。"""
    kept = [hit("term-jsk-op#0"), hit("term-tonglo#0")]
    result = terms.filter_own_hits("JSK 和 OP 有什么区别", kept)
    assert [item["chunk_id"] for item in result] == ["term-jsk-op#0"]


def test_gate_without_known_term_is_transparent():
    hits = [hit("care-lace#0"), hit("guide-newbie#0")]
    assert terms.filter_own_hits("蕾丝怎么洗", hits) == hits
