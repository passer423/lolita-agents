"""KG-010 的 Markdown 投影与统计口径。"""

from eval.graph_eval import METRICS, STATUS

STATES = {
    "verified": "通过",
    "matched": "通过，预检与生效版本相同",
    "checked": "预检通过，未验证与快照一致",
    "different": "未通过，预检与生效版本不同",
    "missing": "未验证，未找到材料",
    "invalid": "未通过，材料不完整、校验失败或不兼容",
    "unverified": "未验证",
    "not_requested": "未验证，未指定",
    "not_installed": "未验证，商品文件未安装",
    "import_failed": "未通过，商品导入或对账失败",
    "precheck_failed": "未通过，输入预检失败",
    "passed": "通过",
    "failed": "未通过",
    "incomplete": "未验证全部题目，存在跳过",
}
CHANGES = {
    "gained": "补齐",
    "lost": "丢失",
    "changed": "换值",
    "added": "新增有值",
    "added_missing": "新增缺值",
    "removed": "移除有值",
    "removed_missing": "移除缺值",
}
CRITICAL = {
    "extra_product": "多返回商品",
    "unexpected_attribute": "超出预期的商品属性路径",
    "missing_or_wrong_citation": "预期引用缺失或不符",
}


def _rate(item):
    if item["rate"] is None:
        return "不适用"
    return f"{item['count']}/{item['total']} ({item['rate']:.2%})"


def _table(title, rows):
    return [
        "",
        f"| {title} | 数量 / 分母（比例） |",
        "|---|---:|",
        *(f"| {key} | {_rate(item)} |" for key, item in rows.items()),
    ]


def _content(c):
    if c is None:
        return ["生效快照未通过核验或不存在。全部快照指标未验证，不以零代替缺测。"]
    lines = [
        "按实体键和原始有向三元组分别去重，分母为全部实体、全部原始边。不计浏览反向边。",
        "没有任何原始入边或出边即孤立，字段观察和别名不算边。各类孤立率以该类实体为分母。",
        "",
        f"孤立节点共 {_rate(c['isolated'])}。",
        "",
        "| 类别 | 占实体 | 类内孤立 |",
        "|---|---:|---:|",
    ]
    for name, metric in c["entities"].items():
        lines.append(f"| {name} | {_rate(metric)} | {_rate(c['isolated_by_kind'][name])} |")
    lines.extend(_table("关系", c["edges"]))
    lines.extend(
        [
            "",
            "每类独立计算多键名称数 / 该类非空规范化名称数。含正名与别名，按 KG-003 归一去重，"
            "不跨类合并。商品标题不作别名。受控词表候选见源文件统计。",
            *_table("未解析别名", c["unresolved_aliases"]),
            "",
            "可追溯事实数 / 该组事实数。实体、原始边和采用字段分别计算，商品是实体子集。"
            "至少一份未否决证据有定位，术语及其出边还需引用，第三方还需同 slug 原链接。"
            "覆盖不代表已人工审核。",
            *_table("来源覆盖", c["sources"]),
            "",
            f"快照重复档案（同 slug 多余条数 / 商品节点数）为 {_rate(c['duplicate_products'])}。",
            "",
            "每行分母为范围内已导入的唯一 slug 数，排除范围外、隔离和重复记录。"
            "标题及链接取节点，其余只计 selected。无采用值即缺失，包括空值及未提供的键。"
            "不把 confirmed、conflict 或另一档案当独立取值。",
            "",
            "| 字段 | 有值 / 档案 | 缺失 / 档案 |",
            "|---|---:|---:|",
        ]
    )
    for name, stats in c["fields"].items():
        lines.append(f"| {name} | {_rate(stats['coverage'])} | {_rate(stats['missing'])} |")
    return lines


def _comparison(diff):
    if diff is None:
        return ["未验证版本差异。"]
    lines = []
    for label, key in (("实体", "entity_types"), ("原始边", "relations")):
        changes = "、".join(f"{k} {v:+d}" for k, v in diff[key].items() if v)
        lines.append(f"- {label}数量变化为 {changes or '无变化'}。")
    if not diff["fields"]:
        lines.append("字段对比不适用。" if diff["fields"] is None else "字段无变化。")
        return lines
    lines.extend(
        [
            "",
            "按覆盖率变化绝对值降序，各版使用各自的档案分母。百分点为当前减历史。"
            "同一 slug 换值也列出。每项最多展示三个 slug 的 UTF-8 SHA-256 前 16 位。",
            "",
            "| 字段 | 历史 | 当前 | 百分点 | 变化 | 样本 |",
            "|---|---:|---:|---:|---|---|",
        ]
    )
    for row in diff["fields"]:
        counts = "、".join(f"{CHANGES[k]} {v}" for k, v in row["counts"].items())
        samples = "、".join(f"{s['slug_sha256']} {CHANGES[s['change']]}" for s in row["samples"])
        lines.append(
            f"| {row['name']} | {_rate(row['before'])} | {_rate(row['after'])} | "
            f"{row['delta_pp']:+.2f} | {counts} | {samples} |"
        )
    return lines


