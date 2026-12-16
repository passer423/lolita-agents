# KG-003 实体与关系规范 1.1

实现见 [app/agent/kg.py](../app/agent/kg.py)，常量 `SCHEMA_VERSION = "1.1"`。
主版本变更用于键、方向或字段语义不兼容的修改，兼容扩展递增次版本。
此版本只描述内存契约。原词典的 `version: 2` 和旧的顶层列表继续可读，无需重写 JSON、数据库或索引。

## 身份与旧字段

`Entity.key` 由 `entity_key(kind, id)` 生成。前缀小写，以第一个冒号分隔。
原 ID 区分大小写，不使用行号、标题、别名、URL、引用块或进程哈希生成键。
新数据必须显式给出非空、无首尾空白的稳定 ID。维护者改名时保留 ID。

| 来源与适配器 | 旧字段 → 内存字段 | 内部键示例 |
|---|---|---|
| `terms.load_terms(app)` → `term_entity` | `id → id`，`term → name`，`match + aliases → aliases`，`kb_ref → evidence.ref` | `jsk → term:jsk`，`op → term:op` |
| `dress.load_brands(app)` → `brand_entity` | 原样保留 `id/name/region/aliases`，不带入账号字段 | `ap → brand:ap` |
| `channels.load_catalog(ctx)` 的单行 → `lolibrary_entity` | `slug → id` 和 `evidence.ref`，`title → name`，`url → evidence.url` | 合成样例 `ap-demo-jsk → lolibrary:ap-demo-jsk` |
| 人工确定的品类 → `Entity("category", ...)` | 受控品类代码与名称独立维护 | `category:jsk` |
| [KG-002](../content/ontology/README.md) → `ontology.load_vocabulary(app).entities` | 文件名决定类型，`zh → name`，`en + aliases → aliases`，另存候选 | `style:sweet`、`fabric:cotton`、`motif:strawberry`、`element:bow` |

`term:jsk` 表示词条，`category:jsk` 表示商品分类。两者可用有依据的“指代”连接。
JSK 和 OP 共用 `term-jsk-op#0` 时各有一个节点。回答仍按来源去重，旧图谱
`nodes[].id/ref` 和 `edges[].source/target` 使用原 ID 和引用，商品仍按原 slug 返回和引用。
商品属性保留在原记录，只有相同 slug 且详情有效时才可补齐。缺少 slug 时适配器报错。

旧术语和品牌读取器在缺少 ID 时沿用原有名称回退，须补稳定 ID 后再改名。
词典遇到重复 ID 告警并保留首条。缺失可选标量用 `None`，缺失集合用空元组，旧接口的空串、
空列表和品牌地区 `UNKNOWN` 保持原义。缺信息不代表否定、零值或未发售。

## 别名与范围

先按类型、`BRAND_SCOPE` 和可用上下文缩小候选。品牌始终从 `load_brands(app)` 读取，默认 jp。
`alias_index` 对名称与别名做 NFKC、去首尾空白和 casefold，返回去重并排序的内部键元组。
多键命中保留所有候选，不能靠文件顺序选一个或自动合并。图谱品牌筛选只用唯一命中。
术语检索仍只用 `match` 及规范名识别，保留词界和最长匹配，同一片段命中多个 ID 则放弃该片段。
旧 `aliases` 仍供查询扩展。名称相似或别名相同本身不能作为新关系的证据。

## 关系声明与证据

`RELATIONS[label]` 返回 `RelationSpec`。每条 `Edge(source, target, label, evidence)`
都按内部键从 source 指向 target。所有关系必填同一套 `Evidence` 字段。

| label | source → target | direction | symmetric | 反向标签 |
|---|---|---|---|---|
| 对比、易混淆、搭配、相关 | term → term | symmetric | 是 | 同名 |
| 类型 | term → term | inverse | 否 | 属于 |
| 属于 | term → term | inverse | 否 | 类型 |
| 参见 | term → term | forward | 否 | 无 |
| 指代 | term → category | forward | 否 | 无 |
| 指代设计元素 | term → element | forward | 否 | 无 |
| 记录品牌 | lolibrary → brand | forward | 否 | 无 |
| 记录品类 | lolibrary → category | forward | 否 | 无 |

