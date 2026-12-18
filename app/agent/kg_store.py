"""KG-004 独立图谱库。启动时显式 initialize，整批 publish，按 read() 固定读快照。"""

from __future__ import annotations

import hashlib
import heapq
import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass, replace
from operator import itemgetter
from typing import Literal

from app.agent import kg
from app.agent.dress import scope_regions
from app.config import AppSettings, settings

# 每个元组是一次升级。逐句 execute，避免 executescript 在 DDL 前隐式提交。
_MIGRATIONS = (
    (
        """CREATE TABLE builds (
            version TEXT NOT NULL PRIMARY KEY,
            kg_version TEXT NOT NULL, scope TEXT NOT NULL, digest TEXT NOT NULL,
            published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            active INTEGER NOT NULL CHECK (active IN (0, 1))
        )""",
        "CREATE UNIQUE INDEX one_active_build ON builds(active) WHERE active = 1",
        """CREATE TABLE entities (
            key TEXT NOT NULL PRIMARY KEY, name TEXT, region TEXT
        )""",
        """CREATE TABLE aliases (
            entity_key TEXT NOT NULL REFERENCES entities(key) ON DELETE CASCADE,
            position INTEGER NOT NULL, spelling TEXT NOT NULL, normalized TEXT NOT NULL,
            PRIMARY KEY (entity_key, position)
        )""",
        """CREATE TABLE edges (
            id INTEGER PRIMARY KEY,
            source TEXT NOT NULL REFERENCES entities(key),
            label TEXT NOT NULL,
            target TEXT NOT NULL REFERENCES entities(key),
            CHECK (source <> target)
        )""",
        "CREATE UNIQUE INDEX edges_out ON edges(source, label, target)",
        """CREATE TABLE evidence (
            id INTEGER PRIMARY KEY,
            entity_key TEXT REFERENCES entities(key) ON DELETE CASCADE,
            edge_id INTEGER REFERENCES edges(id) ON DELETE CASCADE,
            source_kind TEXT NOT NULL CHECK (source_kind IN ('own_content', 'third_party')),
            location TEXT NOT NULL CHECK (length(trim(location)) > 0),
            ref TEXT, url TEXT,
            review TEXT NOT NULL CHECK (review IN ('unreviewed', 'approved', 'rejected')),
            legacy_related INTEGER NOT NULL CHECK (legacy_related IN (0, 1)),
            CHECK ((entity_key IS NULL) <> (edge_id IS NULL))
        )""",
        # 缺失的 ref/url 也要参与判重。整数 0 与 TEXT 列中任何实际字符串均不同。
        """CREATE UNIQUE INDEX evidence_entity ON evidence(
            entity_key, source_kind, location, ifnull(ref, 0), ifnull(url, 0)
        ) WHERE entity_key IS NOT NULL""",
        """CREATE UNIQUE INDEX evidence_edge ON evidence(
            edge_id, source_kind, location, ifnull(ref, 0), ifnull(url, 0)
        ) WHERE edge_id IS NOT NULL""",
    ),
    (
        "CREATE INDEX edges_in ON edges(target, label, source)",
        "CREATE INDEX aliases_lookup ON aliases(normalized, entity_key)",
        "CREATE INDEX evidence_origin ON evidence(source_kind, location)",
        "CREATE INDEX evidence_ref ON evidence(source_kind, ref)",
    ),
    (
        """CREATE TABLE product_fields (
            evidence_id INTEGER PRIMARY KEY REFERENCES evidence(id) ON DELETE CASCADE,
            name TEXT NOT NULL, raw TEXT NOT NULL, parsed TEXT NOT NULL, status TEXT NOT NULL
        )""",
    ),
    (
        """CREATE TABLE graph_snapshots (
            version TEXT PRIMARY KEY NOT NULL REFERENCES builds(version),
            payload TEXT NOT NULL, state_digest TEXT NOT NULL
        )""",
    ),
)
DB_VERSION = len(_MIGRATIONS)
# 旧库仍可读节点和边。v3 新增的商品字段在旧快照中为空。
MIN_READ_VERSION = 1

