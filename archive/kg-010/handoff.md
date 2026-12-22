# KG-010 整体验收与交接

**2026-12-22 · 可发布本地统计命令，现有 JP 图谱查询在已测范围内通过。** 从空库重建、回放、查询、检索门禁和界面抽查均通过。正式库只有一个数据版本，跨版本算法用独立合成样本验收。四类受控属性在现有商品上均无可用值，因此发布说明不能承诺按这些属性完整找款。未部署生产环境。

[质量报告](report.md) · [逐项统计 JSON](quality.json) · [十项状态、门禁与样本 JSON](acceptance.json) · [命令和口径](../../docs/kg-quality.md)

## 十项交付核对

按仓库中已提交的任务范围和对应证据判定。历史交接提供当时的验收记录，本轮核对列说明本次实际复验到哪里。开工时 `main` 和 `origin/main` 均为 `63189b2`。本轮测试对应代码 `f731714`，上游 lolita-rag 为 `62bf023`。只改离线统计和预检诊断接口，保留 KG-006 的版本算法和原始快照格式。

| 任务 | 状态 | 提交 | 本轮核对与证据 |
|---|---|---|---|
| KG-001 术语 | 通过 | `da0e3c2` | 快照有 100 个独立词条、99 个引用。terms 13 题通过。[62 条新增定义](../kg-001/definitions.md)的 62/62 来自[修复后验收](../kg-001/handoff.md)，本轮未重测这 62 题。 |
| KG-002 受控词表 | 通过 | `8d1f962` | 风格 8、面料 9、主题 8、设计元素 9。保留 3 个[待消歧名称](../../content/ontology/README.md)，7 条术语指向设计元素。[校验用例](../../tests/test_ontology.py) |
| KG-003 实体与关系 | 通过 | `3cd7ab5` | 重建按[契约 1.1](../../docs/kg-schema.md)核验实体键、端点与方向。[共享引用、多关系和反向规则](../../tests/test_kg.py)随全量测试运行。 |
| KG-004 存储 | 通过 | `97c6020` | [存储与事务测试](../../tests/test_kg_store.py)通过。独立图谱库当前结构 v4，SQLite 备份复核通过。[原验收](../kg-004/handoff.md)记录早期结构。 |
| KG-005 商品 | 通过 | `0fd3a2f` | 两表交集 624，JP 纳入 528，排除 96，隔离 0。范围内重复行均为 0。按 slug 取值，与[导入对账](../kg-005/handoff.md)一致。[测试](../../tests/test_kg_lolibrary.py) |
| KG-006 整图 | 通过 | `a477018` | 干净目标库完整构建、回放、复验均与[首版](../kg-006/handoff.md)版本和落库摘要一致。[事务故障与恢复测试](../../tests/test_kg_build.py) |
| KG-007 查询 | 通过 | `0509092` | [逐题明细](../kg-007/results.jsonl)三项各 50/50，本机另 7/7。[查询测试](../../tests/test_kg_query.py)覆盖跨年、缺值、引用及损坏快照。 |
| KG-008 交互 | 通过 | `63189b2` | [浏览器脚本](../../scripts/smoke_knowledge.py)跑两种视口。实际登录、筛选、路径、退出和模拟异常通过，见下文截图抽查。 |
| KG-009 冻结评测 | 通过 | `17236b9` | [50 题](../../eval/graph_golden.jsonl)及[旧版失败基线](../kg-009/results.jsonl)均可复现。旧查询本身有 10 题未通过，保留失败记录。 |
| KG-010 统计与验收 | 通过 | `f731714` | [命令](../../eval/graph_quality.py)对正式库和重建库分别生成的 JSON、Markdown 逐字节一致。[14 项新增测试](../../tests/test_graph_quality.py)覆盖手算、缺测、输入串版、篡改、零分母及只读性。 |

## 技术校验

Windows 11 AMD64 10.0.26300，Python 3.13.12，SQLite 3.51.1，Ruff 0.17.3。模型为 BAAI/bge-small-zh-v1.5，两次检索都出现 `embeddings.position_ids` 的 UNEXPECTED 加载提示，未降级。pytest 的两条警告来自 Starlette 的 httpx 适配器和 jieba 的 pkg_resources。

- 生效、预检、空库重建、重放和本机备份均为 `kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0`。
- 有序输入 SHA-256 为 `2161fa5a158a1e93b968ab5d40f74ee10464764bfcd82f701082ad14fe39a61e`。实际表 SHA-256 为 `764f9caafd44a9841428c1af4aa92e8c3c54faf4562a1319ce831a9d42e67b6d`。完整性 ok，外键异常 0。
- [统计 JSON](quality.json) 的 `inputs.files_sha256` 保存词典、品牌、四类词表、来源表和两份商品输入的文件摘要。清单另有引用文档及受控词表的语义摘要。KG-009 合成版本为 `kg6-0728344053cecaf22159ccb3f2d58156e979e9432cf7e510fa569632fec6c908`，独立于真实 JP 数据。新旧查询使用相同合成输入，本机对照使用同一 JP 版本。
- 构建前及界面抽查结束时比对了商品文件、词典、品牌、冻结题集及 own / real 索引清单。首尾文件摘要相同。检索沿用现有两份索引，只核对清单，未重建向量或对所有索引文件逐字节校验。