- `source_kind` 与 `location` 必填。原始位置用文件和可回查的 ID、slug 或字段路径表示，数组下标从 0 起。可选 `ref` 保留原 kb_ref 或 slug，`url` 保留原链接。反向浏览沿用声明证据。
- `review` 默认为 `unreviewed`（没有审核记录，旧声明可浏览），人工核实后为 `approved`，否决为 `rejected`（不参与遍历）。审核不提升来源效力。自有内容 `own_content` 以 KB 正文为规范依据，Lolibrary `third_party` 只支持档案事实。图谱位置和内部键均不充当回答引文。
- 此契约只接上述两类来源。实时结果仅本轮可用，上游 UGC 不作规范、不进入此图。账号、对话及关注记录不参与公共实体建键，API 沿用原账号门禁。
- `validate_edge(edge, keys)` 校验标签、端点类型、目标及起点存在性、自环与旧关系标记，失败抛出带原位置和原因的 `ValueError`。兼容读取器记录告警并跳过坏边，保留有效兄弟边。例 `lolita_terms.json.terms[0].relations['beta'][1]` 指向第一条术语对 beta 的第二个标签。

### 旧词典与多关系

词典里的目标仍写旧术语 ID。单标签用字符串，多标签用数组，禁止重复 JSON 键。
以下是合成片段，假定三个目标均已在同一词典中定义。

```json
{
  "id": "alpha", "term": "Alpha", "match": ["Alpha"], "kb_ref": "term-alpha#0",
  "relations": {"beta": ["对比", "易混淆"], "gamma": "参见"},
  "related": ["beta", "delta"]
}
```

`terms.load_dictionary(app).edges` 保留每条有效声明和各自证据。旧 `Term.relations`
展开成多个目标与标签对。`related` 产生带 `legacy_related=True` 的“相关”。
`traversal_edges` 按无序节点对优先采用显式声明，单向边也阻止旧字段补反向。
示例中 beta 有两个对称标签，gamma 仅有正向“参见”，delta 双向“相关”。
浏览按有向三元组去重，保留第一条证据。追溯全部来源时读原声明。

## KG-002 受控值

1.1 新增的四类受控值与术语分开计数。`term_id` 在受控值一侧维护，读取时生成从术语到设计元素的边。
声明位置用于回查编辑记录，术语引用仍取原 `kb_ref`。词表的外部参考资料不进入回答通道。

## 系列、款式与发售版本的关联门槛

本版只建来源记录，以下关联留待有明确证据并人工审核通过后实施。

| 层级 | 至少要核实的依据 |
|---|---|
| 系列 | 已消歧的品牌和明确列出系列归属的官方资料或档案字段，记录原链接与定位 |
| 款式 | 明确指向同一设计或版型的品牌货号及品类，或官方明确的同款对照。JSK 与 OP 即使同系列也分开 |
| 发售版本 | 款式已确认，且有独立发售批次、日期或明确再贩公告能区分版本。价格、配色按该次发售分别取证 |

同标题、同年份、相似图案、相同译名或单一 slug 都不足以跨记录归并。
证据缺失或冲突时保留独立来源和待审状态，不跨版本借用字段。

## KG-002 与 KG-004 接入样例

在仓库根目录运行以下 Python 代码即可复现。商品行是合成输入。

```python
from app.agent import dress, terms
from app.agent.kg import (
    RELATIONS, SCHEMA_VERSION, Edge, brand_entity, lolibrary_entity,
    term_entity, traversal_edges, validate_edge,
)

data = terms.load_dictionary()
nodes = {t.id: term_entity(t) for t in data.terms}
ap = next(brand_entity(b) for b in dress.load_brands() if b.id == "ap")
record = lolibrary_entity({"slug": "ap-demo-jsk", "brand": ap.name})
link = Edge(record.key, ap.key, "记录品牌", record.evidence)
validate_edge(link, {record.key, ap.key})
print(SCHEMA_VERSION, nodes["jsk"].key, ap.key, record.key)
print(RELATIONS["类型"].inverse, len(list(traversal_edges(data.edges))))
```

[兼容样本与校验](../tests/test_kg.py) 和 [旧接口回归](../tests/test_knowledge.py)
可用 `python -m pytest tests/test_kg.py tests/test_knowledge.py` 离线运行。