Direction = Literal["out", "in"]
# 同一条 SQL 也供 EXPLAIN QUERY PLAN 验证。方向仅选择固定列名。
_RELATIONS = {
    direction: f"""SELECT e.source, e.label, e.target, p.*
                   FROM edges e JOIN evidence p ON p.edge_id = e.id
                   WHERE e.{column} = ? ORDER BY p.id"""
    for direction, column in (("out", "source"), ("in", "target"))
}


@dataclass(frozen=True)
class Build:
    version: str
    kg_version: str
    scope: str
    digest: str
    published_at: str


@dataclass(frozen=True)
class ProductField:
    """一条档案字段观察。仅 selected 参与取值，其余供回查。"""

    name: str
    raw: object
    parsed: object
    status: str
    evidence: kg.Evidence


def _encode(row: kg.Entity | kg.Edge | ProductField) -> bytes:
    return json.dumps(astuple(row), ensure_ascii=False).encode()


def input_digest(rows: Iterable[kg.Entity | kg.Edge | ProductField]) -> str:
    """与 publish 相同的有序输入摘要，供离线预检和版本校验使用。"""
    digest = hashlib.sha256()
    for row in rows:
        digest.update(_encode(row))
    return digest.hexdigest()


def _active(conn: sqlite3.Connection) -> Build | None:
    row = conn.execute(
        "SELECT version, kg_version, scope, digest, published_at FROM builds WHERE active = 1"
    ).fetchone()
    return Build(*row) if row else None


def _state_digest(conn: sqlite3.Connection) -> str:
    """校验实际落库内容（含派生索引值），不把历史条数、页布局或 WAL 写入摘要。"""
    digest = hashlib.sha256()
    for table, order in (
        ("entities", "key"), ("aliases", "entity_key, position"), ("edges", "id"),
        ("evidence", "id"), ("product_fields", "evidence_id"),
    ):
        digest.update(table.encode())
        for row in conn.execute(f"SELECT * FROM {table} ORDER BY {order}"):
            digest.update(json.dumps(tuple(row), ensure_ascii=False).encode())
    return digest.hexdigest()


def _check_manifest(conn: sqlite3.Connection, build: Build, payload: str) -> None:
    """生效事务内核对清单，防止部分明细或证据未落库却被标成完整版本。"""
    manifest = json.loads(payload)["manifest"]
    if (manifest["kg_version"], manifest["scope"], manifest["digest"]) != (
        build.kg_version, build.scope, build.digest
    ):
        raise ValueError("构建清单与实际写入的版本不一致")
    expected = {
        "entities": manifest["entities"],
        "edges": manifest["edges"],
        "evidence": manifest["evidence"]["total"],
        "product_fields": manifest["evidence"]["fields"],
    }
    for table, count in expected.items():
        if conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != count:
            raise ValueError(f"{table} 实际条数与清单不一致")


def _origin(row: sqlite3.Row) -> kg.Evidence:
    return kg.Evidence(row["source_kind"], row["location"], row["ref"], row["url"], row["review"])


def _declaration(row: sqlite3.Row) -> kg.Edge:
    return kg.Edge(row["source"], row["target"], row["label"], _origin(row), bool(row["legacy_related"]))


