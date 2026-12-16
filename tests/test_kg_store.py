"""KG-004。只写临时 DATA_DIR，所有图数据均为合成样例。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest

from app import db
from app.agent import kg, kg_store
from app.agent.kg_store import GraphStore
from app.config import AppSettings

A = kg.Entity("term", "a", "Alpha", kg.Evidence("own_content", "terms[a]", "shared#0"), ("Same", "Ａ"))
B = kg.Entity("term", "b", "Beta", kg.Evidence("own_content", "terms[b]", "shared#0"), ("ＳＡＭＥ",))
LINK = kg.Edge(A.key, B.key, "类型", kg.Evidence("own_content", "terms[a].relations[b]"))
OTHER = kg.Evidence("third_party", "demo[1]", "demo", "https://example.org/demo", "approved")


@pytest.fixture()
def app(workdir):
    return AppSettings(data_dir=workdir / "临时 #1", brand_scope="jp", _env_file=None)


@pytest.fixture()
def store(app):
    graph = GraphStore(app)
    graph.initialize()
    return graph


def test_init_twice_read_never_creates_and_account_db_is_separate(app):
    db.init_db(app.db_path)
    account = db.create_account(app.db_path, "test", "dummy")["id"]
    thread = db.create_thread(app.db_path, account)["id"]
    db.add_thread_exchange(app.db_path, account, thread, "question", "answer")
    before = app.db_path.read_bytes()

    store = GraphStore(app)
    assert store.path == app.data_dir / "knowledge" / "graph.db"
    with pytest.raises(sqlite3.OperationalError), store.read():
        pytest.fail("读取不应创建数据库")
    assert not store.path.exists()
    store.initialize()
    store.initialize()
    with store.read() as reader:
        assert reader.build is None
        assert reader.entity(A.key) is None and not reader.edges(A.key)
    store.publish("first", [A], [])
    assert app.db_path.read_bytes() == before
    assert [m["content"] for m in db.thread_messages(app.db_path, account, thread)] == ["question", "answer"]


def test_replay_and_reopen_deduplicate_each_fact_and_keep_origins(app, store):
    second = replace(LINK, evidence=OTHER)
    nodes = [A, A, replace(A, evidence=OTHER), B]
    edges = [LINK, LINK, second, second]
    first = store.publish("first", nodes, edges)
    assert first.kg_version == kg.SCHEMA_VERSION
    assert store.publish("first", iter(nodes), iter(edges)) == first
    with store._connect("ro") as conn:
        counts = {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("entities", "aliases", "edges", "evidence", "builds")
        }
        assert counts == {"entities": 2, "aliases": 5, "edges": 1, "evidence": 5, "builds": 1}
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()

    with GraphStore(app).read() as reader:
        assert reader.build == first
        assert reader.entity(A.key) == A and reader.entity(B.key) == B
        assert reader.origins(A.key) == (A.evidence, OTHER)
        assert reader.by_alias(" same ") == (A.key, B.key)
        assert reader.by_alias("ＡＬＰＨＡ") == (A.key,)
        assert reader.by_alias("same", "brand") == ()
        assert reader.declarations(A.key) == reader.declarations(B.key, "in") == (LINK, second)
        assert reader.edges(A.key) == reader.edges(B.key, "in") == (LINK,)
        assert list(reader.by_source("own_content", ref="shared#0")) == [
            (A.key, A.evidence),
            (B.key, B.evidence),
        ]
        assert list(reader.by_source("third_party", location="demo[1]")) == [(A.key, OTHER), (second, OTHER)]
        assert not list(reader.by_source("own_content", location="demo[1]"))


def test_browsing_preserves_kg003_order_inverses_review_and_legacy_priority(store):
    reverse = kg.Edge(B.key, A.key, "属于", OTHER)
    rejected = kg.Edge(A.key, B.key, "对比", replace(OTHER, review="rejected"))
    legacy = kg.Edge(B.key, A.key, "相关", B.evidence, legacy_related=True)
    declarations = [legacy, reverse, rejected, LINK, replace(LINK, label="参见"), replace(LINK, label="搭配")]
    store.publish("relations", [A, B], declarations)
    expected = list(kg.traversal_edges(declarations))
    with store.read() as reader:
        assert rejected in reader.declarations(B.key, "in")
        assert legacy in reader.declarations(B.key)
        for key in (A.key, B.key):
            assert reader.edges(key) == tuple(e for e in expected if e.source == key)
            assert reader.edges(key, "in") == tuple(e for e in expected if e.target == key)
        with pytest.raises(ValueError, match="方向"):
            reader.edges(A.key, "sideways")


def test_brands_and_records_follow_configured_scope(app, store):
    brand = kg.Entity("brand", "a", "Alpha", A.evidence, region="CN")
    item = kg.lolibrary_entity({"slug": "a", "url": "https://example.org/item"})
    link = kg.Edge(item.key, brand.key, "记录品牌", item.evidence)
    with pytest.raises(ValueError, match="brand:a.*品牌范围"):
        store.publish("blocked", [brand], [])
    wide = GraphStore(app.model_copy(update={"brand_scope": "all"}))
    wide.publish("all", [A, brand, item], [link])
    with wide.read() as reader:
        assert reader.entity(item.key) == item and reader.entity(brand.key) == brand
        assert reader.by_alias("alpha") == (brand.key, A.key)
        assert reader.by_alias("alpha", "brand") == (brand.key,)
        assert reader.edges(brand.key, "in") == (link,)
        assert not reader.edges(brand.key)
    with pytest.raises(RuntimeError, match="品牌范围"), store.read():
        pytest.fail("不能在 jp 范围读 all 的图")


def test_interrupted_import_and_bad_references_preserve_version_and_data(store):
    previous = store.publish("good", [B], [])

    def interrupted():
        yield LINK
        raise OSError("synthetic import failure")

    with pytest.raises(OSError, match="synthetic import failure"):
        store.publish("interrupted", [A, B], interrupted())
    with pytest.raises(ValueError, match=r"terms\[a\].relations\[b\].*未知目标.*term:b"):
        store.publish("invalid", [A], [LINK])
    with pytest.raises(ValueError, match="实体属性冲突"):
        store.publish("conflict", [A, replace(A, name="Changed")], [])
    with pytest.raises(ValueError, match="审核状态"):
        store.publish(
            "review", [A, B], [LINK, replace(LINK, evidence=replace(LINK.evidence, review="rejected"))]
        )
    with pytest.raises(ValueError, match="已发布版本"):
        store.publish("good", [A], [])
    with pytest.raises(ValueError, match="空图谱"):
        store.publish("empty", [], [])
    with store.read() as reader:
        assert reader.build == previous
        assert reader.entity(B.key) == B and not reader.entity(A.key)
        assert reader.by_alias("same") == (B.key,) and not reader.edges(B.key)
    with store._connect("ro") as conn:
        assert conn.execute("SELECT count(*) FROM builds").fetchone()[0] == 1


def test_reader_during_publish_and_earlier_snapshot_see_no_partial_graph(app, store):
    old = store.publish("old", [B], [])

    def incoming():
        yield LINK
        # 第一条边已写入未提交事务，在另一连接中查。
        with GraphStore(app).read() as concurrent:
            assert concurrent.build == old
            assert concurrent.entity(A.key) is None
            assert concurrent.entity(B.key) == B and not concurrent.edges(B.key)
        yield replace(LINK, label="参见")

    with store.read() as snapshot, ThreadPoolExecutor(max_workers=1) as pool:
        new = pool.submit(store.publish, "new", [A, B], incoming()).result(timeout=15)
        assert snapshot.build == old and snapshot.entity(A.key) is None
        with store.read() as fresh:
            assert fresh.build == new and fresh.entity(A.key) == A
            assert [e.label for e in fresh.edges(A.key)] == ["类型", "参见"]

    assert store.publish("old", [B], []) == old
    with GraphStore(app).read() as recovered:
        assert recovered.build == old and not recovered.entity(A.key)
        assert not recovered.declarations(B.key, "in")
        assert recovered.by_alias("alpha") == ()


def test_failure_at_activation_rolls_back_replacement_and_active_flag(store):
    old = store.publish("old", [A, B], [LINK])
    with store._connect("rw") as conn:
        conn.execute(
            """CREATE TRIGGER fail_activation BEFORE INSERT ON builds
               BEGIN SELECT RAISE(ABORT, 'activation failed'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="activation failed"):
        store.publish("new", [B], [])
    with store.read() as reader:
        assert reader.build == old
        assert reader.entity(A.key) == A and reader.edges(A.key) == (LINK,)


