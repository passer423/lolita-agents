# KG-004 图谱存储与恢复

[GraphStore](../app/agent/kg_store.py) 使用 `AppSettings.graph_db_path`，默认是 `DATA_DIR/knowledge/graph.db`。
本单只提供本地 Python 接口。线上术语图仍按请求在内存构建，问答、账号门禁和 `DATA_DIR/app.db` 均沿用原逻辑。

## KG-006 发布约定

正式整图由 [KG-006 离线构建器](kg-build.md) 统一管理。下面的低层接口样例适用于临时库及独立商品库。已存在整图快照的库拒绝不带回放材料的直接写入。

1. 启动或升级时调用一次 `store = GraphStore(app)` 和 `store.initialize()`。重复初始化安全。刚初始化的空库中，`view.build` 为 `None`。读写接口不会隐式建库。
2. 准备完整、有稳定顺序的 [KG-003 1.1](kg-schema.md) 实体与原始声明。保留每条声明的位置、引用、审核状态和 `legacy_related`。不要先用 `traversal_edges` 压缩来源。品牌用 `dress.load_brands(app)` 过滤，默认 JP。配置范围或 KG 版本与已发布构建不符时读取会报错，需按当前配置重新发布。
3. 调用 `store.publish(version, entities, edges, product_fields=...) -> Build`。三个集合均可为迭代器，商品字段默认为空。实体不能为空，允许零条边。调用方负责确认所有输入均已就绪，缺一批时应暂停发布。成功返回即已提交。发布是全量替换，缺席的旧节点、别名、边、字段和来源随之退出当前图。
4. `version` 是调用方分配的非空字符串。存储层按实体、声明的输入顺序对数据类字段元组的 UTF-8 JSON 计算 SHA-256。顺序影响多来源的首条展示。相同版本只接受相同摘要、品牌范围和 KG 版本，重放保留首次发布时间。内容或顺序有变时使用新版本号。为回滚保留原始输入和构建参数，包括来源路径的写法。

### 临时库样例

在仓库根目录运行，输出 `demo-1 ('term:a',) 1`。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from app.agent.kg import Edge, Entity, Evidence
from app.agent.kg_store import GraphStore
from app.config import AppSettings

base = Path("tests/.tmp")
base.mkdir(exist_ok=True)
with TemporaryDirectory(dir=base) as tmp:
    app = AppSettings(data_dir=Path(tmp), brand_scope="jp", _env_file=None)
    store = GraphStore(app)
    store.initialize()
    a = Entity("term", "a", "Alpha", Evidence("own_content", "demo[a]"), ("Ａ",))
    b = Entity("term", "b", "Beta", Evidence("own_content", "demo[b]"))
    links = [
        Edge(a.key, b.key, "类型", Evidence("own_content", f"demo[{i}]", "demo#0"))
        for i in (1, 2)
    ]
    build = store.publish("demo-1", [a, b], links)
    with store.read() as view:
        assert view.build == build
        assert view.entity("term:a") == a
        assert view.by_alias(" a ", kind="term") == (a.key,)
        assert view.origins(a.key) == (a.evidence,)
        assert view.declarations(b.key, "in") == tuple(links)
        assert view.edges(a.key, "out") == (links[0],)
        assert view.edges(b.key)[0].label == "属于"
        assert len(list(view.by_source("own_content", ref="demo#0"))) == 2
        print(view.build.version, view.by_alias("A"), len(view.edges(a.key)))
