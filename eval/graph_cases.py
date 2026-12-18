"""KG-009 冻结题集。校验只读样本源文件，不调用被测查询。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent
GOLDEN = ROOT / "graph_golden.jsonl"
FIXTURE = ROOT / "fixtures" / "kg009"
GOLDEN_SHA = "6a1071f2642fa4f3d77ce0a3f8274fb6fbaa5881ff666981c170cb7e9c7cc560"
VERSION = "kg6-0728344053cecaf22159ccb3f2d58156e979e9432cf7e510fa569632fec6c908"
COUNTS = {"别名消歧": 8, "关系方向": 8, "多跳路径": 10, "条件筛选": 10, "发售版本": 8, "缺失与冲突": 6}
DEPTH = {"别名消歧": 0, "关系方向": 1, "多跳路径": 2}
Text = Annotated[str, Field(pattern=r"^\S(.*\S)?$")]


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Text
    category: Text
    query: Text
    snapshot: Literal["kg009-v1"]
    expected: list[Text] = Field(min_length=1)
    paths: list[list[Text]] = Field(min_length=1)
    evidence: dict[Text, Text] = Field(min_length=1)
    reason: Text


def _product_facts(content, refs):
    """只核对合成两表中金标引用的事实。独立于 KG-005 与线上商品读取器。"""
    brands = json.loads((content / "brands.json").read_text(encoding="utf8"))["brands"]
    names = {n: b["name"] for b in brands if b["region"] == "JP" for n in [b["name"], *b["aliases"]]}

    def records(name):
        lines = (FIXTURE / f"lolibrary/{name}.jsonl").read_text(encoding="utf8").splitlines()
        return {row["slug"]: row for row in map(json.loads, lines)}

    facts = set()
    details = records("details")
    for slug, row in records("catalog").items():
        if row["brand"] not in names:
            continue
        key = "lolibrary:" + slug
        refs[key] = row["url"]
        detail = details[slug] if details[slug]["ok"] else {}
        facts.add((key, "记录品牌", names[row["brand"]]))
        facts.add((key, "记录品类", row["category"]))
        facts.add((key, "发售年份", str(detail.get("release_year") or row.get("release_year") or "未知")))
        for color in detail.get("colors") or row.get("colors") or ["未知"]:
            facts.add((key, "配色", color))
        facts.add((key, "货号", row["product_number"]))
        if detail.get("product_number") and detail["product_number"] != row["product_number"]:
            facts.add((key, "冲突货号", detail["product_number"]))
        if detail.get("original_price"):
            facts.add((key, "原价", detail["original_price"]))
        if "Star" in detail.get("motif", []):
            facts.add((key, "主题", "motif:star"))
    return facts


def _sources():
    content = FIXTURE / "content"
    terms = json.loads((content / "terms/lolita_terms.json").read_text(encoding="utf8"))["terms"]
    refs = {"term:" + t["id"]: t["kb_ref"] for t in terms}
    edges = _product_facts(content, refs)
    # 本样本的声明按 KG-003 手工列出可逆规则，不复用 traversal_edges。
    inverse = {"类型": "属于", "属于": "类型", **{k: k for k in ("对比", "易混淆", "搭配", "相关")}}
    for t in terms:
        start = "term:" + t["id"]
        links = dict.fromkeys(t.get("related", []), "相关")
        links.update(t["relations"])
        for target, labels in links.items():
            end = "term:" + target
            for label in labels if isinstance(labels, list) else [labels]:
                edges.add((start, label, end))
                if label in inverse:
                    edges.add((end, inverse[label], start))
    for e in json.loads((content / "ontology/element.json").read_text(encoding="utf8")):
        edges.add(("term:" + e["term_id"], "指代设计元素", "element:" + e["id"]))
    return refs, edges


def _validate(case, refs, edges):
    if case.category not in COUNTS:
        raise ValueError("未知类别")
    expected = set(case.expected)
    paths = {tuple(p) for p in case.paths}
    if len(expected) != len(case.expected) or len(paths) != len(case.paths):
        raise ValueError("预期或路径重复")
    depth = DEPTH.get(case.category)
    if depth is None:
        required = {"记录品牌", "记录品类", "发售年份", "配色"}
        if not paths <= edges or any(not p[0].startswith("lolibrary:") for p in paths):
            raise ValueError("商品路径无效")
        mandatory = {p for p in edges if p[0] in expected and p[1] in required}
        if {p[0] for p in paths} != expected or not mandatory <= paths:
            raise ValueError("商品预期与路径不符")
        keys = expected
    else:
        if any(len(p) != 2 * depth + 1 or not p[0].startswith("term:") for p in paths):
            raise ValueError("术语路径长度或起点无效")
        if {p[-1] for p in paths} != expected:
            raise ValueError("术语预期与路径不符")
        if any(p[i : i + 3] not in edges for p in paths for i in range(0, 2 * depth, 2)):
            raise ValueError("来源不支持此方向或关系")
        keys = {key for p in paths for key in p[::2] if key.startswith("term:")}
    if case.evidence != {key: refs.get(key) for key in keys}:
        raise ValueError("预期实体或来源证据无效")


def load_golden(path: Path = GOLDEN) -> list[Case]:
    refs, edges = _sources()
    raw = path.read_text(encoding="utf8")
    items = {}
    queries = set()
    for number, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        case = None
        try:
            case = Case.model_validate_json(line)
            if case.id in items:
                raise ValueError("重复题号")
            if case.query in queries:
                raise ValueError("重复问题")
            _validate(case, refs, edges)
        except ValueError as exc:
            raise ValueError(f"{path}:{number} {case.id if case else ''} {exc}") from exc
        items[case.id] = case
        queries.add(case.query)
    counts = Counter(c.category for c in items.values())
    if counts != COUNTS:
        raise ValueError(f"{path} 类别计数错误：{dict(counts)}，要求 {COUNTS}")
    if hashlib.sha256(raw.encode()).hexdigest() != GOLDEN_SHA:
        raise ValueError(f"{path} 与冻结题集不符，调试样例须另存")
    return list(items.values())