def test_foreign_keys_enforced_even_below_python_validation(store):
    for mode in ("ro", "rw", "rwc"):
        with store._connect(mode) as conn:
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    with store._connect("rw") as conn, pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("INSERT INTO edges(source, label, target) VALUES ('term:a', '参见', 'term:b')")


def test_failed_upgrade_rolls_back_ddl_rows_and_version_then_can_upgrade(app, monkeypatch):
    store = GraphStore(app)
    with monkeypatch.context() as older:
        older.setattr(kg_store, "DB_VERSION", 1)
        store.initialize()
        old = store.publish("v1-data", [A, B], [LINK])

    with monkeypatch.context() as broken:
        next_version = kg_store.DB_VERSION + 1
        broken.setattr(kg_store, "DB_VERSION", next_version)
        broken.setattr(kg_store, "_MIGRATIONS", (*kg_store._MIGRATIONS, ("DELETE FROM edges", "INVALID SQL")))
        with pytest.raises(RuntimeError, match=f"升级到 v{next_version} 失败") as failure:
            store.initialize()
        assert isinstance(failure.value.__cause__, sqlite3.OperationalError)

    with store._connect("ro") as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'edges_in'").fetchone()
        assert conn.execute("SELECT count(*) FROM edges").fetchone()[0] == 1
    with store.read() as reader:
        assert reader.build == old and reader.edges(A.key) == (LINK,)
        assert reader.product_fields("lolibrary:absent") == ()
    with pytest.raises(RuntimeError, match="版本 1"):
        store.publish("too-early", [A], [])

    store.initialize()
    with store.read() as reader:
        assert reader.build == old and reader.edges(A.key) == (LINK,)