class GraphReader:
    """有效期为一次 read()。原始声明可审计，浏览关系按 KG-003 过滤和派生。"""

    def __init__(self, conn: sqlite3.Connection, build: Build | None):
        self._conn = conn
        self.build = build

    def versions(self) -> tuple[str, ...]:
        """只列出有完整回放材料的版本。"""
        if self._conn.execute("PRAGMA user_version").fetchone()[0] < 4:
            return ()
        return tuple(r[0] for r in self._conn.execute("SELECT version FROM graph_snapshots ORDER BY rowid"))

    def snapshot(self, version: str, *, verify_active: bool = False) -> str:
        if self._conn.execute("PRAGMA user_version").fetchone()[0] < 4:
            raise ValueError("旧库没有回放材料，请先备份并核对原始输入")
        row = self._conn.execute(
            "SELECT payload, state_digest FROM graph_snapshots WHERE version=?", (version,)
        ).fetchone()
        if not row:
            raise ValueError(f"无可回放的快照 {version}")
        if verify_active:
            if self.build is None or self.build.version != version:
                raise ValueError(f"当前生效版本不是 {version}")
            if self._conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("SQLite 完整性校验失败")
            if self._conn.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("图谱存在悬空外键")
            if _state_digest(self._conn) != row["state_digest"]:
                raise ValueError("当前图谱落库摘要不符")
        return row["payload"]

    def entity(self, key: str) -> kg.Entity | None:
        """按完整内部键还原节点。多来源时 Entity 带首条来源，全部来源见 origins。"""
        row = self._conn.execute(
            """SELECT n.name, n.region, p.* FROM entities n JOIN evidence p ON p.entity_key = n.key
               WHERE n.key = ? ORDER BY p.id LIMIT 1""",
            (key,),
        ).fetchone()
        if not row:
            return None
        aliases = self._conn.execute(
            "SELECT spelling FROM aliases WHERE entity_key = ? AND position >= 0 ORDER BY position", (key,)
        )
        kind, _, raw_id = key.partition(":")
        return kg.Entity(kind, raw_id, row["name"], _origin(row), tuple(a[0] for a in aliases), row["region"])

    def origins(self, key: str) -> tuple[kg.Evidence, ...]:
        rows = self._conn.execute("SELECT * FROM evidence WHERE entity_key = ? ORDER BY id", (key,))
        return tuple(map(_origin, rows))

    def product_fields(self, key: str) -> tuple[ProductField, ...]:
        if self._conn.execute("PRAGMA user_version").fetchone()[0] < 3:
            return ()
        rows = self._conn.execute(
            """SELECT f.*, p.* FROM evidence p JOIN product_fields f ON f.evidence_id = p.id
               WHERE p.entity_key = ? ORDER BY p.id""", (key,)
        )
        return tuple(
            ProductField(r["name"], json.loads(r["raw"]), json.loads(r["parsed"]), r["status"], _origin(r))
            for r in rows
        )

    def by_alias(self, text: str, kind: kg.EntityKind | None = None) -> tuple[str, ...]:
        normalized = kg.alias_key(text)
        if not normalized:
            return ()
        rows = self._conn.execute(
            "SELECT DISTINCT entity_key FROM aliases WHERE normalized = ? ORDER BY entity_key",
            (normalized,),
        )
        return tuple(key for (key,) in rows if kind is None or key.startswith(f"{kind}:"))

    def declarations(self, key: str, direction: Direction = "out") -> tuple[kg.Edge, ...]:
        """按原始方向查，每条证据返回一个声明，包括否决记录。"""
        if direction not in _RELATIONS:
            raise ValueError(f"未知关系方向 {direction!r}")
        return tuple(map(_declaration, self._conn.execute(_RELATIONS[direction], (key,))))

    def edges(self, key: str, direction: Direction = "out") -> tuple[kg.Edge, ...]:
        """按浏览方向查。两端的声明共同决定反向标签和旧 related 是否可用。"""
        if direction not in _RELATIONS:
            raise ValueError(f"未知关系方向 {direction!r}")
        # 证据 ID 遵循输入顺序，合并出入两路后再取首证，避免查询起点改变首证。
        results = (self._conn.execute(sql, (key,)) for sql in _RELATIONS.values())
        rows = heapq.merge(*results, key=itemgetter("id"))
        edges = kg.traversal_edges(map(_declaration, rows))
        return tuple(e for e in edges if (e.source if direction == "out" else e.target) == key)

    def by_source(
        self, source_kind: kg.SourceKind, *, location: str | None = None, ref: str | None = None
    ) -> Iterator[tuple[str | kg.Edge, kg.Evidence]]:
        """按来源反查节点键或原始声明，保留共享同一引用的所有记录。"""
        sql = """SELECT p.*, e.source, e.label, e.target FROM evidence p
                 LEFT JOIN edges e ON e.id = p.edge_id WHERE p.source_kind = ?"""
        params: list[str] = [source_kind]
        if location is not None:
            sql += " AND p.location = ?"
            params.append(location)
        if ref is not None:
            sql += " AND p.ref = ?"
            params.append(ref)
        for row in self._conn.execute(sql + " ORDER BY p.id", params):
            if row["entity_key"] is not None:
                yield row["entity_key"], _origin(row)
            else:
                edge = _declaration(row)
                yield edge, edge.evidence


