# KG-006 离线整图发布和恢复

仓库根目录下使用 `python -m app.agent.kg_build`。默认目标为 `DATA_DIR/knowledge/graph.db`。命令行成功时打印 JSON，失败时向标准错误输出诊断并非零退出。无需模型或网络。问答、图谱页、账号库和 [KG-005 独立商品库](kg-lolibrary.md) 保持原来的读写路径。

## 预检、发布和核对

```powershell
$plan = python -m app.agent.kg_build check | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "预检未通过" }
$plan.manifest | ConvertTo-Json -Depth 8
# 核对 mode、scope、数量、冲突、缺失、排除数，再发布刚才审查的候选。
python -m app.agent.kg_build build --version $plan.version
if ($LASTEXITCODE -ne 0) { throw "发布失败，请保留现场" }
python -m app.agent.kg_build verify --version $plan.version
python -m app.agent.kg_build history
```

- `check` 只解析输入，不创建目标库。`build` 总是重新预检。不传版本时发布当次输入，传版本时拒绝与预检结果不同的候选。当前版本相同会先核对现有数据，再返回 `unchanged=true`。变化时报告实体、关系和字段的增删改数。单条关系的来源位置变化也计入改动。
- `verify` 只检查生效版本，核对 SQLite 完整性、外键、实际表内容摘要、回放材料版本及有序输入摘要。它不请求外部来源。要判断文件是否在发布后变化，请将 `check` 的 version 和 `verify` 的 build.version 比对。
- `history` 列出有回放材料的版本和当前版本。ID 按首次写入顺序列出，回滚后末项不一定是生效项。
- 可指定 `--content-dir` 和 `--data-dir`。后者既是商品输入根目录也是输出根目录。无商品数据的环境显式使用 `--terms-only`，全部子命令均加同一开关。它仅构建术语与四类受控概念，固定写入 `DATA_DIR/terms-only/knowledge/graph.db`，不会覆盖同一 DATA_DIR 下的完整图。

## 哪些输入可以发布

1. 从正式词库读取稳定 ID 和声明位置。严格检查键、必填字段、重复 ID、引用文档的元数据、来源和非空正文。当前仅接受已有的 term-名称#0 格式。引用允许共享。通过 [KG-003 契约](kg-schema.md) 验证原始边，未知端点、标签、方向错误或自环阻止发布。在线读取仍按原规则容错。
2. 四类受控概念都应非空。检查词表、来源和术语链接，保留声明方向。未核实的别名不提升为直接命中。整图只存原始边，浏览时再派生反向边。
3. 整图复用 import_lolibrary，按配置范围取品牌和商品。目录与详情缺文件、空文件、坏行、单侧键、隔离记录、无有效详情、导入为空、来源错误或无效字段会阻止发布。品牌排除、个别详情抓取失败后按目录回退、空属性和可解释的冲突保留在对账中。冲突重键、歧义品牌和年份冲突按 KG-005 隔离，整图须先处理这些异常。排查用 `python -m app.agent.kg_lolibrary`。KG-005 的混合故障样本不能直接作为成功发布样本。
4. 构建前后比对输入文件，发现中途变化则退出。若两份商品文件同时缩小但仍能彼此对齐，对账不会凭历史数量判错，发布前需要人工核对清单规模。来源未声明的属性不从标题推断，也不推断同款或再贩关系。

## 身份、事务和历史

`manifest.digest` 是 [GraphStore](kg-storage.md) 的有序实体、关系声明和商品字段输入摘要。`kg6-` 后的 SHA-256 覆盖回放材料和清单，包括模式、品牌范围、契约、引用文档摘要与受控词表摘要。词典声明使用相对路径。商品抓取时间和本次耗时不参与版本号。清单的证据总数已含商品字段，来源计数不等于去重后的文档数。

整图以一次 `store.publish(..., product_fields=..., snapshot=..., expected_active=...)` 提交。写锁内再次核对生效版本。写入数据、更新活动版本、核对实际行数、记录表摘要、保存快照在同一事务内完成。事务失败时旧图仍可查。若命令在提交之后、打印结果之前中断，用 history 和 verify 判断实际状态。固定读快照必须在同一 `with store.read() as view` 内完成。

## 回滚

先看 history 并核对目标完整 ID。下例在 PowerShell 读取指定版本，重放时不读取当前输入文件。

```powershell
$restore = Read-Host "从 history 复制要恢复的完整版本号"
python -m app.agent.kg_build rollback --version $restore
if ($LASTEXITCODE -ne 0) { throw "回滚失败，请保留现场" }
python -m app.agent.kg_build verify --version $restore
```

回滚重新发布目标的实体、边和全部字段，并在提交前核对历史落库摘要。版本不存在、内容损坏、模式或范围不一致时拒绝恢复。若事实表被误改而回放材料完好，可显式重放当前版本。回滚只恢复 SQLite 图，不改词典、释义文件、向量索引和商品源文件。后续重建仍需核对文件版本。

每个新版本在本机保存一份含原始字段的回放材料，按版本增长。不可将库、WAL、快照或私有输入提交到 Git。迁移旧库前用 SQLite backup 留下可验证的独立备份。没有回放材料的旧生效版本不会被自动覆写，先在新的 DATA_DIR 构建核对。库文件损坏时按 [存储恢复说明](kg-storage.md) 处理。

[本次验收](../archive/kg-006/handoff.md) 包含整图计数、命令结果与隔离回滚记录。后续 KG-009 可固定版本号做基线，在线接入留给 KG-007。
