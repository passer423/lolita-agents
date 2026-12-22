"""KG-010 只读复核 KG-009 逐题明细。仅输出固定题号与统计量。"""

import hashlib
import json
from collections import Counter
from pathlib import Path

from pydantic import TypeAdapter

from eval.graph_cases import COUNTS, DEPTH, GOLDEN_SHA, VERSION, load_golden
from eval.graph_eval import METRICS, STATUS, Answer, score
from eval.graph_metrics import ratio

_ANSWER = TypeAdapter(Answer)


def _summary(rows: list[dict]) -> dict:
    scored = [r for r in rows if r["status"] != "missing_data"]
    return {
        "total": len(rows),
        "skipped": len(rows) - len(scored),
        **{k: ratio(sum(r[k] for r in scored), len(scored)) for k in METRICS},
    }


def review(path: Path) -> dict:
    cases = {c.id: c for c in load_golden()}
    raw = path.read_text(encoding="utf8")
    rows = []
    errors = {"extra_product": [], "unexpected_attribute": [], "missing_or_wrong_citation": []}
    for line in raw.splitlines():
        row = json.loads(line)
        case = cases.pop(row["id"])
        if any(row[k] != v for k, v in case.model_dump().items()):
            raise ValueError("逐题报告与冻结题集不一致")
        if set(row["actual"]) != {"entities", "paths", "evidence"}:
            raise ValueError("缺少实际结果或格式错误")
        answer = _ANSWER.validate_python(row["actual"])
        scores = score(case, answer)
        status = row["status"]
        if (
            status not in STATUS
            or any(row[k] is not hit for k, hit in scores.items())
            or (status == "ok") != all(scores.values())
            or (status in ("ok", "mismatch")) != bool(answer.entities)
        ):
            raise ValueError("逐题状态或分数不符")
        if status in ("error", "missing_data", "unsupported") and answer != Answer():
            raise ValueError("异常题不应带有答案")
        rows.append(row)
        if status == "missing_data":
            continue
        if case.category not in DEPTH:
            if set(answer.entities) - set(case.expected):
                errors["extra_product"].append(case.id)
            if {tuple(p) for p in answer.paths} - {tuple(p) for p in case.paths}:
                errors["unexpected_attribute"].append(case.id)
        if not scores["cite"]:
            errors["missing_or_wrong_citation"].append(case.id)
    if cases or Counter(r["category"] for r in rows) != COUNTS:
        raise ValueError("缺少题号或分类计数错误")
    statuses = {k: sorted(r["id"] for r in rows if r["status"] == k) for k in STATUS}
    outcome = "passed" if len(statuses["ok"]) == len(rows) else "failed"
    return {
        "status": "incomplete" if statuses["missing_data"] else outcome,
        "results_sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "golden_sha256": GOLDEN_SHA,
        "fixture_version": VERSION,
        "categories": {k: _summary([r for r in rows if r["category"] == k]) for k in COUNTS},
        "overall": _summary(rows),
        "statuses": {k: len(v) for k, v in statuses.items()},
        "issues": {k: v for k, v in statuses.items() if k != "ok" and v},
        "critical": {k: sorted(ids) for k, ids in errors.items()},
    }
