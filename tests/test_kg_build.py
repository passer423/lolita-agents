"""KG-006。真实词典的临时副本 + 合成商品，不碰线上或任何现有运行库。"""

import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from app.agent import kg_build, kg_inputs, terms
from app.agent.kg_build import run
from app.agent.kg_store import GraphStore
from app.config import AppSettings
from app.services.lolibrary_backfill import path_for


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def detail(app, year=2021, color="Black", fetched="once"):
    write(
        path_for(app),
        {"slug": "a", "ok": True, "release_year": year, "colors": [color], "fetched_at": fetched},
    )


@pytest.fixture()
def app(workdir):
    app = AppSettings(
        data_dir=workdir / "数据", content_dir=workdir / "词库", brand_scope="jp", _env_file=None
    )
    shutil.copytree(Path(__file__).resolve().parents[1] / "content", app.content_dir)
    app.lolibrary_dir.mkdir(parents=True)
    write(app.lolibrary_catalog_path, {"slug": "a", "title": "Test JSK", "brand": "AP", "category": "JSK"})
    detail(app)
    return app


def selected(view):
    return {f.name: f.parsed for f in view.product_fields("lolibrary:a") if f.status == "selected"}


def test_complete_replay_and_terms_only_isolation(app):
    candidate = run("check", app)
    assert not app.graph_db_path.exists()
    result = run("build", app, version=candidate["version"])
    assert candidate["manifest"] == result["manifest"]
    assert result["build"]["digest"] == candidate["manifest"]["digest"]
    store = GraphStore(app)
    with store.read() as view:
        assert view.entity("term:jsk").evidence.ref == view.entity("term:op").evidence.ref
        assert view.entity("element:ruffle")
        assert {e.label for e in view.declarations("lolibrary:a")} == {"记录品牌", "记录品类"}
        assert selected(view)["colors"] == ["Black"]
        assert (
            sum(1 for kind in ("own_content", "third_party") for _ in view.by_source(kind))
            == result["manifest"]["evidence"]["total"]
        )
    detail(app, fetched="only time changed")
    replay = run("build", app)
    assert replay["unchanged"] and replay["build"] == result["build"]
    assert run("history", app)["versions"] == (candidate["version"],)
    path_for(app).unlink()
    isolated = run("build", app, terms_only=True)
    assert isolated["database"] != str(store.path)
    assert isolated["manifest"]["products"] is None
    assert run("verify", app)["build"] == result["build"]
    with pytest.raises(ValueError, match="无快照"):
        store.publish("partial", [], [])


@pytest.mark.parametrize(
    "fault, message",
    [
        ("missing", "details.jsonl"),
        ("garbled", "坏行"),
        ("empty", "为空"),
        ("duplicate", "重复 ID"),
        ("dangling", "未知目标"),
        ("unknown", "未知关系"),
        ("kb", "引用"),
        ("bad_field", "字段无效"),
        ("bad_ontology", "非法子类"),
        ("bad_terms", "lolita_terms.json"),
        ("wrong_key", "隔离"),
    ],
)
def test_bad_input_does_not_publish(app, fault, message):
    before = run("build", app)["build"]
    path = terms.terms_path(app)
    data = json.loads(path.read_text(encoding="utf-8"))
    first = data["terms"][0]
    if fault == "missing":
        path_for(app).unlink()
    elif fault == "garbled":
        app.lolibrary_catalog_path.write_text("{", encoding="utf-8")
    elif fault == "empty":
        path_for(app).write_text("", encoding="utf-8")
    elif fault == "duplicate":
        data["terms"].append(first)
    elif fault == "dangling":
        first["related"] = ["unknown"]
    elif fault == "unknown":
        first["relations"] = {"tongbao": "不存在"}
    elif fault == "kb":
        (app.kb_dir / "term-tonglo.md").write_text("无效正文", encoding="utf-8")
    elif fault == "bad_field":
        detail(app, year="??")
    elif fault == "bad_ontology":
        concept = app.content_dir / "ontology" / "style.json"
        values = json.loads(concept.read_text(encoding="utf-8"))
        values[0]["subtype"] = "unknown"
        write(concept, values)
    elif fault == "bad_terms":
        first["match"] = [1]
    elif fault == "wrong_key":
        write(path_for(app), {"slug": "not-a", "ok": True})
    write(path, data)
    with pytest.raises((ValueError, OSError), match=message):
        run("build", app)
    assert run("verify", app)["build"] == before