def test_newer_database_is_never_downgraded(store):
    with store._connect("rw") as conn:
        conn.execute("PRAGMA user_version = 999")
    with pytest.raises(RuntimeError, match="999"):
        store.initialize()
    with pytest.raises(RuntimeError, match="999"):
        store.publish("overwrite", [A], [])
    with pytest.raises(RuntimeError, match="999"), store.read():
        pytest.fail("不能读取高版本库")
    with closing(sqlite3.connect(store.path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 999


def test_sqlite_backup_restores_committed_wal_snapshot_in_a_fresh_directory(app, store):
    old = store.publish("old", [A], [])
    restored = GraphStore(app.model_copy(update={"data_dir": app.data_dir / "restore"}))
    restored.path.parent.mkdir(parents=True)
    # 旧读事务使新提交还留在 WAL。备份须含新提交。
    with store.read() as pinned:
        current = store.publish("current", [A, B], [LINK])
        assert pinned.build == old
        with store._connect("ro") as source, closing(sqlite3.connect(restored.path)) as target:
            target.execute("PRAGMA foreign_keys = ON")
            source.backup(target)
            assert target.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not target.execute("PRAGMA foreign_key_check").fetchall()

    restored.initialize()
    with restored.read() as reader:
        assert reader.build == current
        assert reader.entity(B.key) == B and reader.edges(A.key) == (LINK,)


def test_direction_query_plans_use_both_indexes(store):
    store.publish("plans", [A, B], [LINK])
    with store._connect("ro") as conn:
        for direction, key in (("out", A.key), ("in", B.key)):
            rows = conn.execute("EXPLAIN QUERY PLAN " + kg_store._RELATIONS[direction], (key,))
            plan = [row["detail"] for row in rows]
            print(direction, *plan, sep=" | ")
            assert any("SEARCH" in detail and f"edges_{direction}" in detail for detail in plan)