## 内容质量与关键错误

在 697 个实体、1,190 条原始边和 3,323 个采用字段上，按来源位置及原链接等规则计算的覆盖率均为 100%。9,279 条证据含自有 303、第三方 8,976。7,392 条字段观察中的空值、同值确认、冲突不能当作缺档数量。以 528 条唯一 JP 档案为分母，配色覆盖 502/528，缺失 26/528。详见[各字段与排除规则](report.md)。

| 查询路径 | 集合完全匹配 | 路径正确 | 证据命中 | 缺数据 / 异常 | 本机独立对照 |
|---|---:|---:|---:|---:|---:|
| [旧版](../kg-009/report.md) · 未通过 | 40/50 | 40/50 | 42/50 | 0 / 0 | 5/5 |
| [持久化查询](../kg-007/report.md) · 通过 | 50/50 | 50/50 | 50/50 | 0 / 0 | 7/7 |

两组重跑结果及报告按 UTF-8、LF 核对，与链接中的归档一致。别名消歧 8、关系方向 8、多跳路径 10、条件筛选 10、发售版本 8、缺失与冲突 6，共 50 个不同题号。旧版 5 题未支持、4 题查无结果、1 题不匹配。新版 A04、A05、D08、M08、F08、F09、F10、V07、V08、C06 均转为通过，无由对转错。

24 道商品题未发现多返回商品或超出预期的逐 slug 属性路径。50 道题未发现预期引用缺失或不符，未观察到硬条件违规和跨档借值。该结论限于金标中可观察的集合、路径和引用。未验证开放式生成中的无依据断言。本机 7 组另核对集合及原链接，包含 1 组预期空集。无匹配不能据此断言未发售。

**版本对比通过。** [四条合成档案](../../docs/kg-quality.md)中删除 c 的有效配色，覆盖从 3/4（75%）降到 2/4（50%），下降 25 个百分点。缺失从 1/4 升至 2/4。唯一变化为 `colors`，样本摘要 `2e7d2c03a9507ae2`。两版完整 ID 见 [sample](acceptance.json)。正式库只有首版，真实跨版本趋势未验证。[统计报告](report.md)如实保留这项空缺。

## 运行记录与复现

工作目录为 `F:\deepSeekProgram\lolita-agents`。本机专项目录为 `测试/KG-010_20261222/`。下表中整图命令采用 KG-006 进程内计时，其余为单次进程墙钟时间，包含启动时间。时间只描述本次运行。

| 检查 | 状态 | 耗时 | 证据和判定 |
|---|---|---:|---|
| 增量 Ruff | 通过 | 未计时 | 下列 7 个文件，0 条诊断 |
| pytest | 通过 | 36.115 秒 | 813 通过，0 失败，2 条警告，`02-pytest/run.log` |
| check / build / verify | 通过 | 122.8 / 696.4 / 175.5 毫秒 | `03-full/`，从空库写入，与活动库摘要一致 |
| 隔离库 rollback / verify | 通过 | 695.1 / 175.1 毫秒 | 同版本全量重放，实体、边、字段差异均为 0。跨版 A → B → A 另由合成测试覆盖 |
| 旧版 / 新版专项复现 | 通过 | 0.574 / 2.066 秒 | `04-legacy/graph/`、`05-published/graph/`。旧版的预期失败见上表 |
| quick | 通过 | 53.906 秒 | 12 题，跳过 0。baseline merged 的 recall@1、cite@1 均为 11/12（0.917），门槛分别为 0.66、0.75 |
| terms | 通过 | 20.167 秒 | 13 题，跳过 0。baseline merged 的 recall@1、definition@1 均为 1.000，门槛为 0.85、0.90 |
| 界面抽查 | 通过 | 14.760 秒 | `08-browser/screenshots/` 共 20 张，本地日志 `08-browser/run.log` |
| 统计 / 隔离库复算 | 通过 | 0.543 / 0.539 秒 | `09-quality/`、`10-repeat/`，两份结果文件均相同 |
| 四条样本 | 通过 | 未计时 | `11-sample/quality/`。单独复跑见[命令](../../docs/kg-quality.md) |

门禁的完整本机报告为 `eval/reports/20261222-162742/` 和 `eval/reports/20261222-162839/`，仅将门禁数字和测试题号收录在 [acceptance.json](acceptance.json)。不收录实际检索内容。

**界面证据。** Playwright 1.63.0、Edge 159.0.4402.72，1440 × 960 和 390 × 844 触屏模拟。回环地址、独立账号库、图谱在线备份。真实注册、登录、拖动、两跳、筛选、零结果、422 和退出后 401 通过。截断、乱序、缺证和 503 采用模拟响应。可选 API key/JWT 层使用本机默认 off，账号中间件保持启用。

