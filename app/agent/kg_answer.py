"""明确的筛选、关系和路径问题直接按已核验的结果作答，避免弱证据重新引入候选。"""

import re

from app.agent import kg, kg_filters, kg_query
from app.agent.channels import CHANNEL_SOURCE_KIND, LOLIBRARY_TOP_K


def _paths(result):
    depth = result["depth"]
    names = {n["id"]: n["name"] for n in result["nodes"]}
    rows = []
    for p in result["paths"]:
        path = p["path"]
        if len(path) != depth * 2 + 1:
            continue
        text = names[path[0].removeprefix("term:")]
        for label, key in zip(path[1::2], path[2::2], strict=True):
            text += f" —{label}→ {names[key.removeprefix('term:')]}"
        origin = result["origins"][path[-1]]
        rows.append(
            {
                "ref": origin["ref"] or origin["location"],
                "text": text,
                "title": names[path[-1].removeprefix("term:")],
                "paths": [p],
                "url": "",
            }
        )
    return rows


def _products(result):
    rows = []
    for item in result["items"]:
        extra = [
            f"{p['path'][1]} {p['path'][2]}"
            for p in item["paths"]
            if p["path"][1] not in ("记录品牌", "记录品类", "配色", "发售年份")
        ]
        text = (
            f"{item['brand']} {item['title']}，品类 {item['category']}，"
            f"发售年份 {item['year'] or '未知'}，配色 {', '.join(item['colors']) or '未知'}"
        )
        # 档案标题中的数字方括号不是引用编号。
        text = re.sub(r"\[(\d+)\]", r"（\1）", text)
        rows.append(
            {
                "ref": item["slug"],
                "url": item["url"],
                "title": item["title"],
                "text": "，".join([text, *extra]),
                "paths": item["paths"],
            }
        )
    return rows


def lookup(question, app, *, only=None):
    """None 表示继续常规问答。空集、未知和失败均为终态，不允许回落。"""
    product = kg_filters.is_list(question, app) or bool(re.search("系列.*(?:版本|款式|再贩)", question))
    channel = "lolibrary" if product else "own"
    if only and only != channel:
        return None
    if not product and not re.search(
        r"(?:[一二两三四五六七八九十0-9]+)(?:跳|步)|第二层|直接邻居|直接关系|直接走到|相关术语|关联词条|有哪些关系|候选词条|图谱|出边|入边|易混淆的词|(?:类型|对比|搭配|参见|属于|易混淆)关系",
        kg.alias_key(question),
    ):
        return None
    depth = 2 if re.search("[二两2](?:跳|步)|第二层", kg.alias_key(question)) else 1
    if "候选词条" in question:
        depth = 0
    try:
        result = kg_query.query(question, app, depth, product=product)
    except kg_query.Unsupported as exc:
        result = {"status": "unsupported", "message": str(exc)}
    except kg_query.Unavailable as exc:
        result = {"status": "unavailable", "message": str(exc)}
    render = _products if product else _paths
    rows = [] if "message" in result else render(result)
    cap = app.evidence_max_items
    if product:
        cap = min(cap, LOLIBRARY_TOP_K) if cap > 0 else LOLIBRARY_TOP_K
    total = len(rows)
    shown = rows[:cap] if cap > 0 else rows
    # 共享 kb_ref 只编一个引用号，不能因此合并终点或丢弃另一条路径。
    grouped = {}
    for row in shown:
        if row["ref"] not in grouped:
            grouped[row["ref"]] = {
                **row,
                "channel": channel,
                "source_kind": CHANNEL_SOURCE_KIND[channel],
                "retriever": "knowledge_graph",
                "version": result["version"],
                "total": total,
                "truncated": len(shown) < total,
            }
        else:
            hit = grouped[row["ref"]]
            hit["paths"].extend(row["paths"])
            hit["text"] += "\n" + row["text"]
    unit = "条档案" if product else ("条最短路径" if depth else "个候选词条")
    message = result.get("message") or (
        "本地档案没有符合全部条件的记录，不能据此判断是否发售。"
        if product
        else "未查到有来源的路径或候选，结果未知。"
    )
    if shown:
        message = f"共 {total} {unit}，展示 {len(shown)} 条。"
        if not result["version"]:
            message += "尚未发布整图，使用本机源文件。"
    return {
        "channel": channel,
        "evidence": list(grouped.values()),
        "total": total,
        "message": message,
        "version": result.get("version"),
        "status": result.get("status", "ok" if shown else "no_result"),
    }