def test_modify_remove_rollback_without_original_files(app):
    original = run("build", app)["build"]
    path = terms.terms_path(app)
    doc = json.loads(path.read_text(encoding="utf-8"))
    first = doc["terms"][0]
    del first["relations"]["fullset"]
    write(path, doc)
    detail(app, year=2024, color="Pink")
    with pytest.raises(ValueError, match="预检版本"):
        run("build", app, version=original["version"])
    store = GraphStore(app)
    with store.read() as pinned:
        changed = run("build", app)
        assert changed["delta"]["edges"]["removed"] == 1
        assert changed["delta"]["fields"]["changed"] == 2
        assert selected(pinned)["colors"] == ["Black"]
        assert pinned.build.version == original["version"]
        with store.read() as current:
            assert selected(current)["colors"] == ["Pink"]
            assert not any(
                e.label == "对比" and e.target == "term:fullset" for e in current.declarations("term:tonglo")
            )
    path.unlink()
    path_for(app).unlink()
    restored = run("rollback", app, version=original["version"])
    assert restored["build"] == original
    assert run("verify", app, version=original["version"])["build"] == original
    with store.read() as current:
        assert selected(current)["colors"] == ["Black"]
        assert any(
            e.label == "对比" and e.target == "term:fullset" for e in current.declarations("term:tonglo")
        )
    assert len(run("history", app)["versions"]) == 2


@pytest.mark.parametrize("table", ["product_fields", "graph_snapshots"])
def test_transaction_abort_does_not_leak_new_rows(app, table):
    original = run("build", app)["build"]
    store = GraphStore(app)
    detail(app, year=2024, color="Pink")
    with store._connect("rw") as conn:
        conn.execute(
            f"CREATE TRIGGER abort_build BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT, 'interrupted'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        run("build", app)
    assert run("verify", app)["build"] == original
    assert run("history", app)["versions"] == (original["version"],)
    with store.read() as view:
        assert selected(view)["release_year"] == 2021


def test_failed_candidate_while_sources_change(app, monkeypatch):
    actual = kg_inputs.import_lolibrary

    def concurrent_update(*args, **kwargs):
        result = actual(*args, **kwargs)
        detail(app, year=2025)
        return result

    monkeypatch.setattr(kg_inputs, "import_lolibrary", concurrent_update)
    with pytest.raises(ValueError, match="输入发生变化"):
        run("build", app)
    assert not app.graph_db_path.exists()


def test_corrupt_archive_and_active_state_detected(app):
    first = run("build", app)["build"]["version"]
    detail(app, year=2023)
    second = run("build", app)["build"]["version"]
    store = GraphStore(app)
    with store._connect("rw") as conn:
        conn.execute("UPDATE graph_snapshots SET payload='{}' WHERE version=?", (first,))
    with pytest.raises(ValueError, match="快照摘要"):
        run("rollback", app, version=first)
    with pytest.raises(ValueError, match="无可回放"):
        run("rollback", app, version="absent")
    assert run("verify", app)["build"]["version"] == second
    with store._connect("rw") as conn:
        conn.execute("UPDATE product_fields SET raw='null'")
    with pytest.raises(ValueError, match="落库摘要"):
        run("verify", app)
    run("rollback", app, version=second)
    assert run("verify", app)["build"]["version"] == second
    with store.read() as restored:
        assert selected(restored)["release_year"] == 2023


def test_silently_skipped_field_rolls_back(app):
    original = run("build", app)["build"]
    detail(app, year=2024)
    with GraphStore(app)._connect("rw") as conn:
        conn.execute("""CREATE TRIGGER ignore_fields BEFORE INSERT ON product_fields
                        BEGIN SELECT RAISE(IGNORE); END""")
    with pytest.raises(ValueError, match="product_fields"):
        run("build", app)
    assert run("verify", app)["build"] == original


def test_late_writer_cannot_overwrite_successful_build(app):
    original = run("build", app)["build"]
    store = GraphStore(app)
    with store.read() as view:
        previous = view.build
        payload = view.snapshot(original["version"])
    detail(app, year=2024)
    latest = run("build", app)["build"]
    with pytest.raises(ValueError, match="预检后"):
        store.publish(original["version"], [], [], snapshot=payload, expected_active=previous)
    assert run("verify", app)["build"] == latest


def test_cli_validation_exits_nonzero(app, capsys):
    path = terms.terms_path(app)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["terms"][0]["related"] = ["nowhere"]
    write(path, doc)
    args = ["--content-dir", str(app.content_dir), "--data-dir", str(app.data_dir)]
    assert kg_build.main(["check", *args]) == 1
    assert "nowhere" in capsys.readouterr().err
    assert kg_build.main(["rollback", *args]) == 1
    assert not app.graph_db_path.exists()