def _evaluation(data):
    lines = [STATES[data["status"]]]
    if "overall" not in data:
        return lines
    lines.extend(
        [
            "",
            f"- 冻结题集 SHA-256 `{data['golden_sha256']}`",
            f"- 逐题结果 SHA-256 `{data['results_sha256']}`",
            f"- 题集对应合成版本 `{data['fixture_version']}`",
            "",
            "按冻结题号、题面、预期和实际结果复算。每项为命中题数 / 非缺数据题数，异常留在分母。"
            "本机对照与开放式回答不计入。",
            "",
            f"| 分类 | 题数 | 跳过 | {' | '.join(METRICS.values())} |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for name, group in {**data["categories"], "合计": data["overall"]}.items():
        scores = " | ".join(_rate(group[k]) for k in METRICS)
        lines.append(f"| {name} | {group['total']} | {group['skipped']} | {scores} |")
    lines.extend(["", "，".join(f"{STATUS[k]} {n}" for k, n in data["statuses"].items()) + "。", ""])
    for key, ids in data["issues"].items():
        lines.append(f"- {STATUS[key]} {'、'.join(ids)}")
    lines.append("")
    lines.append("以下按题计，可重叠。异常属性路径提示核查跨档取值，不能单凭差异断定成因。")
    lines.append("")
    for key, ids in data["critical"].items():
        lines.append(f"- {CRITICAL[key]} {len(ids)} 题 {'、'.join(ids)}".rstrip())
    return lines


def markdown(result):
    t, inputs = result["technical"], result["inputs"]
    lines = [
        "# KG-010 图谱质量报告",
        "",
        "## 技术校验",
        "",
        f"模式 {t['mode']}，范围 {t['scope']}。未指定的检查不作通过处理。",
        "",
        f"- KG-006 生效快照（完整性、外键、落库及回放摘要）{STATES[t['snapshot']]}",
        f"- 当前源文件 {STATES[t['inputs']]}",
        f"- 历史回放材料（仅核对版本、范围、模式及输入摘要）{STATES[t['history']]}",
    ]
    if "missing_files" in inputs:
        lines.append("- 未安装文件 " + "、".join(f"{s}.jsonl" for s in inputs["missing_files"]))
    for name, value in (
        ("生效", t.get("version")),
        ("预检", inputs.get("version")),
        ("历史", t.get("previous")),
    ):
        if value:
            lines.append(f"- {name}版本 `{value}`")
    if m := t.get("manifest"):
        lines.append(
            f"- 契约 {m['kg_version']}，实体 {m['entities']}，边 {m['edges']}，证据 {m['evidence']['total']}"
        )
        for key in ("digest", "ontology_digest", "references_digest"):
            lines.append(f"- {key} `{m[key]}`")
    if p := t.get("products"):
        counts = p["counts"]
        lines.append(
            f"- 两表交集 {p['intersection']}，纳入 {counts['imported']}，排除 {counts['excluded']}，"
            f"隔离 {counts['quarantined']}"
        )
        lines.append("- 字段观察 " + "、".join(f"{k} {v}" for k, v in m["field_status"].items()))
        lines.append("- 导入提示 " + ("、".join(f"{k} {v}" for k, v in p["warning_counts"].items()) or "无"))
    lines.extend(
        [
            "",
            "## 内容质量 · 生效快照",
            "",
            *_content(result["content"]),
            "",
            "## 内容质量 · 本次预检源文件",
            "",
        ]
    )
    if inputs["status"] == "checked":
        lines.append(
            "受控词表未解析名称（多键或 candidates 待定 / 全部非空归一名称，跨四类去重）为 "
            f"{_rate(inputs['unresolved_ontology'])}。"
        )
        if inputs["duplicate_rows"]:
            lines.extend(
                _table("重复档案（各文件已纳入 slug 的多余行 / 这些键的全部行）", inputs["duplicate_rows"])
            )
        else:
            lines.append("词库模式的商品重键统计不适用。")
    else:
        lines.append("未验证源文件重复行和受控候选。仅凭快照无法还原这两项。")
    lines.extend(
        [
            "",
            "## 版本差异",
            "",
            *_comparison(result["comparison"]),
            "",
            "## KG-009 专项评测",
            "",
            *_evaluation(result["evaluation"]),
        ]
    )
    return "\n".join(lines) + "\n"
