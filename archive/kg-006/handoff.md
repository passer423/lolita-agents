# KG-006 整图构建验收与交接

本机首发以 main 上的 KG-003 `3cd7ab5`、KG-002 `8d1f962`、KG-001 `da0e3c2`、KG-004 `97c6020`、KG-005 `0fd3a2f` 为基础。使用 Windows、Python 3.13.12、SQLite 3.51.1。命令和恢复步骤见[构建说明](../../docs/kg-build.md)。只发布了本机离线图，未改问答和图谱页面的在线数据源。

## KG-009 可复核的基线

- 版本号为 `kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0`。
- GraphStore 有序输入 SHA-256 为 `2161fa5a158a1e93b968ab5d40f74ee10464764bfcd82f701082ad14fe39a61e`。
- 实际表内容 SHA-256 为 `764f9caafd44a9841428c1af4aa92e8c3c54faf4562a1319ce831a9d42e67b6d`。
- 契约 1.1，整图格式 1，SQLite 结构 v4，品牌范围 JP。冻结评测前用 `python -m app.agent.kg_build verify --version` 加完整版本号核对。比较当前文件时再运行 `check`，快照与文件是两个独立基线。

同一快照的单次命令内部计时如下，未计 Python 启动和模块导入时间，不能当作多次压测分位数。

| 操作 | 毫秒 | 结果 |
|---|---:|---|
| check | 123.5 | 未创建图谱库，输出完整候选清单 |
| build --version | 701.1 | 整批写入并回读，新增 697 个节点、1,190 条关系、7,392 条字段 |
| 重复 build --version | 307.2 | unchanged=true，实体、关系、字段增删改均为 0，只有一条构建记录和一份回放材料 |
| verify --version | 176.9 | SQLite 完整性 ok，外键异常 0，输入及落库摘要一致 |

## 实际落库

商品目录与详情各 624 个唯一键，交集 624。JP 范围成功 528，排除 96，隔离 0。共 697 个节点，按类为术语 100、风格 8、面料 9、主题 8、设计元素 9、商品来源 528、品牌 11、品类 24。名称及别名位置共 1,206 条。JSK 与 OP 仍为两个实体，共享 term-jsk-op#0。

| 原始关系 | 条数 | 原始关系 | 条数 |
|---|---:|---|---:|
| 记录品牌 | 528 | 记录品类 | 528 |
| 对比 | 52 | 相关 | 38 |
| 易混淆 | 19 | 搭配 | 7 |
| 参见 | 7 | 指代设计元素 | 7 |
| 类型 | 3 | 属于 | 1 |

原始边合计 1,190 条，不含浏览时派生的反向边。证据合计 9,279 条，按归属分为实体 697、关系 1,190、商品字段 7,392。按来源分为自有 303、第三方 8,976。字段中采用 3,323、同值确认 1,452、空值 2,602、冲突 15。冲突均为货号，保留两侧原文，依 KG-005 采用目录值。空值和冲突证据不能当作已确认属性。

独立复核使用 prepare 再次生成预期数据，遍历所有节点，通过同一个 `store.read()` 快照逐一比较 entity、declarations、product_fields 与 origins，差异为 0。数据文件、数据库、回放材料和逐项原文留在本机，未提交。

## 故障和回滚

使用单独的合成档案库执行 A → B → A。A 为 2021 年黑色 JSK。B 修改标题，删去品类，把年份和配色改为 2024 年粉色。B 删除 1 个品类节点和 1 条关系，修改 1 个节点，删除 1 条字段、修改 2 条字段。重放 A 耗时 34.4 毫秒，再次 verify 耗时 8.7 毫秒，恢复全部差异。正式库只有首版，未人为发布测试版本。

| 合成版本 | 版本号 |
|---|---|
| A 与回滚后 | `kg6-f16b155b92fccd0531aed59c8cde64ebc4305dedba050330fe956ba8ce763bc1` |
| B | `kg6-4d4255ca4b968c75c0ad5b7e3f226afb8242f496098af078015bfd86170f859c` |

[自动化测试](../../tests/test_kg_build.py) 覆盖缺文件、坏行、重复 ID、悬空关系、错误字段、构建中源文件变更、字段和快照写入中断、静默漏行、旧读事务及过期写入。写入失败保留旧版本，损坏的历史材料不能回放。即使当前源文件已删除也能回滚，误改活动字段时可重放完好快照。仅词库模式独立存储。故障注入使用 SQLite 触发器，未模拟物理掉电。

## 检查记录

| 检查 | 结果 |
|---|---|
| python -m pytest tests/test_kg_build.py tests/test_kg_store.py tests/test_kg_lolibrary.py | 44 通过 |
| python -m pytest | 766 通过，2 条 Starlette 和 jieba 的依赖警告 |
| python -m ruff check | 本单 7 个 Python 文件通过，同时复核本次推送涉及的 14 个 Python 文件。初查发现一个未使用的 re 导入，已删除 |
| python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75 | 12 题，无跳过。baseline recall@1 和 cite@1 均为 0.917 |
| python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90 | 13 题，无跳过。recall@1 和 definition@1 均为 1.000 |

本机评测报告在 eval/reports/20261218-175001 和 eval/reports/20261218-175100。使用 BAAI/bge-small-zh-v1.5，模型加载器提示 embeddings.position_ids 为 UNEXPECTED，未降级。上述门禁衡量原检索链路的回归，不代表已上线整图检索。未运行可选的 HTTP 冒烟，本次不切换服务。
