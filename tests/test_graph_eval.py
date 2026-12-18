"""KG-009 守住金标、隔离和计分，不把旧版能力缺口设成 CI 门槛。"""

import json
from collections import Counter

import pytest

from app.config import AppSettings
from eval import graph_eval
from eval.graph_cases import COUNTS, GOLDEN, load_golden
from eval.graph_eval import Answer, evaluate, local_controls, main, report, score


def test_offline_all_50(workdir, monkeypatch):
    def forbidden(*args):
        pytest.fail("默认评测不能读取本机图谱")

    monkeypatch.setattr(graph_eval, "local_controls", forbidden)
    out = workdir / "baseline"
    assert main(["--out", str(out)]) == 0
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text(encoding="utf8").splitlines()]
    assert len({r["id"] for r in rows}) == len(rows) == 50
    assert Counter(r["category"] for r in rows) == COUNTS
    assert all(r["status"] not in ("error", "missing_data") for r in rows)
    text = (out / "report.md").read_text(encoding="utf8")
    for category, n in {**COUNTS, "总计": 50}.items():
        assert f"| {category} | {n} |" in text
    assert "未运行" in text


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("id", "A02", "重复题号"),
        ("query", " ", "query"),
        ("snapshot", "other", "snapshot"),
        ("category", "其他", "未知类别"),
        ("expected", [], "expected"),
        ("expected", ["term:missing"], "预期与路径不符"),
        ("paths", [[]], "路径长度"),
        ("evidence", {"term:jsk": "wrong#0"}, "证据无效"),
        ("reason", "随意改动", "与冻结题集不符"),
    ],
)
def test_invalid_golden(workdir, field, value, message):
    lines = GOLDEN.read_text(encoding="utf8").splitlines()
    lines[0] = json.dumps({**json.loads(lines[0]), field: value})
    path = workdir / "bad.jsonl"
    path.write_text("\n".join(lines), encoding="utf8")
    with pytest.raises(ValueError, match=message) as err:
        load_golden(path)
    assert str(path) in str(err.value)


def test_wrong_distribution_even_when_total_is_50(workdir):
    lines = GOLDEN.read_text(encoding="utf8").splitlines()
    path = workdir / "bad-count.jsonl"
    path.write_text("\n".join(lines).replace("条件筛选", "发售版本", 1), encoding="utf8")
    with pytest.raises(ValueError, match="类别计数错误"):
        load_golden(path)


def test_fabricated_paths_rejected_before_scoring(workdir):
    raw = GOLDEN.read_text(encoding="utf8")
    path = workdir / "bad-path.jsonl"
    for before, after, message in [
        ('"类型"', '"属于"', "方向或关系"),
        ('"发售年份","2021"', '"发售年份","2024"', "商品路径无效"),
    ]:
        path.write_text(raw.replace(before, after, 1), encoding="utf8")
        with pytest.raises(ValueError, match=message):
            load_golden(path)


def test_wrong_answers_lose_points_independently():
    cases = {c.id: c for c in load_golden()}
    case = cases["V01"]
    key = "lolibrary:demo-moon21"
    paths = [
        [key, "记录品牌", "Angelic Pretty"],
        [key, "记录品类", "JSK"],
        [key, "发售年份", "2021"],
        [key, "配色", "Black"],
    ]
    answer = Answer([key], paths, {key: "https://lolibrary.org/items/demo-moon21"})
    assert all(score(case, answer).values())
    answer.entities.append("lolibrary:demo-moon24")
    assert not score(case, answer)["exact"]
    answer.entities.pop()
    paths[-1][-1] = "Pink"
    assert score(case, answer) == {"exact": True, "path": False, "cite": True}
    answer.evidence[key] = "https://lolibrary.org/items/demo-moon24"
    assert not score(case, answer)["cite"]

    reverse = Answer(["term:frame"], [["term:frame", "类型", "term:ring"]])
    assert score(cases["D04"], reverse)["exact"]
    assert not score(cases["D04"], reverse)["path"]
    multi = cases["M07"]
    assert not score(multi, Answer(multi.expected, multi.paths[1:], multi.evidence))["path"]


def test_status_and_denominators():
    outcomes = iter([None, Answer(), FileNotFoundError(), RuntimeError("private detail")])

    def fake(query, depth, app):
        value = next(outcomes)
        if isinstance(value, Exception):
            raise value
        return value

    rows = evaluate(load_golden()[:4], None, fake)
    assert [r["status"] for r in rows] == ["unsupported", "no_result", "missing_data", "error"]
    assert rows[-1]["detail"] == "RuntimeError"
    assert "| 总计 | 3 | 0/3 (0.0%) | 0/3 (0.0%) | 0/3 (0.0%) | 1 |" in report(rows, None)


def test_local_missing_is_not_an_empty_match(workdir):
    app = AppSettings(data_dir=workdir, brand_scope="jp", _env_file=None)
    controls = local_controls(app)
    assert controls and all(c["status"] == "missing_data" and not c["exact"] for c in controls)
    assert not app.graph_db_path.exists()


def test_local_source_drift_prevents_comparison(workdir, monkeypatch):
    app = AppSettings(data_dir=workdir, brand_scope="jp", _env_file=None)
    app.graph_db_path.parent.mkdir(parents=True)
    app.graph_db_path.touch()

    def different_file_version(action, app):
        if action == "verify":
            return {"build": {"version": graph_eval.LOCAL_VERSION}}
        return {"version": "changed"}

    monkeypatch.setattr(graph_eval.kg_build, "run", different_file_version)
    assert all(c["detail"] == "源文件版本不符" for c in local_controls(app))
