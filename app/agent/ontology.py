"""四类受控值。只归一已分好类的完整字段值，不从标题或自由文本抽取事实。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, get_args

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.agent import kg, terms
from app.config import AppSettings, settings

KINDS = get_args(kg.VocabularyKind)
SUBTYPES = {
    "style": {None},
    "fabric": {"fiber", "weave", "cloth"},
    "motif": {None},
    "element": {"structure", "decoration", "shape", "technique"},
}
Text = Annotated[str, Field(pattern=r"^\S(.*\S)?$")]


class Concept(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    zh: Text
    en: Text
    subtype: Text | None = None
    aliases: tuple[Text, ...]
    candidates: tuple[Text, ...] = ()
    sources: tuple[Text, ...] = Field(min_length=1)
    term_id: Text | None = None


@dataclass(frozen=True)
class Vocabulary:
    concepts: dict[str, Concept]
    entities: dict[str, kg.Entity]
    sources: dict[str, str]
    edges: tuple[kg.Edge, ...]
    candidates: dict[str, tuple[str, ...]]
    direct: dict[str, str]

    def resolve(self, value: str, kind: kg.VocabularyKind | None = None) -> str | None:
        key = self.direct.get(kg.alias_key(value))
        if kind is not None and key and not key.startswith(f"{kind}:"):
            return None
        return key

    def normalize_fields(self, fields: Mapping[str, object]) -> dict[str, tuple[str, ...]]:
        """保留输入顺序并去重。空集合表示无可确认值，调用方保留原字段和来源。"""
        result = {}
        for kind in KINDS:
            values = fields.get(kind)
            if not isinstance(values, (list, tuple)):
                values = [values]
            keys = (self.resolve(v, kind) for v in values if isinstance(v, str))
            result[kind] = tuple(dict.fromkeys(key for key in keys if key))
        return result

    @property
    def conflicts(self) -> dict[str, tuple[str, ...]]:
        return {name: keys for name, keys in self.candidates.items() if name not in self.direct}


def load_vocabulary(app: AppSettings = settings, *, term_data: terms.TermDictionary | None = None) -> Vocabulary:
    """按 KG-003 建键和校验。新数据有误时拒绝整批加载，避免漏掉歧义项。"""
    root = app.content_dir / "ontology"
    sources = TypeAdapter(dict[Text, Text]).validate_json((root / "sources.json").read_bytes())
    dictionary = {t.key: t for t in (term_data.terms if term_data is not None else terms.load_terms(app))}
    concepts = {}
    entities = {}
    edges = []
    seen = set()
    hints = {}
    reader = TypeAdapter(list[Concept])
    for kind in KINDS:
        path = root / f"{kind}.json"
        try:
            rows = reader.validate_json(path.read_bytes())
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        for row in rows:
            location = f"ontology/{path.name}[id={row.id}]"
            if row.id in seen:
                raise ValueError(f"{location}: 重复 ID")
            seen.add(row.id)
            if row.subtype not in SUBTYPES[kind]:
                raise ValueError(f"{location}: 非法子类 {row.subtype!r}")
            if missing := set(row.sources) - sources.keys():
                raise ValueError(f"{location}: 未知来源 {sorted(missing)}")

            evidence = kg.Evidence("own_content", location)
            entity = kg.Entity(kind, row.id, row.zh, evidence, (row.en, *row.aliases))
            concepts[entity.key] = row
            entities[entity.key] = entity
            for value in row.candidates:
                hints.setdefault(kg.alias_key(value), set()).add(entity.key)

            if row.term_id:
                source = kg.entity_key("term", row.term_id)
                term = dictionary.get(source)
                origin = kg.Evidence("own_content", f"{location}.term_id", term.kb_ref if term else None)
                edges.append(kg.Edge(source, entity.key, "指代设计元素", origin))

    keys = concepts.keys() | dictionary.keys()
    for edge in edges:
        kg.validate_edge(edge, keys)
    candidates = kg.alias_index(entities.values())
    for name, ids in hints.items():
        candidates[name] = tuple(sorted(ids.union(candidates.get(name, ()))))
    # 宽泛译名即使只命中一项也不能转正。严格别名发生碰撞时同样留待消歧。
    direct = {name: ids[0] for name, ids in candidates.items() if len(ids) == 1 and name not in hints}
    return Vocabulary(concepts, entities, sources, tuple(edges), candidates, direct)


if __name__ == "__main__":
    vocab = load_vocabulary()
    print(dict(Counter(key.partition(":")[0] for key in vocab.concepts)))
    print("关联术语", len(vocab.edges))
    print("待消歧", vocab.conflicts)
