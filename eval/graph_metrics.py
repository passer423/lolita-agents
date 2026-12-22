"""KG-010。只对已核验的回放材料计数，按档案键而非字段观察行比较。"""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import get_args

from app.agent import kg, ontology
from app.agent.kg_inputs import Snapshot
from app.agent.kg_lolibrary import FIELDS

ATTRIBUTES = ("title", "url", *FIELDS, *ontology.KINDS)


def ratio(count: int, total: int) -> dict:
    return {"count": count, "total": total, "rate": count / total if total else None}


def input_metrics(vocab: ontology.Vocabulary, report: dict | None) -> dict:
    """KG-006 未持久化的诊断，只能归于本次预检的源文件。"""
    duplicates = {}
    if report:
        for name in ("catalog", "details"):
            extra = report[name]["duplicate_rows"]
            n = sum(extra.get(key, 0) for key in report["imported"])
            duplicates[name] = ratio(n, len(report["imported"]) + n)
    return {
        "unresolved_ontology": ratio(len(vocab.conflicts), len(vocab.candidates)),
        "duplicate_rows": duplicates,
    }


def _traceable(origin: kg.Evidence, *, term=False) -> bool:
    if origin.review == "rejected" or not origin.location.strip():
        return False
    if origin.source_kind == "third_party":
        return bool(origin.ref and origin.url == f"https://lolibrary.org/items/{origin.ref}")
    return not term or bool(origin.ref)


def _records(data: Snapshot) -> dict[str, dict]:
    records = {n.id: {"title": n.name, "url": n.evidence.url} for n in data.entities if n.kind == "lolibrary"}
    for f in data.fields:
        if f.status == "selected":
            records[f.evidence.ref][f.name] = f.parsed
    return records


def _fields(records: dict) -> dict:
    result = {}
    total = len(records)
    for name in ATTRIBUTES:
        covered = sum(row.get(name) is not None for row in records.values())
        result[name] = {"coverage": ratio(covered, total), "missing": ratio(total - covered, total)}
    return result


def metrics(data: Snapshot) -> dict:
    m = data.manifest
    types = {k: m["entity_types"].get(k, 0) for k in get_args(kg.EntityKind)}
    labels = {k: m["relations"].get(k, 0) for k in kg.RELATIONS}
    connected = {key for e in data.edges for key in (e.source, e.target)}
    isolated = Counter(n.kind for n in data.entities if n.key not in connected)
    unresolved = {}
    for kind in ("term", "brand", "category"):
        index = kg.alias_index(n for n in data.entities if n.kind == kind)
        unresolved[kind] = ratio(sum(len(keys) > 1 for keys in index.values()), len(index))

    linked = {
        (e.source, e.label, e.target)
        for e in data.edges
        if _traceable(e.evidence, term=e.source.startswith("term:"))
    }
    selected = [f for f in data.fields if f.status == "selected"]
    traceable = sum(_traceable(n.evidence, term=n.kind == "term") for n in data.entities)
    products = [n for n in data.entities if n.kind == "lolibrary"]
    records = _records(data)
    return {
        "entities": {k: ratio(n, m["entities"]) for k, n in types.items()},
        "edges": {k: ratio(n, m["edges"]) for k, n in labels.items()},
        "isolated": ratio(isolated.total(), m["entities"]),
        "isolated_by_kind": {k: ratio(isolated[k], n) for k, n in types.items()},
        "unresolved_aliases": unresolved,
        "sources": {
            "entities": ratio(traceable, m["entities"]),
            "edges": ratio(len(linked), m["edges"]),
            "selected": ratio(sum(_traceable(f.evidence) for f in selected), len(selected)),
            "products": ratio(sum(_traceable(n.evidence) for n in products), len(products)),
        },
        "duplicate_products": ratio(len(products) - len(records), len(products)),
        "fields": _fields(records),
    }


def _changes(old: dict, new: dict, name: str) -> dict:
    counts = Counter()
    samples = []
    for slug in sorted(old.keys() | new.keys()):
        before = old.get(slug, {}).get(name)
        after = new.get(slug, {}).get(name)
        if slug not in old:
            change = "added" if after is not None else "added_missing"
        elif slug not in new:
            change = "removed" if before is not None else "removed_missing"
        elif before == after:
            continue
        elif before is None:
            change = "gained"
        elif after is None:
            change = "lost"
        else:
            change = "changed"
        counts[change] += 1
        if len(samples) < 3:
            samples.append({"slug_sha256": hashlib.sha256(slug.encode()).hexdigest()[:16], "change": change})
    return {"counts": dict(counts), "samples": samples}


def compare(previous: Snapshot, current: Snapshot) -> dict:
    """两版各自以纳入档案为分母。即使覆盖率不变也保留换值和增删。"""
    old, new = _records(previous), _records(current)
    a, b = _fields(old), _fields(new)
    changes = []
    for name in ATTRIBUTES:
        before, after = a[name]["coverage"], b[name]["coverage"]
        diff = _changes(old, new, name)
        if not diff["counts"] or before["rate"] is None or after["rate"] is None:
            continue
        delta = round(100 * (after["rate"] - before["rate"]), 8)
        changes.append({"name": name, "before": before, "after": after, "delta_pp": delta, **diff})
    changes.sort(key=lambda c: (-abs(c["delta_pp"]), -sum(c["counts"].values()), c["name"]))
    result = {"fields": changes if old and new else None}
    for key in ("entity_types", "relations"):
        left, right = previous.manifest[key], current.manifest[key]
        result[key] = {k: right.get(k, 0) - left.get(k, 0) for k in sorted(left.keys() | right.keys())}
    return result
