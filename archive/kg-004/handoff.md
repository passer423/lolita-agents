# KG-004 验收记录 · 2026-12-17

在 `main` 上核对 KG-003 提交 `3cd7ab5` 和现行内存契约 1.1。开工时远端为 `8d1f962`，本地已有 KG-001 提交 `da0e3c2` 及未跟踪的原测试目录。KG-004 沿用本地基线。线上检索和账号库没有接入图谱存储。

[存储与恢复说明](../../docs/kg-storage.md) 含表结构 v2、KG-006 的 `GraphStore.publish` 调用约定、读写样例、事务和回滚步骤。样例已在临时目录运行，输出 `demo-1 ('term:a',) 1`。

## 临时库验收

环境为 Windows、Python 3.13.12、SQLite 3.51.1。[12 项用例](../../tests/test_kg_store.py) 使用项目 `workdir` 临时目录和合成记录。

| 场景 | 实测 |
|---|---|
| 初建、重复发布与重开 | 空库初始化两次成功。重复批次后共 2 个实体、5 个名称或别名位置、1 条边、5 条证据（节点 3、关系 2）、1 条构建记录。新连接读回相同版本和证据。 |
| 查询语义 | 共享引用与歧义别名保留多键。多标签、反向、否决、旧关系优先级与 KG-003 一致。JP 拒绝范围外品牌及 all 构建。 |
| 外键与失败回滚 | 三种连接模式外键均开启。无效端点同时验证位置诊断和底层外键。输入迭代中断、同键属性冲突、同源审核冲突、版本复用冲突、空批次和版本生效处的 SQL 错误均保留旧图。 |
| 并发与恢复 | 写入首条边后，新连接只读到旧图。提交后旧快照保持原结果，新快照看见两条边。旧批次重放恢复旧图。SQLite 备份包含 WAL 已提交内容，恢复后的完整性及外键检查通过。 |
| 迁移 | v1 → v2 后接模拟 v3，在删边后触发 SQL 错误。表数据、索引和版本一并回滚。v1 仍可读，重新升级 v2 后可查旧数据。拒绝降级和读写未知高版本。 |
| 隔离 | 临时 `app.db` 内容逐字节不变，原账号的对话可读。未在正式数据目录生成图谱库。 |

运行 `python -m pytest tests/test_kg_store.py -s` 会打印读接口实际 SQL 的 `EXPLAIN QUERY PLAN`。本次两路计划如下。

```text
out | SEARCH e USING COVERING INDEX edges_out (source=?) | SEARCH p USING INDEX evidence_edge (edge_id=?) | USE TEMP B-TREE FOR ORDER BY
in | SEARCH e USING COVERING INDEX edges_in (target=?) | SEARCH p USING INDEX evidence_edge (edge_id=?) | USE TEMP B-TREE FOR ORDER BY
```

两路按端点查索引，再按边 ID 查证据。临时 B 树用于按声明输入顺序排序。

## 提交前检查

| 命令 | 最终结果 |
|---|---|
| `python -m pytest tests/test_kg_store.py -s` | 12 通过 |
| `python -m pytest` | 734 通过，2 条依赖警告（Starlette 的 httpx 和 jieba 的 pkg_resources） |
| `python -m ruff check app/config.py app/agent/kg_store.py tests/test_kg_store.py` | 通过 |
| `python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75` | 12 条，跳过 0，baseline 的 recall@1、cite@1 均为 0.917 |
| `python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90` | 13 条，跳过 0，recall@1、definition@1 均为 1.000 |

两个门禁均加载 BAAI/bge-small-zh-v1.5，模型加载器提示 `embeddings.position_ids` 为 UNEXPECTED。结果未降级。最终报告在本机 `eval/reports/20261217-013643/` 和 `eval/reports/20261217-013734/`。未提交数据库、索引及原始评测报告。线上切换和正式图谱导入未执行。
