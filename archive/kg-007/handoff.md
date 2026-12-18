# KG-007 查询交接

## 同快照复现

仓库根目录执行以下命令。每次评测默认写入新的 `eval/reports/graph-时间戳/`。保留既有的归档目录。

```powershell
python -m app.agent.kg_build check
python -m app.agent.kg_build verify --version kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0
python -m eval.graph_eval --local
python -m eval.graph_eval --published --local
```

旧版 [KG-009 逐题明细](../kg-009/results.jsonl) 复跑后与归档逐字节一致。新版 [分类和逐题报告](report.md) 与 [完整明细](results.jsonl) 用同一 [题集](../../eval/graph_golden.jsonl)、同一评分函数和 JP 范围。新适配器在独立临时目录发布合成快照，只投影线上查询实际返回的路径、实体与引用。题集摘要、合成及本机快照完整版本见报告。不加 `--local` 时可独立复跑 50 题。

| 指标 | 旧版 | KG-007 | 由错转对 | 由对转错 |
|---|---:|---:|---|---|
| 集合完全匹配 | 40/50 | 50/50 | A04、A05、D08、M08、F08、F09、F10、V07、V08、C06 | 无 |
| 路径正确 | 40/50 | 50/50 | 同上 | 无 |
| 证据命中 | 42/50 | 50/50 | A04、A05、F08、F09、F10、V07、V08、C06 | 无 |

旧版 5 题未支持、4 题查无结果、1 题不匹配。新版 50 题中仍未支持、缺数据、程序异常均为 0。A04/A05 保留歧义候选并查别名，D08/M08 补上指代设计元素的有向边。F08 按品牌实体认简写，F09 只查明示主题，F10 接受配色多选。V07/V08 按货号、原价和 slug 查档，C06 区分目录货号与冲突值。

**本机复核**　原来的 5 组和新增 2 组均在 KG-006 的 JP 快照下运行。独立扫描目录与成功详情，用品牌全称、JSK、Pink 和可选的年份作条件。去重后的 slug 排序，以 LF 连接，末尾不加换行，取 UTF-8 SHA-256。摘要固定在 [PINK_CONTROLS](../../eval/graph_eval.py)，同时核对每条原链接。三条档案均由同一 slug 的 catalog.jsonl 提供品牌、品类，details.jsonl 提供年份、配色，来源为 third_party。原始记录和本机索引不进仓库。

| 查询 | 预期和实际 | 集合摘要前 12 位 |
|---|---:|---|
| AP 粉色 JSK | 3 | b3773212e855 |
| AP 2021年粉色 JSK | 1 | a751e19ca14a |

50 题的商品集合、逐 slug 属性路径、词条有向路径和原引用全部匹配。该口径下硬条件违规、跨版本借值和无来源断言均为 0。[额外测试](../../tests/test_kg_query.py) 覆盖缺字段、跨年同号、标题含色名、假阳性、环路、菱形、重复声明、来源缺失和损坏快照。这些结果只覆盖查询层和受测的确定性聊天输出，未对开放式模型回答做忠实度评审。

## 接口和证据

登录后可在 `/knowledge.html` 或同一会话的浏览器控制台复现。已有账号中间件、聊天开关和会话隔离保持不变。

```js
const graph = (q = '', depth = 1) =>
  fetch('/api/kb/graph?' + new URLSearchParams({q, depth})).then(r => r.json())
await graph()
await graph('裙撑', 0)
await graph('裙撑', 2)
await graph('AP、IW 2021–2026年黑色或粉色 JSK 和 OP')
const result = await graph('AP 2021年粉色 JSK')
result.items.map(({slug, url, paths}) => ({slug, url, paths}))
```

- 空查询返回 terms。词条保留 nodes 的 id/name/ref/text/depth 和 edges 的 source/label/target。depth 为 0 时只有查询词，1 或 2 时按最短距离逐层展开。图谱页保留中间节点，聊天问「最短两跳」只列第二层路径。
- paths 的 path 用内部键与标签交替排列。词条路径的 evidence 按跳保存来源数组，每跳可有多条声明，零跳引用查 origins。浏览方向按 KG-003 的对称、逆向、单向规则派生。保留同一终点的不同父节点与标签。最多 8 个起点、128 个节点、512 条路径（含零跳）。超限要求缩小范围，不返回部分答案。
- 商品返回 filters、items、total、truncated 和 version。单值条件仍为字符串，多选为数组，年份范围用起止年份连接。每个 item 保留 slug、title、url、brand、category、year、colors。字段路径如 `["lolibrary:demo-moon21","发售年份","2021"]`，evidence 直接列出该字段来源，包含 source_kind、location、ref、url、review。缺失年份和颜色沿用空串和空数组，路径标未知，未知不能满足该字段的筛选。
- 页面按 slug 排序完整返回。聊天按原 lolibrary 上限 3 和配置的证据上限取较小值，展示总数、实际条数和编号。词条路径按配置限制，多个路径共用 kb_ref 时合并编号并保留路径。明确的结构化问题在流式和非流式中共用本地回答，跳过扩写和补查。普通单词定义继续走原 own 引用筛选。术语使用 own/own_content，商品使用 lolibrary/third_party。

