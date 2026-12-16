# KG-005 本地商品档案

在仓库根目录运行。第一条使用[合成档案](../tests/fixtures/kg005/lolibrary)，第二条核对当前 DATA_DIR，第三条写入独立商品图。

```powershell
python -m app.agent.kg_lolibrary --data-dir tests/fixtures/kg005
python -m app.agent.kg_lolibrary
python -m app.agent.kg_lolibrary --write
```

[导入器](../app/agent/kg_lolibrary.py) 只读 `DATA_DIR/lolibrary/{catalog,details}.jsonl`、品牌注册表与 KG-002 词表及其校验依赖。没有网络补查。指定 `--write` 会全量替换 `DATA_DIR/lolibrary/knowledge/graph.db` 的商品快照，再原子替换旁边的 `report.json`。两者都留在本地。核对报告的 `build` 与库内生效版本可发现两次写入间的中断，原输入重跑可恢复报告。完整图谱 `DATA_DIR/knowledge/graph.db`、账号库与在线检索不受影响。

## 对账与隔离

先从原行统计行数、唯一 slug 和成功详情，再做字段解析。在线缓存会丢弃坏行或覆盖重键，导入按原文件逐行检查。缺文件直接报错。两份文件中的可用键按原样区分大小写，取并集后每键只判定一次。

- `lines` 含空行。坏 JSON、空行、无有效 slug 的行单列在 `invalid_lines`，从 1 编号，不虚构键。`duplicate_rows` 记每键多出多少行。每份文件的行数等于唯一键数加多余行数加无键行数。
- `ok_rows/ok_unique` 统计有键、`ok` 为布尔真且无错误的详情行和键，包含未匹配的详情。另列交集、两侧独有键和相对 624 的差值。624 仅作历史比较。
- `imported + excluded + quarantined = union`。完全相同的重键只用一次。重键内容不同、缺目录、目录来源或链接不符、品牌缺失/未知/歧义、两侧品牌指向不同 ID、品类或年份冲突均隔离。范围外品牌明确排除。全品牌表仅帮助判别，实际入图的品牌来自 `dress.load_brands(app)`。
- 不用 URL、标题或货号代替 slug。提供链接时须为 `https://lolibrary.org/items/<slug>`。详情缺失、失败或来源不匹配时整行弃用，记录原因，仍可按有效目录入图。文件中若标出 channel 或 source_kind，仅接受 lolibrary 和 third_party。缺链接不生成链接。
- `warnings` 按键列出异常，`warning_counts` 汇总出现次数。缺失率以导入键数为分母，无有效解析值即缺失，分母为零时为 null。逐键明细只存本地，见[本次汇总](../archive/kg-005/handoff.md)。

## 字段选择

每个 `lolibrary:<slug>` 是独立的第三方来源记录，沿用原 slug 与原始链接引用。仅连「记录品牌」「记录品类」。当前档案没有已审核的设计或再贩对照，按 [KG-003](kg-schema.md) 不建立跨记录关系。同一标题或货号下分别保存各次记录的配色、年份和价格。

| 字段 | 选取与解析 |
|---|---|
| title、url | 节点名称取目录标题。目录缺链接时可用有效详情链接。 |
| brand、category | 优先目录，有效详情可补空。品牌唯一匹配才连边。品类去首尾空白和零宽空格，按显式代码表连边。新类别保留文本并标记 unmapped_category。 |
| product_number | 优先目录，避免把多货号截成第一项。不同原文保留双方。 |
| release_year、colors | 优先有效详情，缺失或无效再用目录。年份取 19xx 或 20xx 整数。颜色按选中列表原序去重，不合并另一份列表。 |
| original_price | 同上。只接受单一金额和可确认币种，金额以十进制字符串保存，保留 type=original 和币种。CN¥ 明确为 CNY，单独 ¥ 或 $ 不推币种。不采市场价。 |
| measurements | 同上。字典或二元组列表转为有序 label/value 列表，重复部位、尺码、区间、单位和附注保留，不做数值推断。 |
| style、fabric、motif、element | 只在原档案提供同名字段时用 KG-002 归一，优先详情。标题和 tags 不产生属性。 |

字段证据位置形如 `details.jsonl[slug=demo-black].colors`。仅 `status == "selected"` 供取值。`confirmed` 表示另一来源解析值相同，`conflict` 表示不同，`empty` 和 `invalid` 表示空值和无法解析。缺字段不伪造证据。缺失不代表未发售。

## KG-006 调用

```python
from app.agent.kg_lolibrary import import_lolibrary
from app.config import settings

batch = import_lolibrary(settings)
print(batch.report["counts"], batch.report["missing"])
```

函数不写库。核对报告及其他输入后，将 `batch.entities` 和 `batch.edges` 分别并入整图的实体和原始声明，调用 [GraphStore](kg-storage.md) 的 `store.publish(version, entities, edges, product_fields=batch.fields)`。字段须随同一批提交。只发商品会删除其他图数据。相同输入保持顺序，来源字段参与版本摘要。

读回时在 `with store.read() as view` 内按**一个来源键**分别计算 `{f.name: f.parsed for f in view.product_fields(key) if f.status == "selected"}`。保留 `f.raw` 和 `f.evidence` 供核对。内部键、证据路径和审核状态不用于回答引文。

[合成测试](../tests/test_kg_lolibrary.py) 中 demo-black 和 demo-pink 同名同货号，2021 只有 Black，2024 有 Pink 和 White、缺原价。demo-failed 只用目录的 2020 年和腰围，失败详情中的 Pink 不可用。demo-duplicate 和 demo-orphan 分别因冲突重键和缺目录隔离。默认 jp 下 demo-scope 排除。
