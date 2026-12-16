# KG-005 本地验收 · 2026-12-17

已核对 KG-002 `8d1f962` 与 KG-004 `97c6020`。品牌范围为 jp。运行 `python -m app.agent.ontology` 校验 34 个受控值。字段优先级、异常样本和 KG-006 接口见[导入说明](../../docs/kg-lolibrary.md)。

## 快照对账

运行 `python -m app.agent.kg_lolibrary` 核对，随后运行两次 `python -m app.agent.kg_lolibrary --write`。两份文件各 624 行、624 个唯一 slug、624 个唯一 URL。空键、重复、坏行和单侧键均为 0。详情成功 624 条。交集与并集均为 624，相对预期差值为 0。

| 范围 | 成功 | 排除 | 隔离 | 并集 |
|---|---:|---:|---:|---:|
| jp 独立商品图 | 528 | 96 | 0 | 624 |
| all 只读对照 | 624 | 0 | 0 | 624 |

96 条均因品牌范围排除。15 条目录含复合货号，详情只留前段，保留目录值和冲突证据。没有同款或再贩边。全范围的 551 条可解析原价中有 472 条 JPY、77 条 CNY、2 条 USD。

| 字段 | jp 缺失数 | jp 缺失率（528 条） | all 缺失数（624 条） |
|---|---:|---:|---:|
| 品牌 | 0 | 0.00% | 0 |
| 品类 | 0 | 0.00% | 0 |
| 货号 | 117 | 22.16% | 173 |
| 年份 | 2 | 0.38% | 2 |
| 配色 | 26 | 4.92% | 27 |
| 原价 | 55 | 10.42% | 73 |
| 尺寸 | 173 | 32.77% | 222 |

独立库读回 528 条来源记录、11 个品牌、24 个品类、1,056 条边、7,392 条字段记录（含空值与未采用值），与导入批次逐项比对差异为 0。SQLite 完整性为 ok，外键异常 0，重放后只有一条构建记录。两次报告 SHA-256 均为 `CF39CC5594C3E5D979B58FF485BF0AB262CC8BFFB7BC8B49FA750D5762679BDD`。数据库、逐键报告与原始档案只在本机保留。

## 检查

| 命令 | 结果 |
|---|---|
| `python -m app.agent.kg_lolibrary --data-dir tests/fixtures/kg005` | 合成并集 6，成功 3，排除 1，隔离 2 |
| `python -m pytest` | 746 通过，2 条依赖弃用警告。合成测试验证读回后无 2021 粉色 |
| `python -m ruff check app/agent/kg_lolibrary.py app/agent/kg_store.py tests/test_kg_lolibrary.py tests/test_kg_store.py` | 首次 C408 共 12 处，改成字典字面量后通过 |
| `python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75` | 12 条，跳过 0，baseline recall@1 与 cite@1 均为 0.917 |
| `python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90` | 13 条，跳过 0，recall@1 与 definition@1 均为 1.000 |

本地报告目录为 `eval/reports/20261217-015249` 和 `eval/reports/20261217-015358`。均使用 BAAI/bge-small-zh-v1.5，加载提示 embeddings.position_ids 为 UNEXPECTED，未降级。未切换在线读取或执行整图发布。
