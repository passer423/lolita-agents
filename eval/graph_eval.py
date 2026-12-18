"""KG-009 图谱专项评测。python -m eval.graph_eval [--local]"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from app.agent import channels, kg_build, knowledge
from app.config import AppSettings, settings
from eval.graph_cases import COUNTS, DEPTH, FIXTURE, GOLDEN_SHA, ROOT, VERSION, Case, load_golden

LOCAL_VERSION = "kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0"
# 独立从原始两表逐 slug 核定。仅保存条数及排序后的 slug 集合摘要。
CONTROLS = [
    ("AP 2026年 JSK", 3, "4cc928d04ed6a17964eed80435ef65cb56b057e65f6ed5e6879e3ea82650f818"),
    ("IW 2026年 OP", 25, "94d414f9be1fba9d88bea378ad1246c1b6c941098ede15ba241ae01d755a16dc"),
    ("VM 2026年 SK", 6, "4928ae1ba3af071d273b0d6e81e94222d437a2aaf03c375d2ed2797f7da9129d"),
    ("Baby 2026年 JSK", 7, "052df1b40fde6af193f1269751846c0bc04a1b740d1bcb053a7a507302f25a94"),
    ("AP 1990年 JSK", 0, hashlib.sha256(b"").hexdigest()),
]
METRICS = {"exact": "集合完全匹配", "path": "路径正确", "cite": "证据命中"}
STATUS = {
    "ok": "通过",
    "mismatch": "不匹配",
    "unsupported": "未支持",
    "missing_data": "缺数据",
    "no_result": "查无结果",
    "error": "程序异常",
}


@dataclass
class Answer:
    entities: list[str] = field(default_factory=list)
    paths: list[list[str]] = field(default_factory=list)
    evidence: dict[str, str] = field(default_factory=dict)


def _terms(graph, depth):
    # 只投影旧图实际返回的分层节点和有向边，不补逆边，不从词库补路径。
    nodes = graph["nodes"]
    levels = {n["id"]: n["depth"] for n in nodes}
    paths = [["term:" + key] for key, level in levels.items() if level == 0]
    for step in range(1, depth + 1):
        paths = [
            [*p, e["label"], "term:" + e["target"]]
            for p in paths
            for e in graph["edges"]
            if p[-1] == "term:" + e["source"] and levels[e["target"]] == step
        ]
    return Answer(
        sorted("term:" + key for key, level in levels.items() if level == depth),
        sorted(paths),
        {"term:" + n["id"]: n["ref"] for n in nodes if n["text"] and n["ref"]},
    )


def _products(items):
    result = Answer()
    for item in items:
        key = "lolibrary:" + item["slug"]
        result.entities.append(key)
        result.paths.extend(
            [
                [key, "记录品牌", item["brand"]],
                [key, "记录品类", item["category"]],
                [key, "发售年份", item["year"] or "未知"],
            ]
        )
        result.paths.extend([key, "配色", color] for color in item["colors"] or ["未知"])
        if item["url"]:
            result.evidence[key] = item["url"]
    return result


def legacy(query, depth, app):
    """传入题面和接口深度。商品仅测结构化档案分支，不把回落的词条当商品。"""
    if depth is not None:
        return _terms(knowledge.neighborhood(query, app, depth), depth)
    fields = knowledge.filters(query, app)
    if fields is None:
        return None
    return _products(knowledge.products(fields, channels.RecallContext(app)))


def ask(query, depth, app, runner):
    try:
        answer = runner(query, depth, app)
        if answer is None:
            return "unsupported", Answer(), ""
        return "ok" if answer.entities else "no_result", answer, ""
    except FileNotFoundError as exc:
        return "missing_data", Answer(), type(exc).__name__
    except Exception as exc:
        # 继续记录余题，最终非零退出。不把本机路径、语料或异常参数写进报告。
        return "error", Answer(), type(exc).__name__


def score(case: Case, answer: Answer):
    return {
        "exact": set(answer.entities) == set(case.expected),
        "path": {tuple(p) for p in answer.paths} == {tuple(p) for p in case.paths},
        "cite": case.evidence.items() <= answer.evidence.items(),
    }


def evaluate(cases, app, runner=legacy):
    rows = []
    for case in cases:
        status, answer, detail = ask(case.query, DEPTH.get(case.category), app, runner)
        metrics = score(case, answer)
        if status == "ok" and not all(metrics.values()):
            status = "mismatch"
        rows.append(
            {
                **case.model_dump(),
                "actual": asdict(answer),
                "status": status,
                "detail": detail,
                **metrics,
            }
        )
    return rows


def local_controls(app):
    # 同时锁住活动库和旧版实际读取的源文件。缺库时避免 SQLite 新建空文件。
    try:
        if not app.graph_db_path.is_file():
            raise FileNotFoundError
        if app.brand_scope.lower() != "jp":
            failure = "missing_data", "需要 JP 范围"
        elif kg_build.run("verify", app)["build"]["version"] != LOCAL_VERSION:
            failure = "missing_data", "活动快照版本不符"
        elif kg_build.run("check", app)["version"] != LOCAL_VERSION:
            failure = "missing_data", "源文件版本不符"
        else:
            failure = None
    except FileNotFoundError as exc:
        failure = "missing_data", type(exc).__name__
    except Exception as exc:
        failure = "error", type(exc).__name__
    results = []
    for query, count, digest in CONTROLS:
        if failure:
            status, detail = failure
            matched, size = False, None
        else:
            status, answer, detail = ask(query, None, app, legacy)
            slugs = sorted({key.removeprefix("lolibrary:") for key in answer.entities})
            size = len(slugs)
            actual = hashlib.sha256("\n".join(slugs).encode()).hexdigest()
            matched = status in ("ok", "no_result") and size == count and actual == digest
            if status == "ok" and not matched:
                status = "mismatch"
        results.append(
            {
                "query": query,
                "expected": count,
                "actual": size,
                "status": status,
                "exact": matched,
                "detail": detail,
            }
        )
    return results


def report(rows, controls):
    lines = [
        "# KG-009 图谱评测 · 旧版 knowledge 查询",
        "",
        "旧版查询基准提交为 `a47701847a385205585e01b91979f6c286dc7416`。运行时使用当前工作树的查询代码。",
        "",
        f"合成样本 kg009-v1，JP，KG-006 版本 `{VERSION}`。",
        f"题集 SHA-256 为 `{GOLDEN_SHA}`。",
        "",
        "三项均按题计，未支持、查无结果和异常留在分母。仅缺少适用数据时跳过。",
        "",
        "| 类别 | 分母 | 集合完全匹配率 | 路径正确率 | 证据命中率 | 跳过 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for category in [*COUNTS, "总计"]:
        group = [r for r in rows if category == "总计" or r["category"] == category]
        scored = [r for r in group if r["status"] != "missing_data"]
        n = len(scored)
        rates = []
        for metric in METRICS:
            hits = sum(r[metric] for r in scored)
            rates.append(f"{hits}/{n} ({hits / n:.1%})" if n else "—")
        lines.append(f"| {category} | {n} | {' | '.join(rates)} | {len(group) - n} |")
    counts = Counter(r["status"] for r in rows)
    lines.extend(["", "，".join(f"{name} {counts[key]}" for key, name in STATUS.items()) + "。"])
    for key, name in STATUS.items():
        if key != "ok" and counts[key]:
            ids = "、".join(r["id"] for r in rows if r["status"] == key)
            lines.extend(["", f"- {name} {ids}"])
    lines.extend(
        [
            "",
            "## 逐题结果",
            "",
            "[完整明细](results.jsonl) 保留预期与实际的实体、路径和证据。",
            "",
            "| ID | 问题 | 状态 | 未命中指标 |",
            "|---|---|---|---|",
        ]
    )
    for r in rows:
        missed = "、".join(name for key, name in METRICS.items() if not r[key])
        lines.append(f"| {r['id']} | {r['query']} | {STATUS[r['status']]} | {missed or '—'} |")
    lines.extend(["", "## 本机真实商品对照（独立于 50 题）", ""])
    if controls is None:
        lines.append("未运行。加 `--local` 核验本机快照与源文件。")
    else:
        lines.extend(
            [
                f"JP 版本 `{LOCAL_VERSION}`。只比较来源 slug 集合。空集只说明本快照无命中。",
                "",
                "| 问题 | 预期数 | 返回数 | 状态 | 集合完全匹配 |",
                "|---|---:|---:|---|---|",
            ]
        )
        for c in controls:
            size = c["actual"] if c["actual"] is not None else "—"
            state = STATUS[c["status"]] + (" " + c["detail"] if c["detail"] else "")
            match = "是" if c["exact"] else "否"
            lines.append(f"| {c['query']} | {c['expected']} | {size} | {state} | {match} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="另跑本机 KG-006 真实商品对照")
    parser.add_argument("--out", type=Path, help="指定新目录，默认写 eval/reports/graph-时间戳")
    args = parser.parse_args(argv)
    app = AppSettings(content_dir=FIXTURE / "content", data_dir=FIXTURE, brand_scope="jp", _env_file=None)
    try:
        cases = load_golden()
        kg_build.run("check", app, version=VERSION)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    rows = evaluate(cases, app)
    controls = local_controls(settings) if args.local else None
    out = args.out or ROOT / "reports" / datetime.now().strftime("graph-%Y%m%d-%H%M%S-%f")
    out.mkdir(parents=True, exist_ok=False)
    with (out / "results.jsonl").open("w", encoding="utf8") as handle:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=handle)
    (out / "report.md").write_text(report(rows, controls), encoding="utf8")
    print(out / "report.md")
    return int(any(r["status"] in ("error", "missing_data") for r in rows + (controls or [])))


if __name__ == "__main__":
    raise SystemExit(main())
