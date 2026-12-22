"""KG-010。隔离构建两版，仅用合成输入和已归档的合成逐题报告。"""

import hashlib
import json
from pathlib import Path

import pytest

from app.agent.kg_build import run
from app.agent.kg_store import GraphStore
from app.config import AppSettings
from app.services.lolibrary_backfill import path_for
from eval.graph_cases import COUNTS, FIXTURE
from eval.graph_quality import collect, main
from eval.graph_quality_report import markdown
from eval.graph_results import review

ARCHIVE = Path(__file__).resolve().parents[1] / "archive"
PUBLISHED = ARCHIVE / "kg-007/results.jsonl"


def write_rows(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")


def details(app, n):
    write_rows(
        path_for(app),
        [
            {"slug": slug, "ok": True, "colors": ["private-value"] if i < n else []}
            for i, slug in enumerate("abcd")
        ],
    )


@pytest.fixture()
def app(workdir):
    config = AppSettings(
        data_dir=workdir / "data", content_dir=FIXTURE / "content", brand_scope="jp", _env_file=None
    )
    config.lolibrary_dir.mkdir(parents=True)
    write_rows(
        config.lolibrary_catalog_path,
        [
            {
                "slug": slug,
                "title": "private-title",
                "brand": "AP",
                "category": "JSK",
                "url": f"https://lolibrary.org/items/{slug}" if slug != "d" else "",
            }
            for slug in "abcd"
        ],
    )
    details(config, 3)
    return config


def cli(app, out):
    return ["--data-dir", str(app.data_dir), "--content-dir", str(app.content_dir), "--out", str(out)]


def test_four_records_and_read_only_comparison(app, workdir):
    previous = run("build", app)["build"]["version"]
    details(app, 2)
    current = run("build", app)["build"]["version"]
    paths = [app.graph_db_path, app.lolibrary_catalog_path, path_for(app)]
    before = [path.read_bytes() for path in paths]
    extra = ["--previous", previous, "--results", str(PUBLISHED)]
    for name in ("first", "again"):
        assert main(cli(app, workdir / name) + extra) == 0
    for name in ("quality.json", "report.md"):
        raw = (workdir / "first" / name).read_text(encoding="utf8")
        assert "private-" not in raw and "https://" not in raw
        assert raw == (workdir / "again" / name).read_text(encoding="utf8")
    assert "-25.00" in raw
    assert main(cli(app, workdir / "first")) == 1  # 不覆盖旧报告
    data = json.loads((workdir / "first/quality.json").read_text(encoding="utf8"))
    assert data["technical"]["version"] == current
    assert data["technical"]["history"] == "verified"
    assert data["evaluation"]["status"] == "passed"
    assert data["content"]["fields"]["colors"]["missing"] == {"count": 2, "total": 4, "rate": 0.5}
    (change,) = data["comparison"]["fields"]
    assert change == {
        "name": "colors",
        "before": {"count": 3, "total": 4, "rate": 0.75},
        "after": {"count": 2, "total": 4, "rate": 0.5},
        "delta_pp": -25.0,
        "counts": {"lost": 1},
        "samples": [{"slug_sha256": hashlib.sha256(b"c").hexdigest()[:16], "change": "lost"}],
    }
    assert [path.read_bytes() for path in paths] == before
    assert not app.db_path.exists()
    assert run("history", app)["active"] == current
    assert run("rollback", app, version=previous)["build"]["version"] == previous
    assert collect(app)["technical"]["inputs"] == "different"
    assert collect(app)["content"]["fields"]["colors"]["coverage"]["rate"] == 0.75


def test_same_value_confirmed_duplicate_rows_and_aliases(app):
    catalog = [json.loads(line) for line in app.lolibrary_catalog_path.read_text().splitlines()]
    catalog[0]["colors"] = ["private-value"]
    excluded = {"slug": "outside", "brand": "CN Demo"}
    write_rows(app.lolibrary_catalog_path, [*catalog, catalog[0], excluded, excluded])
    with path_for(app).open("a", encoding="utf8") as f:
        f.write('{"slug":"outside","ok":true}\n')
    run("build", app)
    data = collect(app)
    quality = data["content"]
    assert data["technical"]["products"]["counts"]["excluded"] == 1
    assert data["inputs"]["duplicate_rows"]["catalog"] == {"count": 1, "total": 5, "rate": 0.2}
    assert quality["duplicate_products"]["count"] == 0
    assert quality["fields"]["colors"]["coverage"]["rate"] == 0.75
    assert quality["sources"]["products"]["rate"] == 0.75
    assert quality["sources"]["selected"]["total"] == 11
    assert quality["sources"]["selected"]["count"] == 9
    assert quality["entities"]["lolibrary"]["count"] == 4
    assert quality["edges"]["记录品牌"]["count"] == 4
    assert quality["edges"]["指代设计元素"]["count"] == 1
    assert quality["isolated_by_kind"]["motif"]["rate"] == 1.0
    assert quality["isolated_by_kind"]["brand"]["count"] == 0
    assert quality["unresolved_aliases"]["term"]["count"] == 1


def test_rank_changes_and_keep_substitutions(app):
    previous = run("build", app)["build"]["version"]
    rows = [json.loads(line) for line in path_for(app).read_text(encoding="utf8").splitlines()]
    rows[0].update(colors=["Blue"], release_year=2020)
    rows[1].update(release_year=2020, original_price="500 JPY")
    write_rows(path_for(app), rows)
    run("build", app)
    diff = collect(app, previous=previous)["comparison"]["fields"]
    assert [(d["name"], d["delta_pp"]) for d in diff] == [
        ("release_year", 50.0),
        ("original_price", 25.0),
        ("colors", 0.0),
    ]
    assert diff[-1]["counts"] == {"changed": 1}
    assert collect(app.model_copy(update={"brand_scope": "all"}))["content"] is None


def test_unavailable_snapshot_or_import_is_not_zero_missing(app, workdir):
    out = workdir / "not-built"
    assert main(cli(app, out)) == 1
    assert json.loads((out / "quality.json").read_text(encoding="utf8"))["content"] is None
    assert not app.graph_db_path.exists()
    run("build", app)
    path_for(app).unlink()
    missing = collect(app)
    assert missing["technical"]["inputs"] == "not_installed"
    assert missing["content"]["fields"]["colors"]["missing"]["count"] == 1
    assert "商品文件未安装" in markdown(missing)
    path_for(app).write_text("invalid-private-input", encoding="utf8")
    failed = collect(app)
    assert failed["technical"]["inputs"] == "import_failed"
    assert "invalid-private-input" not in markdown(failed)
    assert "invalid-private-input" not in json.dumps(failed)
    assert failed["technical"]["snapshot"] == "verified"


def test_unavailable_history_and_corrupt_active(app):
    old = run("build", app)["build"]["version"]
    details(app, 0)
    run("build", app)
    assert collect(app, previous="unknown")["comparison"] is None
    with GraphStore(app)._connect("rw") as conn:
        conn.execute("UPDATE graph_snapshots SET payload='{}' WHERE version=?", (old,))
    result = collect(app, previous=old)
    assert result["technical"]["history"] == "invalid"
    assert result["comparison"] is None
    assert result["content"]["fields"]["colors"]["missing"]["rate"] == 1.0
    with GraphStore(app)._connect("rw") as conn:
        conn.execute("UPDATE product_fields SET raw='null'")
    result = collect(app)
    assert result["technical"]["snapshot"] == "invalid"
    assert result["content"] is None


def test_terms_only_has_no_product_denominator(app):
    path_for(app).unlink()
    run("build", app, terms_only=True)
    result = collect(app, terms_only=True)
    assert result["technical"]["inputs"] == "matched"
    assert result["content"]["fields"]["colors"]["missing"]["rate"] is None
    assert result["content"]["sources"]["selected"]["rate"] is None
    assert result["evaluation"]["status"] == "not_requested"
    assert "| colors | 不适用 | 不适用 |" in markdown(result)


def test_frozen_baseline_and_published():
    old = review(ARCHIVE / "kg-009/results.jsonl")
    assert old["status"] == "failed"
    assert [old["overall"][metric]["count"] for metric in ("exact", "path", "cite")] == [40, 40, 42]
    current = review(PUBLISHED)
    assert {k: group["total"] for k, group in current["categories"].items()} == COUNTS
    assert current["overall"]["total"] == 50
    assert current["statuses"]["ok"] == 50
    assert not any(current["critical"].values())


@pytest.mark.parametrize("fault", ["duplicate", "category", "missing", "score", "tampered", "unknown"])
def test_invalid_report_is_not_accepted(app, workdir, fault):
    path = workdir / "results.jsonl"
    rows = [json.loads(line) for line in PUBLISHED.read_text(encoding="utf8").splitlines()]
    if fault == "duplicate":
        rows[-1] = rows[0]
    elif fault == "category":
        rows[0]["category"] = rows[-1]["category"]
    elif fault == "missing":
        rows.pop()
    elif fault == "score":
        rows[0]["exact"] = False
    elif fault == "tampered":
        rows[0]["actual"]["entities"] = ["private-text"]
    else:
        rows[0]["status"] = "unknown"
    write_rows(path, rows)
    result = collect(app, results=path)
    assert result["evaluation"]["status"] == "invalid"
    assert "private-text" not in markdown(result)


def test_report_skips_and_critical_cases(workdir):
    rows = [json.loads(line) for line in PUBLISHED.read_text(encoding="utf8").splitlines()]
    rows[0].update(
        status="missing_data",
        actual={"entities": [], "paths": [], "evidence": {}},
        exact=False,
        path=False,
        cite=False,
    )
    product = rows[-1]
    product["actual"]["entities"].append("lolibrary:other")
    product["actual"]["paths"].append(["lolibrary:other", "配色", "private-color"])
    product.update(status="mismatch", exact=False, path=False)
    path = workdir / "results.jsonl"
    write_rows(path, rows)
    data = review(path)
    assert data["overall"]["exact"] == {"count": 48, "total": 49, "rate": 48 / 49}
    assert data["overall"]["skipped"] == 1
    assert data["critical"]["extra_product"] == [product["id"]]
    assert data["critical"]["unexpected_attribute"] == [product["id"]]
    assert "private-color" not in json.dumps(data)
