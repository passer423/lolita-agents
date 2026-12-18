"""KG-005。只读本地两份 JSONL，按来源 slug 产生 KG-004 的一批输入。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from app.agent import dress, kg, ontology
from app.agent.kg_store import GraphStore, ProductField
from app.config import AppSettings, settings
from app.services.lolibrary_backfill import path_for

CATALOG_FIRST = ("brand", "category", "product_number")
FIELDS = (*CATALOG_FIRST, "release_year", "colors", "original_price", "measurements")
# 只为已确认的分类分配稳定 ID。未知品类仍保留档案原文。
CATEGORIES = {
    "JSK": "jsk",
    "OP": "op",
    "Skirt": "skirt",
    "Hair Accessory": "hair-accessory",
    "Accessory": "accessory",
    "Blouse": "blouse",
    "Bag": "bag",
    "Coat/Jacket": "coat-jacket",
    "Jewelry": "jewelry",
    "Other": "other",
    "Socks/Tights": "socks-tights",
    "Set": "set",
    "Cutsew": "cutsew",
    "Corset/Bustier": "corset-bustier",
    "Shoes": "shoes",
    "Cape": "cape",
    "Bolero": "bolero",
    "Apron": "apron",
    "Cardigan": "cardigan",
    "Petticoat": "petticoat",
    "Umbrella/Parasol": "umbrella-parasol",
    "Pants": "pants",
    "Publication": "publication",
    "Bloomers/Undergarments": "bloomers-undergarments",
    "Vest": "vest",
}


@dataclass
class ProductBatch:
    entities: list[kg.Entity]
    edges: list[kg.Edge]
    fields: list[ProductField]
    report: dict


@dataclass
class _Input:
    rows: dict[str, dict]
    conflicts: set[str]
    stats: dict


def _read(path: Path, *, details: bool = False) -> _Input:
    # 在线读取器会跳过坏行，sidecar 还会按 URL 和 slug 覆盖。对账必须从原行开始。
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    rows = {}
    conflicts = set()
    duplicates = Counter()
    invalid = {}
    ok_rows = 0
    ok_keys = set()
    for number, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            invalid[number] = "invalid_json" if line.strip() else "blank"
            continue
        slug = row.get("slug") if isinstance(row, dict) else None
        if not isinstance(slug, str) or not slug.strip() or slug != slug.strip():
            invalid[number] = "invalid_slug"
            continue
        if details and row.get("ok") is True and not row.get("error"):
            ok_rows += 1
            ok_keys.add(slug)
        if slug in rows:
            duplicates[slug] += 1
            # Python 会把 True 和 1 判等，详情的 ok 必须严格区分。
            if json.dumps(rows[slug], sort_keys=True) != json.dumps(row, sort_keys=True):
                conflicts.add(slug)
        else:
            rows[slug] = row
    stats = {
        "lines": len(lines),
        "unique": len(rows),
        "invalid_lines": invalid,
        "duplicate_rows": dict(duplicates),
    }
    if details:
        stats.update(ok_rows=ok_rows, ok_unique=len(ok_keys))
    return _Input(rows, conflicts, stats)


_PRICE = re.compile(
    r"(?P<prefix>CN¥|¥|\$|JPY|CNY|RMB|USD|EUR|GBP|€|£)?\s*"
    r"(?P<amount>(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)"
    r"\s*(?P<suffix>JPY|CNY|RMB|USD|EUR|GBP)?",
    re.I,
)


def _price(text: str) -> dict | None:
    match = _PRICE.fullmatch(text.replace("￥", "¥"))
    if not match:
        return None
    codes = {"CN¥": "CNY", "RMB": "CNY", "€": "EUR", "£": "GBP"}
    prefix, amount, suffix = (s.upper() if s else "" for s in match.groups())
    prefix, suffix = codes.get(prefix, prefix), codes.get(suffix, suffix)
    if prefix in ("¥", "$"):
        if not suffix or suffix not in (("CNY", "JPY") if prefix == "¥" else ("USD",)):
            return None
    elif (not prefix and not suffix) or (prefix and suffix and prefix != suffix):
        return None
    return {"type": "original", "amount": amount.replace(",", ""), "currency": suffix or prefix}


def _text(value) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _parse(name, raw, vocabulary):
    if name == "release_year":
        year = str(raw).strip()
        return int(year) if re.fullmatch(r"(19|20)[0-9]{2}", year) else None
    if name == "original_price":
        return _price(_text(raw) or "")
    if name == "colors":
        if isinstance(raw, list) and all(_text(color) for color in raw):
            return list(dict.fromkeys(color.strip() for color in raw)) or None
        return None
    if name == "measurements":
        pairs = list(raw.items()) if isinstance(raw, dict) else raw
        if not isinstance(pairs, list) or not pairs:
            return None
        result = []
        for pair in pairs:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not all(map(_text, pair)):
                return None
            # 同名部位可能对应多个尺码，不做 dict 覆盖，也不抽取孤立数字。
            result.append({"label": pair[0].strip(), "value": pair[1].strip()})
        return result
    if name in ontology.KINDS:
        return list(vocabulary.normalize_fields({name: raw})[name]) or None
    if name == "category":
        return (_text(raw) or "").replace("\u200b", "").strip() or None
    return _text(raw)


def _observations(record, catalog, detail, vocabulary):
    """保留两个来源，包括未采用的空值、坏值及冲突。"""
    sources = [("catalog.jsonl", catalog)]
    if detail is not None:
        sources.append(("details.jsonl", detail))
    for name in (*FIELDS, *ontology.KINDS):
        chosen = None
        for filename, row in sources if name in CATALOG_FIRST else reversed(sources):
            if name not in row:
                continue
            raw = row[name]
            value = _parse(name, raw, vocabulary)
            if value is None:
                status = (
                    "empty"
                    if raw in (None, [], {}) or isinstance(raw, str) and not raw.strip()
                    else "invalid"
                )
            elif chosen is None:
                status = "selected"
                chosen = value
            else:
                status = "confirmed" if value == chosen else "conflict"
            evidence = replace(
                record.evidence,
                location=f"{filename}[slug={record.id}].{name}",
                url=_text(row.get("url")) or record.evidence.url,
            )
            yield ProductField(name, raw, value, status, evidence)


def _valid_reference(row):
    if (
        row.get("channel", "lolibrary") != "lolibrary"
        or row.get("source_kind", "third_party") != "third_party"
    ):
        return False
    url = row.get("url")
    return url in (None, "") or url == f"https://lolibrary.org/items/{row['slug']}"


def _join(slug, catalog, details, issues):
    if slug not in catalog.rows:
        return None, "missing_catalog"
    if slug in catalog.conflicts or slug in details.conflicts:
        return None, "duplicate_conflict"
    row = catalog.rows[slug]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", slug) or not _valid_reference(row):
        return None, "invalid_catalog_reference"
    detail = details.rows.get(slug)
    if detail is None:
        issues.append("missing_detail")
    elif detail.get("ok") is not True or detail.get("error"):
        issues.append("failed_detail")
    elif not _valid_reference(detail):
        issues.append("invalid_detail_reference")
    else:
        return detail, None
    return None, None


def _brand_key(fields, aliases):
    candidates = set()
    for field in fields:
        if field.name != "brand" or field.status == "empty":
            continue
        keys = aliases.get(kg.alias_key(field.parsed or ""), ())
        if len(keys) != 1:
            return None, "ambiguous_brand" if keys else "unknown_brand"
        candidates.update(keys)
    if not candidates:
        return None, "missing_brand"
    if len(candidates) > 1:
        return None, "brand_conflict"
    return candidates.pop(), None


def import_lolibrary(app: AppSettings = settings, *, vocabulary: ontology.Vocabulary | None = None) -> ProductBatch:
    """只返回构建材料。输入文件缺失时抛出 OSError，防止误发空批次。"""
    catalog = _read(app.lolibrary_catalog_path)
    details = _read(path_for(app), details=True)
    return _batch(app, catalog, details, vocabulary)


def catalog_only(app: AppSettings) -> ProductBatch:
    """旧部署还没有详情文件时，仅在查询中使用目录字段，不能用于整图发布。"""
    catalog = _read(app.lolibrary_catalog_path)
    return _batch(app, catalog, _Input({}, set(), {}), None)


def _batch(app, catalog, details, vocabulary):
    left, right = catalog.rows.keys(), details.rows.keys()
    report = {
        "scope": app.brand_scope,
        "catalog": catalog.stats,
        "details": details.stats,
        "intersection": len(left & right),
        "union": len(left | right),
        "catalog_only": sorted(left - right),
        "details_only": sorted(right - left),
        "delta_from_624": {
            "catalog": len(left) - 624,
            "details": len(right) - 624,
            "intersection": len(left & right) - 624,
        },
    }
    if vocabulary is None:
        vocabulary = ontology.load_vocabulary(app)
    brands = {b.key: b for b in map(kg.brand_entity, dress.load_brands(app))}
    # 全表只用于区分范围外、未知与歧义。只有当前范围的节点可入图。
    registry = dress.load_brands(app.model_copy(update={"brand_scope": "all"}))
    if not registry:
        raise ValueError("品牌表缺失或为空")
    aliases = kg.alias_index(map(kg.brand_entity, registry))
    batch = ProductBatch([], [], [], report)
    targets = {}
    excluded, quarantined, warnings = {}, {}, {}
    missing = Counter()
    imported = []
    for slug in sorted(left | right):
        issues = []
        detail, reason = _join(slug, catalog, details, issues)
        if reason:
            quarantined[slug] = reason
            continue
        row = catalog.rows[slug]
        record = kg.lolibrary_entity(row)
        if detail is not None and not record.evidence.url and detail.get("url"):
            record = replace(record, evidence=replace(record.evidence, url=detail["url"]))
        fields = list(_observations(record, row, detail, vocabulary))
        brand, reason = _brand_key(fields, aliases)
        if reason:
            quarantined[slug] = reason
            continue
        if brand not in brands:
            excluded[slug] = "out_of_scope"
            continue
        conflicts = {f.name for f in fields if f.status == "conflict"}
        if conflicts & {"category", "release_year"}:
            quarantined[slug] = "category_conflict" if "category" in conflicts else "year_conflict"
            continue
        selected = {f.name: f for f in fields if f.status == "selected"}
        for name in FIELDS:
            if name not in selected:
                missing[name] += 1
                issues.append(f"missing:{name}")
        issues.extend(f"{f.status}:{f.name}" for f in fields if f.status in ("conflict", "invalid"))
        batch.entities.append(record)
        batch.fields.extend(fields)
        targets[brand] = brands[brand]
        batch.edges.append(kg.Edge(record.key, brand, "记录品牌", selected["brand"].evidence))
        if category := selected.get("category"):
            if code := CATEGORIES.get(category.parsed):
                source = kg.Evidence(
                    "own_content", f"app/agent/kg_lolibrary.py:CATEGORIES[{category.parsed}]"
                )
                node = kg.Entity("category", code, category.parsed, source)
                targets[node.key] = node
                batch.edges.append(kg.Edge(record.key, node.key, "记录品类", category.evidence))
            else:
                issues.append("unmapped_category")
        if issues:
            warnings[slug] = issues
        imported.append(slug)
    batch.entities.extend(targets[key] for key in sorted(targets))
    count = len(imported)
    report.update(
        warning_counts=dict(Counter(issue for group in warnings.values() for issue in group)),
        reason_counts=dict(Counter([*excluded.values(), *quarantined.values()])),
        counts={"imported": count, "excluded": len(excluded), "quarantined": len(quarantined)},
        imported=imported,
        excluded=excluded,
        quarantined=quarantined,
        warnings=warnings,
        missing={
            name: {"count": missing[name], "rate": missing[name] / count if count else None}
            for name in FIELDS
        },
    )
    return batch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir)
    parser.add_argument("--write", action="store_true", help="写独立商品图和本地对账报告")
    args = parser.parse_args()
    app = settings.model_copy(update={"data_dir": args.data_dir})
    batch = import_lolibrary(app)
    if args.write:
        store = GraphStore(app.model_copy(update={"data_dir": app.lolibrary_dir}))
        version = hashlib.sha256(json.dumps(asdict(batch), ensure_ascii=False).encode()).hexdigest()
        store.initialize()
        build = store.publish(version, batch.entities, batch.edges, product_fields=batch.fields)
        batch.report["build"] = asdict(build)
        path = store.path.with_name("report.json")
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(batch.report, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        print(path)
    summary = (
        "scope",
        "catalog",
        "details",
        "intersection",
        "union",
        "delta_from_624",
        "counts",
        "reason_counts",
        "warning_counts",
        "missing",
        "build",
    )
    print(json.dumps({k: batch.report[k] for k in summary if k in batch.report}, indent=2))


if __name__ == "__main__":
    main()
