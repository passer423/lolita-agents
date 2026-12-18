"""KG-007 只读查询。一次请求只使用一个已核对的 KG-006 发布版本。"""

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import asdict

from app.agent import kg, kg_build, kg_filters, kg_inputs, kg_lolibrary, terms
from app.agent.kg_filters import Unsupported
from app.agent.kg_store import GraphStore
from app.services.lolibrary_backfill import path_for

MAX_ROOTS = 8
MAX_NODES = 128
MAX_PATHS = 512
TERM_LABELS = {label for label, spec in kg.RELATIONS.items() if spec.source == "term"}
SERIES = ("系列包含款式", "款式发售版本")


class Unavailable(RuntimeError):
    pass


def _walk(roots, edges, depth, allowed):
    """分层扩展。节点只入队一次，同层父路径全部保留，重复声明合并到对应跳。"""
    if len(roots) > MAX_ROOTS or depth not in (0, 1, 2):
        raise Unsupported("起点过多或超出两跳，请缩小查询范围。")
    adj = defaultdict(dict)
    for e in edges:
        if e.evidence.review != "rejected":
            adj[e.source].setdefault((e.label, e.target), []).append(asdict(e.evidence))
    distance = dict.fromkeys(roots, 0)
    paths = {key: [{"path": [key], "evidence": []}] for key in roots}
    links = []
    layer = roots
    count = len(layer)
    for step in range(depth):
        next_layer = []
        for source in layer:
            for (label, target), origins in adj[source].items():
                if label not in allowed[step]:
                    continue
                if target not in distance:
                    next_layer.append(target)
                    distance[target] = step + 1
                    paths[target] = []
                links.append((source, label, target))
                if distance[target] != step + 1:
                    continue
                count += len(paths[source])
                if len(distance) > MAX_NODES or count > MAX_PATHS:
                    raise Unsupported("路径过多，请减少起点或查询深度。")
                paths[target].extend(
                    {"path": [*p["path"], label, target], "evidence": [*p["evidence"], origins]}
                    for p in paths[source]
                )
        layer = next_layer
    return distance, links, paths


def series_paths(root, declarations):
    """仅接收已审核的逐跳声明。KG-006 没有此类边，禁止按名称、同号或年份派生。"""
    valid = []
    for e in declarations:
        if e.label not in SERIES or e.evidence.review != "approved" or not e.evidence.url:
            continue
        start, end = ("series:", "design:") if e.label == SERIES[0] else ("design:", "release:")
        if e.source.startswith(start) and e.target.startswith(end):
            valid.append(e)
    dist, _, paths = _walk([root], valid, 2, [{label} for label in SERIES])
    return [p for key, level in dist.items() if level == 2 for p in paths[key]]


def _roots(text, nodes):
    # 复用词典边界规则。这里允许展示歧义候选，不把候选送给单词定义检索。
    spans = defaultdict(list)
    for alias, keys in kg.alias_index(n for n in nodes.values() if n.kind == "term").items():
        for m in re.finditer(terms._surface_pattern(alias), kg.alias_key(text)):
            spans[m.span()].extend(keys)
    chosen = []
    for a, b in sorted(spans, key=lambda pair: (pair[0] - pair[1], pair[0])):
        if all(b <= x or y <= a for x, y in chosen):
            chosen.append((a, b))
    return list(dict.fromkeys(key for span in sorted(chosen) for key in spans[span]))


def _terms(text, data, bodies, depth):
    nodes = {
        n.key: n
        for n in data.entities
        if n.kind in {"term", "element", "category"} and n.evidence.review != "rejected"
    }
    roots = _roots(text, nodes)
    labels = TERM_LABELS
    requested = {label for label in TERM_LABELS - {"相关"} if label in text}
    if "容易混淆" in text:
        requested.add("易混淆")
    if requested and re.search(r"跳|步|层|关系|邻居|易混淆|容易混淆|出边", text):
        labels = requested
    if re.search(r"(?:[三四五六七八九十3-9]|[0-9]{2,})(?:跳|步|层)|反向|入边", kg.alias_key(text)):
        raise Unsupported("只支持沿已声明的浏览方向查询零至两跳。")
    edges = kg.traversal_edges(
        (e for e in data.edges if e.source in nodes and e.target in nodes), all_origins=True
    )
    dist, links, paths = _walk(roots, edges, depth, [labels] * depth)

    def public_id(key):
        return key.removeprefix("term:")

    return {
        "nodes": [
            {
                "id": public_id(k),
                "name": nodes[k].name,
                "depth": level,
                "ref": nodes[k].evidence.ref or nodes[k].evidence.location,
                "text": bodies.get(nodes[k].evidence.ref, ""),
            }
            for k, level in dist.items()
        ],
        "edges": [{"source": public_id(a), "label": label, "target": public_id(b)} for a, label, b in links],
        "paths": [p for group in paths.values() for p in group],
        "origins": {k: asdict(nodes[k].evidence) for k in dist},
        "depth": depth,
    }


def _load(app, product):
    store = GraphStore(app)
    if store.path.exists():
        with store.read() as view:
            data = kg_build.active_snapshot(view, "full")
            version = view.build.version
    elif product:
        # 旧部署没有整图库，仍按 KG-005 字段规则查询。损坏的库不会进入此分支。
        batch = (
            kg_lolibrary.import_lolibrary(app) if path_for(app).is_file() else kg_lolibrary.catalog_only(app)
        )
        return batch, None, {}
    else:
        data = kg_inputs.prepare(app, scope=store.scope, terms_only=True)
        version = None

    if product:
        return data, version, {}
    refs = [n.evidence.ref for n in data.entities if n.kind == "term"]
    sources = json.loads((app.content_dir / "ontology/sources.json").read_text(encoding="utf8"))
    documents, bodies = kg_inputs.read_documents(app, refs, sources)
    digest = hashlib.sha256(json.dumps(documents, sort_keys=True).encode()).hexdigest()
    if digest != data.manifest["references_digest"]:
        raise ValueError("释义文件与发布版本不符")
    return data, version, bodies


def query(text, app, depth=1, *, product=None):
    if len(text) > 120 or depth not in (0, 1, 2):
        raise Unsupported("查询限 120 字，深度为 0、1 或 2。")
    series = bool(re.search("系列.*(?:版本|款式|再贩)", text))
    if product is None:
        product = series or kg_filters.is_list(text, app)
    try:
        data, version, bodies = _load(app, product)
        if series:
            # 当前 KG-006 契约没有经审核的系列关系，不能将同号记录当作版本。
            result = {
                "nodes": [],
                "edges": [],
                "paths": [],
                "status": "unknown",
                "message": "系列、款式与发售版本的关联未知，缺少已审核的逐跳证据。",
            }
        elif not text.strip():
            result = {"terms": [n.name for n in data.entities if n.kind == "term"]}
        elif product:
            filters = kg_filters.parse(text, data.entities)
            items = kg_filters.select(data, filters)
            result = {"filters": filters, "items": items, "total": len(items), "truncated": False}
        else:
            result = _terms(text, data, bodies, depth)
        return {**result, "version": version}
    except Unsupported:
        raise
    except (OSError, sqlite3.Error, ValueError, RuntimeError, KeyError, TypeError) as exc:
        raise Unavailable("图谱快照或来源不可用，请核验后重试。") from exc
