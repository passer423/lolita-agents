# KG-009 冻结评测交接

旧版查询基于 `main` 的 `a47701847a385205585e01b91979f6c286dc7416`（KG-006）。请在含 KG-009 的提交上复跑，旧版本身尚无评测入口。应用、正式词库、线上读写路径和既有 quick、terms 均未改动。

[50 题金标](../../eval/graph_golden.jsonl) · [合成输入](../../eval/fixtures/kg009/) · [运行器](../../eval/graph_eval.py) · [逐题明细](results.jsonl) · [分类报告](report.md)

## 在仓库根目录复现

```powershell
python -m eval.graph_eval
python -m eval.graph_eval --local
```

第一条仅使用仓库内的合成输入，不需要本地图谱库、向量索引、用户数据或网络。第二条额外核对本机 JP 快照和商品源文件。每次写入新的 `eval/reports/graph-时间戳/`，可用 `--out` 指定尚不存在的目录。归档首次生成命令为 `python -m eval.graph_eval --local --out archive/kg-009`。该目录已存在，请保留原件。默认命令复跑与带对照的 50 行明细逐字节一致。

- 每题的 `kg009-v1` 对应合成 KG-006 版本 `kg6-0728344053cecaf22159ccb3f2d58156e979e9432cf7e510fa569632fec6c908`。13 个词条、四类受控值、17 对目录与详情，JP 纳入 16 件。所有示例档案及其 URL 均为虚构占位，不用于真实引用。只执行 check，不在样本目录建库。
- [KG-006 本机基线](../kg-006/handoff.md) 为 `kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0`。已用 `python -m app.agent.kg_build check` 和 `python -m app.agent.kg_build verify --version kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0` 核实。库与文件必须同时匹配，避免对不同批次评分。
- 题集 SHA-256 为 `6a1071f2642fa4f3d77ce0a3f8274fb6fbaa5881ff666981c170cb7e9c7cc560`，UTF-8，换行统一成 LF。题集、合成数据版本及类别数均在运行前校验。

## 核定与计分

先依据独立编写的合成声明、KB 正文和商品两表逐题写定答案，再执行旧查询。[题集校验](../../eval/graph_cases.py) 直接检查源文件，按 KG-003 的方向表核对每一跳，按 KG-005 的同 slug 规则核对每件的属性。来源边和档案事实都不从被测函数生成。只测图谱查询层，未经过聊天、模型、HTTP 或账号库。

| 指标 | 每题计 1 分的条件 |
|---|---|
| 集合完全匹配 | 返回实体键集合与 expected 相等，顺序无关。多一件、漏一件均为 0。 |
| 路径正确 | 返回的完整路径集合与 paths 相等。别名为零跳，关系为一跳，多跳题取最短距离正好两跳的节点及所有最短路径，标签和方向都参与比较。商品用同一来源键下的品牌、品类及字段值核对，年份、每种配色和题面要求的额外字段逐项绑定。未知为显式占位，不推断发售。 |
| 证据命中 | evidence 中每个实体的引用均命中。词条需返回非空正文和对应 kb_ref，商品需有对应 slug 和原链接。仅统计引用覆盖，未判定答案正确或生成文本忠实。 |

旧版调用 `neighborhood` 并按图谱页深度 0/1/2 投影实际返回的边，商品用 `filters` 和 `products` 的完整结果。属性路径是对返回字段的检查，不能据此认定旧版已能返回底层边证据。D08 和 M08 虽缺设计元素，仍返回了所需词条正文，所以证据命中比集合命中多两题。

本机对照在运行旧版前独立扫描原始目录和详情，以品牌全名、品类、年份限定，按 slug 对齐，优先有效详情年份。对去重排序后的 slug 用 LF 连接、无末尾换行，取 UTF-8 SHA-256。只保存预期数与摘要，不提交原始行。五组全部匹配，其中 AP 1990 年 JSK 的预期为空，只表示该快照无结果。

## 旧版失败保留给 KG-007

| 状态 | 题号 | 复核线索 |
|---|---|---|
| unsupported | F09、F10、V07、V08、C06 | 旧筛选器无法表达主题、多色或、按货号列版本、原价、冲突货号。 |
| no_result | A04、A05 | 歧义片段被放弃，另一个写法只在 aliases 中。 |
| no_result | D08、F08 | 术语内存图不含设计元素，商品目录品牌简写与标准全名不相等。 |
| mismatch | M08 | 返回到衬衫的两条路径，漏掉 OP 经泡泡袖到设计元素的路径。 |
| missing_data、error | 各 0 | 缺适用数据单列跳过。程序异常留在分母，记录异常类型。 |

能力缺口照常计零，不触发日常 CI 失败。题集或合成快照损坏直接阻止开跑。运行时缺数据或程序异常写完明细后非零退出。真实对照单列，不加入 50 题分母。

KG-007 复用 `evaluate(cases, app, runner=...)` 和同一计分函数。适配器只接收问题、深度（商品为 None）和隔离配置，返回 `Answer`，无法表达时返回 None。对照归档按 ID 比较 exact、path、cite 与 status。调试题与样例另存，不能追加到冻结文件、修改原快照或覆盖旧报告。

## 验收记录

| 命令 | 结果 |
|---|---|
| `python -m pytest` | 782 通过，Starlette 与 jieba 各一条依赖警告 |
| `python -m ruff check eval/graph_cases.py eval/graph_eval.py tests/test_graph_eval.py` | 通过，初查两处字典构造写法已修正 |
| `python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75` | 12 题，跳过 0，baseline recall@1 与 cite@1 均为 0.917 |
| `python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90` | 13 题，跳过 0，recall@1 与 definition@1 均为 1.000 |

两次门禁都使用 BAAI/bge-small-zh-v1.5，加载提示 embeddings.position_ids 为 UNEXPECTED，未降级。未验证可选 HTTP 冒烟，本单未改服务。