本轮逐图核算 SHA-256，16 张与 KG-008 归档相同，包括[桌面高亮](../kg-008/screenshots/1440-highlight.png)、[窄屏缩小后高亮](../kg-008/screenshots/390-highlight.png)、[桌面年份筛选](../kg-008/screenshots/1440-pink.png)。其余 4 张为桌面 A 字撑、退出提示及窄屏两跳、粉色档案，已目视抽查，本轮摘要另列在验收 JSON。窄屏筛选后显示当前 1 条、共 3 条，完整标题可在详情核对。截图字节相同未作为通过条件。

### 复现顺序

PowerShell 执行。复跑更换 `$run` 为未占用的项目内目录。所有命令应逐条检查退出码，失败即停。下列命令用新目录代替已归档输出。仅复制两份本地文件，不对活动库执行构建或回滚。

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
$run = '测试/KG-010_20261222/13-repro'
$v = 'kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0'
New-Item -ItemType Directory -Path $run -ErrorAction Stop
New-Item -ItemType Directory -Path "$run/data/lolibrary"
Copy-Item -LiteralPath 'data/lolibrary/catalog.jsonl','data/lolibrary/details.jsonl' -Destination "$run/data/lolibrary"

python -m ruff check app/agent/kg_build.py app/agent/kg_inputs.py eval/graph_metrics.py eval/graph_quality.py eval/graph_quality_report.py eval/graph_results.py tests/test_graph_quality.py
python -m pytest
python -m app.agent.kg_build history
python -m app.agent.kg_build check
python -m app.agent.kg_build verify --version $v
python -m app.agent.kg_build check --data-dir "$run/data" --version $v
python -m app.agent.kg_build build --data-dir "$run/data" --version $v
python -m app.agent.kg_build verify --data-dir "$run/data" --version $v
python -m eval.graph_eval --local --out "$run/legacy"
python -m eval.graph_eval --published --local --out "$run/published"
python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75
python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90
python scripts/smoke_knowledge.py "$run/screenshots"
python -m app.agent.kg_build rollback --version $v --data-dir "$run/data"
python -m app.agent.kg_build verify --version $v --data-dir "$run/data"
python -m eval.graph_quality --results "$run/published/results.jsonl" --out "$run/quality"
python -m eval.graph_quality --data-dir "$run/data" --results archive/kg-007/results.jsonl --out "$run/repeat"
Get-FileHash "$run/quality/*","$run/repeat/*"
```

## 回退材料

正式库未切换，原 KG-006 回放材料仍在。额外用 SQLite backup 保存本地独立副本 `data/knowledge/backups/kg010-20261222/knowledge/graph.db`（10,588,160 字节）。该文件和商品输入仅在本机。可直接核验备份。

```powershell
python -m app.agent.kg_build verify --data-dir data/knowledge/backups/kg010-20261222 --version kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0
```

正常数据回退先核对 history 和上述完整 ID，再按 [KG-006 回滚](../../docs/kg-build.md)重放并 verify。库损坏时按 [KG-004 备份恢复](../../docs/kg-storage.md)停写、保留原文件组、在新目录复核，再恢复图谱。回退代码可部署前一版 `63189b2`。本单未迁移库结构，未写入账号或在线查询数据。SQLite 回放不还原源文件、释义正文和检索索引，另核对上述摘要。

## 遗留项与发布边界

按对发布承诺的影响由高到低排列。已验范围内没有发现阻断发布的问题。

| 严重程度 | 状态与关联任务 | 证据及限制 |
|---|---|---|
| 高，限制商品筛选承诺 | 未通过完整覆盖 · KG-002、005、007 | [字段表](report.md)中风格、面料、主题、设计元素各为 0/528。尺寸缺 173、货号缺 117、原价缺 55、配色缺 26、年份缺 2，另有 15 条货号冲突。不能以标题或相邻年份补值。系列和再贩未有审核过的逐跳证据，[查询保留未知](../kg-007/handoff.md)。 |
| 中，检索个例 | 未通过单题首位 · KG-001、010 | [quick](acceptance.json) 的公开评测题号 `real-13` 正确证据排第 4，首引未命中。与本机 `20261218-214050` 报告一致，门禁整体通过。 |
| 中，真实趋势和部署 | 未验证 · KG-006、007、008、010 | 正式库无第二版。只有合成差异、回放与同版重复性证据。未做生产发布、负载测试、线上模型回答评审或实体手机、其他浏览器验收。可选通用 HTTP 冒烟未跑，本单 HTTP 抽查使用图谱专用脚本。 |
| 低，内容待核 | 未验证新增关系和候选含义 · KG-001、002、003 | [32 个孤立节点](report.md)包括 27 个受控概念及 shanzheng、chahui、diqiuren、parasol、secondhand-condition 五个术语。蕾丝、Lace、Ribbon 仍为[待消歧候选](../../content/ontology/README.md)。孤立只表示没有原始边。 |
| 低，窄屏可读性 | 操作通过，存在显示限制 · KG-008 | 390 像素下两跳图在 100% 缩放时部分节点位于画布外，需要平移或缩小。可使用文字列表核对路径。 |
