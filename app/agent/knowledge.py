"""本地图谱。词条边双向可浏览，商品属性在同一档案内求交集。"""

import contextlib
import re
import unicodedata
from collections import defaultdict, deque

from app.agent import terms
from app.services import lolibrary_backfill


def neighborhood(text, app, depth=1):
    dictionary = {t.id: t for t in terms.load_terms(app)}
    adj = defaultdict(dict)
    for t in dictionary.values():
        for target, label in t.relations:
            if target in dictionary:
                adj[t.id][target] = label
                adj[target][t.id] = "属于" if label == "类型" else label
    for t in dictionary.values():
        for target in t.related:
            if target in dictionary:
                adj[t.id].setdefault(target, "相关")
                adj[target].setdefault(t.id, "相关")

    roots = [t.id for t in terms.matched_terms(text, app)]
    queue = deque((key, 0) for key in roots)
    seen = set(roots)
    nodes, edges = [], []
    while queue:
        key, distance = queue.popleft()
        t = dictionary[key]
        body = ""
        doc = t.kb_ref.partition("#")[0]
        if re.fullmatch(r"term-[a-z0-9-]+", doc):
            with contextlib.suppress(OSError):
                body = (app.kb_dir / f"{doc}.md").read_text(encoding="utf8").partition("\n---\n")[2].strip()
        nodes.append({"id": key, "name": t.term, "ref": t.kb_ref, "text": body, "depth": distance})
        if distance >= depth:
            continue
        for target, label in adj[key].items():
            edges.append({"source": key, "target": target, "label": label})
            if target not in seen:
                queue.append((target, distance + 1))
                seen.add(target)
    return {"nodes": nodes, "edges": edges}


def term_hits(text, app):
    matches = terms.match_terms(text, app)
    if not matches:
        return []
    rest = unicodedata.normalize("NFKC", text).lower()
    for match in reversed(matches):
        rest = rest[: match.start] + rest[match.end :]
    # 只接管明确的定义、比较和关系题，保留洗护、交易等原有检索路径。
    rest = re.sub(
        r"[\s,、?？。]+|请问|和|与|跟|的|之间|有啥|有什么|有哪些|哪些|一下|是啥|是什么|什么意思|意思|区别在哪|区别|对比|差异|怎么区分|相关|关联|关系|术语|概念|词条|易混淆|吗|呢",
        "",
        rest,
    )
    if rest or len(matches) > 4:
        return []
    expand = bool(re.search("相关|关联|关系|易混淆", text))
    if not expand and len({m.term.kb_ref for m in matches}) < 2:
        return []
    graph = neighborhood(text, app, int(expand))
    names = {n["id"]: n["name"] for n in graph["nodes"]}
    hits = {}
    for n in graph["nodes"]:
        if not n["text"]:
            return []
        links = [
            names[e["source"]] + "（" + e["label"] + "）" + names[e["target"]]
            for e in graph["edges"]
            if e["target"] == n["id"]
        ]
        hits.setdefault(
            n["ref"],
            {
                "chunk_id": n["ref"],
                "author": n["name"],
                "text": " ".join(links + [n["text"]]),
                "retriever": "knowledge_graph",
            },
        )
    return list(hits.values())


COLORS = {
    "粉色": "Pink",
    "黑色": "Black",
    "白色": "White",
    "红色": "Red",
    "酒红色": "Wine",
    "象牙色": "Ivory",
    "藏青色": "Navy",
    "水蓝色": "Sax",
}
CATEGORIES = {"JSK": "JSK", "OP": "OP", "SK": "Skirt", "半身裙": "Skirt"}


def filters(text, app):
    from app.agent.dress import load_brands

    text = unicodedata.normalize("NFKC", text).strip()
    brands = {alias.casefold(): b.name for b in load_brands(app) for alias in (b.name, *b.aliases)}
    values = {
        "brand": brands,
        "category": {k.casefold(): v for k, v in CATEGORIES.items()},
        "color": {**COLORS, **{c.casefold(): c for c in COLORS.values()}},
    }
    fields = {}
    rest = text.casefold()
    for field, choices in values.items():
        if not choices:
            return None
        pattern = "|".join(map(re.escape, sorted(choices, key=len, reverse=True)))
        found = re.findall(r"(?<![a-z])(?:" + pattern + r")(?![a-z])", rest)
        if len(found) > 1:
            return None
        if found:
            fields[field] = choices[found[0]]
            rest = rest.replace(found[0], " ")
    year = re.search(r"(?:19|20)\d{2}", rest)
    if year:
        fields["year"] = year.group()
        rest = rest.replace(year.group(), " ", 1)
    if not {"brand", "category"} <= fields.keys() or len(fields) < 3:
        return None
    if re.sub(r"[\s,?。]+|请问|家|的|在|年|推出|发售|有|哪些|提供|配色|款式|列出|查询|吗", "", rest):
        return None
    return fields


def products(fields, ctx):
    from app.agent.channels import load_catalog

    details = lolibrary_backfill.load(ctx.settings)
    result = {}
    for record in load_catalog(ctx):
        slug = record["slug"]
        extra = details.get(slug, {})
        if not extra.get("ok") or extra.get("slug") != slug:
            extra = {}
        brand = record.get("brand")
        category = record.get("category")
        if brand != fields["brand"] or category != fields["category"]:
            continue
        year = str(extra.get("release_year") or record.get("release_year") or "")
        colors = extra.get("colors") or record.get("colors") or []
        if not isinstance(colors, list):
            colors = []
        if fields.get("year") and year != fields["year"]:
            continue
        if fields.get("color") and fields["color"] not in colors:
            continue
        result[slug] = {
            "slug": slug,
            "title": record.get("title") or slug,
            "brand": brand,
            "category": category,
            "year": year,
            "colors": colors,
            "url": record.get("url") or "",
        }
    return [result[key] for key in sorted(result)]
