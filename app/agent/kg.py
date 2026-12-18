"""KG-003 的内存契约与旧数据适配器。见 docs/kg-schema.md。"""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Set
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, get_args

if TYPE_CHECKING:
    from app.agent.dress import Brand
    from app.agent.terms import Term

SCHEMA_VERSION = "1.1"
VocabularyKind = Literal["style", "fabric", "motif", "element"]
EntityKind = Literal["term", "brand", "category", "lolibrary", VocabularyKind]
SourceKind = Literal["own_content", "third_party"]
ReviewStatus = Literal["unreviewed", "approved", "rejected"]


def entity_key(kind: EntityKind, raw_id: str) -> str:
    if (
        kind not in get_args(EntityKind)
        or not isinstance(raw_id, str)
        or not raw_id
        or raw_id != raw_id.strip()
    ):
        raise ValueError(f"非法实体类型或 ID: {kind!r}, {raw_id!r}")
    return f"{kind}:{raw_id}"


@dataclass(frozen=True, slots=True)
class Evidence:
    source_kind: SourceKind
    location: str
    ref: str | None = None
    url: str | None = None
    review: ReviewStatus = "unreviewed"

    def __post_init__(self):
        if not isinstance(self.location, str) or not self.location.strip():
            raise ValueError("缺少原始来源位置")
        if self.source_kind not in get_args(SourceKind) or self.review not in get_args(ReviewStatus):
            raise ValueError(f"{self.location}: 非法来源或审核状态")


@dataclass(frozen=True, slots=True)
class Entity:
    kind: EntityKind
    id: str
    name: str | None
    evidence: Evidence
    aliases: tuple[str, ...] = ()
    region: str | None = None

    def __post_init__(self):
        entity_key(self.kind, self.id)

    @property
    def key(self) -> str:
        return entity_key(self.kind, self.id)


def term_entity(term: Term) -> Entity:
    source = Evidence("own_content", f"terms/lolita_terms.json[id={term.id}]", term.kb_ref or None)
    return Entity("term", term.id, term.term, source, term.match + term.aliases)


def brand_entity(brand: Brand) -> Entity:
    """传入 dress.load_brands(app) 已按范围筛选的品牌。"""
    source = Evidence("own_content", f"brands.json[id={brand.id}]")
    return Entity("brand", brand.id, brand.name, source, brand.aliases, brand.region)


def lolibrary_entity(row: Mapping[str, object], location: str = "catalog.jsonl") -> Entity:
    slug = row.get("slug")
    if not isinstance(slug, str) or not slug or slug != slug.strip():
        raise ValueError(f"{location}: 缺少有效 slug")

    def optional(field: str) -> str | None:
        value = row.get(field)
        return value if isinstance(value, str) and value.strip() else None

    source = Evidence("third_party", f"{location}[slug={slug}]", slug, optional("url"))
    return Entity("lolibrary", slug, optional("title"), source)


def alias_key(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip().casefold()


def alias_index(entities: Iterable[Entity]) -> dict[str, tuple[str, ...]]:
    """保留每组候选，调用方只能对唯一命中直接连边。"""
    groups = defaultdict(set)
    for entity in entities:
        for text in (entity.name, *entity.aliases):
            if text and text.strip():
                groups[alias_key(text)].add(entity.key)
    return {alias: tuple(sorted(keys)) for alias, keys in groups.items()}


@dataclass(frozen=True, slots=True)
class RelationSpec:
    source: EntityKind
    target: EntityKind
    symmetric: bool = False
    inverse: str | None = None

    @property
    def direction(self) -> Literal["symmetric", "inverse", "forward"]:
        if self.symmetric:
            return "symmetric"
        return "inverse" if self.inverse else "forward"


RELATIONS = {
    "对比": RelationSpec("term", "term", symmetric=True),
    "易混淆": RelationSpec("term", "term", symmetric=True),
    "搭配": RelationSpec("term", "term", symmetric=True),
    "相关": RelationSpec("term", "term", symmetric=True),
    "类型": RelationSpec("term", "term", inverse="属于"),
    "属于": RelationSpec("term", "term", inverse="类型"),
    "参见": RelationSpec("term", "term"),
    "指代": RelationSpec("term", "category"),
    "指代设计元素": RelationSpec("term", "element"),
    "记录品牌": RelationSpec("lolibrary", "brand"),
    "记录品类": RelationSpec("lolibrary", "category"),
}


@dataclass(frozen=True, slots=True)
class Edge:
    source: str
    target: str
    label: str
    evidence: Evidence
    legacy_related: bool = False


def validate_edge(edge: Edge, keys: Set[str]) -> None:
    """严格校验一条声明，错误保留输入位置。"""
    location = edge.evidence.location
    spec = RELATIONS.get(edge.label) if isinstance(edge.label, str) else None
    if spec is None:
        raise ValueError(f"{location}: 未知关系 {edge.label!r}")
    for role, key, kind in (("起点", edge.source, spec.source), ("目标", edge.target, spec.target)):
        if not isinstance(key, str) or not key.startswith(f"{kind}:"):
            raise ValueError(f"{location}: {role}类型应为 {kind}，收到 {key!r}")
        if key not in keys:
            raise ValueError(f"{location}: 未知{role} {key!r}")
    if edge.source == edge.target:
        raise ValueError(f"{location}: 不允许自环 {edge.source}")
    if edge.legacy_related and edge.label != "相关":
        raise ValueError(f"{location}: related 只能声明相关")


def traversal_edges(edges: Iterable[Edge], *, all_origins: bool = False) -> Iterator[Edge]:
    """从已校验的声明派生浏览边。反向沿用原证据，优先级按无序节点对判断。"""
    active = [edge for edge in edges if edge.evidence.review != "rejected"]
    explicit = {frozenset((e.source, e.target)) for e in active if not e.legacy_related}
    seen = set()
    for edge in sorted(active, key=lambda e: e.legacy_related):
        if edge.legacy_related and frozenset((edge.source, edge.target)) in explicit:
            continue
        spec = RELATIONS[edge.label]
        reverse = edge.label if spec.symmetric else spec.inverse
        for source, target, label in (
            (edge.source, edge.target, edge.label),
            (edge.target, edge.source, reverse),
        ):
            if label and (all_origins or (source, target, label) not in seen):
                seen.add((source, target, label))
                yield replace(edge, source=source, target=target, label=label)