```

`read()` 上下文内可以连续查询同一个快照。方向取 `out` 或 `in`，默认出边。
`declarations` 按输入顺序返回每条原始声明，可追溯否决记录。
`edges` 用 KG-003 的规则派生反向关系、排除否决声明、优先使用显式关系并去重。
`entity` 返回的实体携带首条证据，`origins` 列出全部节点证据。
`by_source(source_kind, *, location=None, ref=None)` 逐条返回 `(实体键或原始 Edge, Evidence)`，须在上下文内消费。

仅接收 `own_content` 和 `third_party`。账号、聊天、关注、上游 UGC 与实时证据均不导入。
引用继续使用 KB 原引用或档案 slug 和原链接。图内位置、内部键及审核状态不能充当回答引文或提升来源效力。

## 表结构与事务

`PRAGMA user_version` 当前为 **4**，与 KG 契约版本和发布版本号分别管理。v1 建五张表及唯一索引，v2 补入边、别名与来源查询索引，v3 增加[商品字段](kg-lolibrary.md)，v4 增加整图回放材料。字段在边之后按输入顺序计入摘要。未传字段时原有摘要不变。

| 表 | 键与约束 |
|---|---|
| `entities` | 主键 `key` 取 `kg.entity_key(kind, id)`，原 ID 区分大小写。相同键的名称、地区和别名必须一致。 |
| `aliases` | 主键 `(entity_key, position)`，规范名在 -1，原别名从 0 起。用 `kg.alias_key` 归一后按 `(normalized, entity_key)` 查，歧义保留全部候选。 |
| `edges` | 唯一索引 `edges_out(source, label, target)`，反查 `edges_in(target, label, source)`。两个端点都引用实体。不同标签或方向分别存原始声明，反向浏览不产生新行。 |
| `evidence` | 每行以外键指向一个实体或一条边。按所属事实和 `(source_kind, location, ref, url)` 判重，缺失的可选字段也参与。同源的审核状态或旧关系标记冲突时整批报错。 |
| `builds` | 以 `version` 为主键，保留契约版本、品牌范围、输入摘要与首次发布时间（UTC）。部分唯一索引限制最多一个 `active=1`。只保存当前图的明细，历史构建保留元数据。 |
| `product_fields` | 主键 `evidence_id` 引用来源记录的字段证据，随证据级联删除。存字段名、JSON 原值与解析值、采用状态。`view.product_fields(key)` 按证据顺序读取，v1/v2 返回空元组。 |
| `graph_snapshots` | v4 新表，以 `version` 引用构建记录。整图清单、有序的回放材料和实际落库摘要与图数据一起提交。旧构建不会自动补出回放材料。 |

每次操作独立开关连接，均启用外键，锁等待上限 10 秒。初始化启用 WAL。发布使用 `BEGIN IMMEDIATE` 串行写入，从删除旧图、校验并插入全部节点与边，到切换生效标记均在一次事务内。迭代、校验、SQL 或提交失败时回滚。读连接以 `mode=ro` 打开，显式 `BEGIN` 后读取版本。写入中与提交前已打开的快照继续读旧图，提交后新开的快照读新图。及时关闭快照以免长时间阻止 WAL 回收。

## 恢复与回滚

- **写入中断或重启**。保留 `graph.db` 与同目录的 `-wal`、`-shm` 文件，重新运行 `initialize()`，读取 `view.build` 核对生效版本和摘要。SQLite 恢复到完整提交点。首次发布前或首次发布失败时仍为空库。
- **升级失败**。所有待执行的迁移逐句执行，DDL、数据和 `user_version` 同事务回滚。记录异常中的路径、目标版本和 SQLite 原因。v1–v3 仍能只读，修正迁移后重新初始化到 v4 才可发布。遇到更高版本时使用配套代码，禁止手改版本号绕过检查。
- **已发布内容需要撤回**。整图使用 [rollback](kg-build.md) 回放。独立库使用相同范围、契约和稳定顺序的旧输入重新调用 `publish(旧版本号, 旧实体, 旧声明, product_fields=旧字段)`，再开新快照核对版本和抽样来源。只修改 `active` 会使版本与图数据错配。
- **备份恢复**。升级或覆盖前可用 Python 的 SQLite `source.backup(target)` 备份到新的独立文件，以涵盖 WAL 中的已提交页。恢复时停止图谱读写，保留原库及边车文件，先在新的临时数据目录将备份恢复到 `knowledge/graph.db`。确认 `PRAGMA integrity_check` 返回 `ok`、`PRAGMA foreign_key_check` 无行，使用匹配代码复核构建和读样例。关闭全部连接后，将原图谱文件组隔离留存，再通过 SQLite 备份接口把验过的库恢复到原图谱位置并重新核对。全程保留 `app.db` 和其他运行数据原样。

[临时库测试与查询计划](../archive/kg-004/handoff.md) 记录复现命令和门禁结果。