def _add_origin(
    conn: sqlite3.Connection,
    evidence: kg.Evidence,
    *,
    key: str | None = None,
    edge_id: int | None = None,
    legacy: bool = False,
) -> int:
    values = (key, edge_id, evidence.source_kind, evidence.location, evidence.ref, evidence.url)
    inserted = conn.execute(
        """INSERT INTO evidence(entity_key, edge_id, source_kind, location, ref, url, review, legacy_related)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
        (*values, evidence.review, legacy),
    )
    if not inserted.rowcount:
        previous = conn.execute(
            """SELECT review, legacy_related, id FROM evidence WHERE entity_key IS ? AND edge_id IS ?
               AND source_kind = ? AND location = ? AND ref IS ? AND url IS ?""",
            values,
        ).fetchone()
        if previous[:2] != (evidence.review, legacy):
            raise ValueError(f"{evidence.location}: 同一来源的审核状态或 related 标记冲突")
        return previous["id"]
    return inserted.lastrowid


def _add_entity(conn: sqlite3.Connection, node: kg.Entity, seen: dict[str, kg.Entity]) -> None:
    key = node.key
    if key in seen:
        if replace(node, evidence=seen[key].evidence) != seen[key]:
            raise ValueError(f"{node.evidence.location}: 实体属性冲突 {key}")
    else:
        conn.execute(
            "INSERT INTO entities(key, name, region) VALUES (?, ?, ?)", (key, node.name, node.region)
        )
        # -1 是可检索的规范名。别名保留原始拼写和顺序，查候选时才合并同键。
        conn.executemany(
            "INSERT INTO aliases(entity_key, position, spelling, normalized) VALUES (?, ?, ?, ?)",
            (
                (key, i, text, kg.alias_key(text))
                for i, text in enumerate((node.name, *node.aliases), -1)
                if text is not None
            ),
        )
        seen[key] = node
    _add_origin(conn, node.evidence, key=key)


def _add_edge(conn: sqlite3.Connection, edge: kg.Edge) -> None:
    triple = (edge.source, edge.label, edge.target)
    cursor = conn.execute(
        "INSERT INTO edges(source, label, target) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", triple
    )
    edge_id = cursor.lastrowid
    if not cursor.rowcount:
        edge_id = conn.execute(
            "SELECT id FROM edges WHERE source = ? AND label = ? AND target = ?", triple
        ).fetchone()[0]
    _add_origin(conn, edge.evidence, edge_id=edge_id, legacy=edge.legacy_related)


class GraphStore:
    def __init__(self, app: AppSettings = settings):
        self.path = app.graph_db_path
        self.regions = scope_regions(app)
        self.scope = ",".join(sorted(self.regions)) if self.regions is not None else "*"

    @contextmanager
    def _connect(self, mode: Literal["ro", "rw", "rwc"]) -> Iterator[sqlite3.Connection]:
        uri = f"{self.path.resolve().as_uri()}?mode={mode}"
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            if mode == "rwc" and conn.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
                raise RuntimeError(f"{self.path}: 无法启用 WAL")
            conn.execute("BEGIN" if mode == "ro" else "BEGIN IMMEDIATE")
            if mode != "rwc":
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                minimum = MIN_READ_VERSION if mode == "ro" else DB_VERSION
                if not minimum <= version <= DB_VERSION:
                    raise RuntimeError(f"{self.path}: 图谱库版本 {version}，需要 {DB_VERSION}")
            yield conn

    def initialize(self) -> None:
        """仅在启动或升级时调用。一次事务包含全部升级和 user_version。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect("rwc") as conn:
            current = conn.execute("PRAGMA user_version").fetchone()[0]
            if not 0 <= current <= DB_VERSION:
                raise RuntimeError(f"{self.path}: 不支持图谱库版本 {current}，当前支持到 {DB_VERSION}")
            if current == 0 and conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise RuntimeError(f"{self.path}: 非空且无图谱库版本，拒绝初始化")
            for version in range(current + 1, DB_VERSION + 1):
                try:
                    for statement in _MIGRATIONS[version - 1]:
                        conn.execute(statement)
                    conn.execute(f"PRAGMA user_version = {version}")
                except sqlite3.Error as exc:
                    raise RuntimeError(f"{self.path}: 图谱库升级到 v{version} 失败: {exc}") from exc

    @contextmanager
    def read(self) -> Iterator[GraphReader]:
        with self._connect("ro") as conn:
            build = _active(conn)
            if build and (build.scope != self.scope or build.kg_version != kg.SCHEMA_VERSION):
                raise RuntimeError(f"构建 {build.version} 的品牌范围或 KG 版本不符，需重新发布")
            yield GraphReader(conn, build)

    def publish(
        self, version: str, entities: Iterable[kg.Entity], edges: Iterable[kg.Edge],
        *, product_fields: Iterable[ProductField] = (), snapshot: str | None = None,
        expected_active: Build | None = None,
    ) -> Build:
        """KG-006 的完整快照发布入口。同版本只允许重放相同的有序输入。"""
        if not isinstance(version, str) or not version or version != version.strip():
            raise ValueError("构建版本不能为空或带首尾空白")
        with self._connect("rw") as conn:
            if snapshot is not None:
                if _active(conn) != expected_active:
                    raise ValueError("预检后生效版本已变化，请重新核对")
            elif DB_VERSION >= 4 and conn.execute("SELECT 1 FROM graph_snapshots LIMIT 1").fetchone():
                raise ValueError("已由整图构建器管理，禁止无快照覆盖")
            conn.execute("DELETE FROM edges")
            conn.execute("DELETE FROM entities")
            seen = {}
            digest = hashlib.sha256()
            for node in entities:
                if node.kind == "brand" and self.regions is not None and node.region not in self.regions:
                    raise ValueError(f"{node.evidence.location}: {node.key} 超出品牌范围 {self.scope}")
                _add_entity(conn, node, seen)
                digest.update(_encode(node))
            if not seen:
                raise ValueError(f"构建 {version}: 不允许发布空图谱")
            for edge in edges:
                kg.validate_edge(edge, seen.keys())
                _add_edge(conn, edge)
                digest.update(_encode(edge))

            selected = set()
            for field in product_fields:
                source = field.evidence
                key = kg.entity_key("lolibrary", source.ref)
                if source.source_kind != "third_party" or key not in seen:
                    raise ValueError(f"{source.location}: 缺少对应的第三方档案 {key}")
                if field.status == "selected":
                    if (key, field.name) in selected or source.review == "rejected" or field.parsed is None:
                        raise ValueError(f"{source.location}: 重复或无效的商品字段 {field.name}")
                    selected.add((key, field.name))
                origin = _add_origin(conn, source, key=key)
                conn.execute(
                    "INSERT INTO product_fields(evidence_id, name, raw, parsed, status) VALUES (?, ?, ?, ?, ?)",
                    (origin, field.name, json.dumps(field.raw), json.dumps(field.parsed), field.status),
                )
                digest.update(_encode(field))

            identity = (kg.SCHEMA_VERSION, self.scope, digest.hexdigest())
            previous = conn.execute(
                "SELECT kg_version, scope, digest FROM builds WHERE version = ?", (version,)
            ).fetchone()
            if previous and tuple(previous) != identity:
                raise ValueError(f"构建 {version}: 已发布版本的内容、品牌范围或 KG 版本不一致")
            conn.execute("UPDATE builds SET active = 0 WHERE active = 1")
            conn.execute(
                """INSERT INTO builds(version, kg_version, scope, digest, active) VALUES (?, ?, ?, ?, 1)
                   ON CONFLICT(version) DO UPDATE SET active = 1""",
                (version, *identity),
            )
            build = _active(conn)
            if build is None:
                raise RuntimeError(f"构建 {version} 未生效")
            if snapshot is not None:
                _check_manifest(conn, build, snapshot)
                state = _state_digest(conn)
                if previous:
                    saved = conn.execute(
                        "SELECT payload, state_digest FROM graph_snapshots WHERE version=?", (version,)
                    ).fetchone()
                    if not saved or tuple(saved) != (snapshot, state):
                        raise ValueError(f"历史快照或重放结果不一致 {version}")
                else:
                    conn.execute("INSERT INTO graph_snapshots VALUES (?, ?, ?)", (version, snapshot, state))
            return build