## 边界与回退

| 场景 | 接口与聊天行为 |
|---|---|
| 有效条件无结果 | HTTP 200，items 为空。聊天标 no_result，不能推断未发售 |
| 超过 120 字、深度不在 0–2、年份倒置、范围外品牌或无法完整解析的筛选 | HTTP 422。聊天标 unsupported，不带部分条件补查 |
| 已有库无有效版本、被篡改、范围或契约不符、相关释义文件摘要失效 | HTTP 503。聊天标 unavailable，需核验来源。不会切到宽松查询 |
| 系列归属缺少逐跳证据 | HTTP 200，status 为 unknown，paths 为空。聊天说明未知 |

目前支持已收录品牌、JSK/OP/SK（半身裙）及粉、黑、白、红、酒红、象牙、藏青、水蓝八种配色的中文带「色」写法和对应英文。品牌、品类需同时给出。年份在 1900–2099 之间，含两端。仅在有明示字段时支持受控主题、带连字符的货号、目录货号冲突和日元原价精确值。没有通用价格区间、排除式、风格或面料筛选。自然语言分流是规则匹配，具名外文档案、洗护等问题保留原问答路径。

KG-006 没有审核过的系列归属与批次边。可运行 `python -m pytest tests/test_kg_query.py -k reviewed_series` 查看独立的合成演示。样本用虚构的品牌款式表和两份发售批次声明，分别标明 URL、定位和审核状态。路径为 `series:demo-moon → 系列包含款式 → design:ap-jsk-m1 → 款式发售版本 → release:batch-a`，另一条到 batch-b。任一跳缺链接、方向不符或未经审核均不连通。该演示不向正式图或 KG-009 样本写入关系。同品牌同货号仅并列档案，不作为同款或再贩证明。

查询逐次验证 KG-006 生效快照和实际表摘要。术语还核对引用文件，并直接使用同一批读取的正文。商品源文件后续变化须重新发布才生效。旧部署没有 graph.db 时使用当前词典或按 KG-005 读取两表，缺详情时只用目录。此时 version 为空，不能用来复现发布版本。当前按请求校验整份快照，尚未验证大规模部署的吞吐量。

回退数据时按 [KG-006 恢复步骤](../../docs/kg-build.md) 核实 history、rollback、verify，并恢复对应的引用文档。回退代码时部署本单前的 `17236b9` 并重启服务，或在 main 上用新提交撤销本单。无需删除数据库、回写原始档案或更改账号库。

## 门禁记录

```powershell
python -m pytest
python -m ruff check app/agent/channels.py app/agent/graph.py app/agent/kg.py app/agent/kg_answer.py app/agent/kg_build.py app/agent/kg_filters.py app/agent/kg_inputs.py app/agent/kg_lolibrary.py app/agent/kg_query.py app/agent/knowledge.py app/routers/kb.py eval/graph_eval.py tests/test_kg_query.py
python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75
python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90
```

最终 pytest 799 项通过，Starlette 和 jieba 各一条依赖警告。增量 Ruff 13 个文件通过，初查的 SIM108 已修正。quick 12 题全部运行，baseline recall@1 和 cite@1 均为 0.917。terms 13 题全部运行，recall@1 和 definition@1 均为 1.000。两次使用 BAAI/bge-small-zh-v1.5，模型加载器提示 embeddings.position_ids 为 UNEXPECTED，未降级。本机报告在 eval/reports/20261218-202157 和 eval/reports/20261218-202301。

已通过 TestClient 核验图谱路由和登录门禁，通过 graph.run 和 graph.stream 验证聊天。页面内联脚本通过 Node 语法检查。未启动独立服务做可选 HTTP 冒烟，未验证浏览器交互与线上部署。
