"""KG-006 整图预检。严格读取、保留所有原始关系声明，不依赖在线词典缓存。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, TypeAdapter

from app.agent import kg, ontology, terms
from app.agent.kg_lolibrary import import_lolibrary
from app.agent.kg_store import ProductField, input_digest
from app.config import AppSettings
from app.services.lolibrary_backfill import path_for
from scripts.ingest_kb import split_front_matter

Text = ontology.Text
Labels = Annotated[list[Text], Field(min_length=1)]


class _Term(BaseModel):
    id: Text
    term: Text
    kb_ref: str = Field(pattern=r"^term-[a-z0-9-]+#0$")
    match: Labels
    aliases: list[Text] = []
    related: list[Text] = []
    relations: dict[Text, Text | Labels] = {}


class _Brand(BaseModel):
    id: Text
    name: Text
    region: Text
    aliases: list[Text] = []


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复 JSON 键 {key}")
        result[key] = value
    return result


def _registry(path: Path, key: str, model):
    try:
        doc = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
        rows = doc.get(key) if isinstance(doc, dict) else doc
        entries = TypeAdapter(list[model]).validate_python(rows, strict=True)
        if not entries:
            raise ValueError(f"{key} 为空")
        for name, count in Counter(e.id for e in entries).items():
            if count > 1:
                raise ValueError(f"重复 ID {name}")
        return doc
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def _sources(app: AppSettings, terms_only: bool) -> dict[Path, str]:
    """同一次构建的首尾对照，防止读取期间目录与详情换批。不将原文件时间放入版本号。"""
    root = app.content_dir / "ontology"
    paths = [terms.terms_path(app), root / "sources.json", *(root / f"{k}.json" for k in ontology.KINDS)]
    if not terms_only:
        paths.extend([app.brands_path, app.lolibrary_catalog_path, path_for(app)])
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def _documents(app, dictionary, vocab):
    return read_documents(app, (t.kb_ref for t in dictionary.terms), vocab.sources)[0]


def read_documents(app, refs, sources):
    """返回同一批读取的摘要和正文，避免查询校验后重新开文件。"""
    bodies = {}
    documents = {}
    for ref in dict.fromkeys(refs):
        name = ref.partition("#")[0]
        path = app.kb_dir / f"{name}.md"
        raw = path.read_text(encoding="utf-8")
        meta, body = split_front_matter(raw)
        if meta.get("id") != name or not meta.get("source") or not body or "---" not in raw.splitlines():
            raise ValueError(f"{path}: 术语引用、来源或正文无效")
        bodies[ref] = body
        documents[f"kb/{name}.md"] = hashlib.sha256(raw.encode()).hexdigest()
    for name, source in sources.items():
        if source.startswith(("https://", "http://")):
            continue
        path = (app.content_dir / source).resolve()
        if not path.is_relative_to(app.content_dir.resolve()) or not path.is_file():
            raise ValueError(f"ontology/sources.json[{name}]: 本地来源无效 {source}")
        documents[source] = hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
    return documents, bodies


def _product_report(batch):
    report = batch.report
    for name in ("catalog", "details"):
        data = report[name]
        if not data["unique"] or data["invalid_lines"]:
            raise ValueError(f"{name}.jsonl 为空或存在坏行 {data['invalid_lines']}")
    counts = report["counts"]
    if sum(counts.values()) != report["union"] or not counts["imported"]:
        raise ValueError(f"商品对账异常或导入为空 {counts}")
    if counts["quarantined"] or report["catalog_only"] or report["details_only"]:
        raise ValueError(
            f"商品存在隔离或单侧记录 {counts}，交集 {report['intersection']}，请核对 KG-005 报告"
        )
    if not report["details"]["ok_unique"] or report["warning_counts"].get("invalid_detail_reference"):
        raise ValueError("无有效详情或详情来源不符")
    for field in batch.fields:
        if field.status == "invalid":
            raise ValueError(f"{field.evidence.location}: 商品字段无效")
    return {k: report[k] for k in ("counts", "intersection", "warning_counts", "missing")}


@dataclass(frozen=True)
class Snapshot:
    manifest: dict
    entities: list[kg.Entity]
    edges: list[kg.Edge]
    fields: list[ProductField]


class ProductImportError(ValueError):
    """区分商品对账失败和其他预检错误。"""


@dataclass(frozen=True)
class Inspection:
    snapshot: Snapshot
    vocabulary: ontology.Vocabulary
    products: dict | None
    source_digests: dict[Path, str]


def prepare(app: AppSettings, *, terms_only: bool, scope: str) -> Snapshot:
    return inspect_inputs(app, terms_only=terms_only, scope=scope).snapshot


def inspect_inputs(app: AppSettings, *, terms_only: bool, scope: str) -> Inspection:
    """在同一次预检中保留候选别名、原表重键等诊断，不改变 KG-006 的快照格式。"""
    before = _sources(app, terms_only)
    doc = _registry(terms.terms_path(app), "terms", _Term)
    dictionary = terms.parse_dictionary(doc, "terms/lolita_terms.json", strict=True)
    vocab = ontology.load_vocabulary(app, term_data=dictionary)
    if {n.kind for n in vocab.entities.values()} != set(ontology.KINDS):
        raise ValueError("四类受控词表均须非空")
    documents = _documents(app, dictionary, vocab)
    nodes = [*map(kg.term_entity, dictionary.terms), *vocab.entities.values()]
    edges = [*dictionary.edges, *vocab.edges]
    fields = []
    products = None
    report = None
    if not terms_only:
        _registry(app.brands_path, "brands", _Brand)
        try:
            batch = import_lolibrary(app, vocabulary=vocab)
            products = _product_report(batch)
        except ValueError as exc:
            raise ProductImportError(str(exc)) from exc
        report = batch.report
        nodes.extend(batch.entities)
        edges.extend(batch.edges)
        fields = batch.fields
    if before != _sources(app, terms_only) or documents != _documents(app, dictionary, vocab):
        raise ValueError("预检期间输入发生变化，停止构建")

    keys = {n.key for n in nodes}
    if len(keys) != len(nodes):
        raise ValueError("整图中存在重复实体 ID")
    for edge in edges:
        kg.validate_edge(edge, keys)
    triples = {(e.source, e.label, e.target) for e in edges}
    by_label = Counter(label for _, label, _ in sorted(triples))
    # 清单只包含确定性数据，不保存机器绝对路径、运行耗时和抓取时间。
    manifest = {
        "format": 1,
        "mode": "terms-only" if terms_only else "full",
        "scope": scope,
        "kg_version": kg.SCHEMA_VERSION,
        "digest": input_digest(chain(nodes, edges, fields)),
        "references_digest": hashlib.sha256(json.dumps(documents, sort_keys=True).encode()).hexdigest(),
        "ontology_digest": hashlib.sha256(
            json.dumps(
                [vocab.sources, [c.model_dump() for c in vocab.concepts.values()]],
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest(),
        "entities": len(nodes),
        "entity_types": dict(Counter(n.kind for n in nodes)),
        "edges": len(triples),
        "relations": dict(by_label),
        "evidence": {
            "entities": len(nodes),
            "edges": len(edges),
            "fields": len(fields),
            "total": len(nodes) + len(edges) + len(fields),
        },
        "field_status": dict(Counter(f.status for f in fields)),
        "products": products,
    }
    return Inspection(Snapshot(manifest, nodes, edges, fields), vocab, report, before)
