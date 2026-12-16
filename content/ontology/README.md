# KG-002 四类受控词表

词典和商品导入可共用 [读取器](../../app/agent/ontology.py)。34 个值都使用 [KG-003](../../docs/kg-schema.md) 的 `类型:id` 键。下表按文件列出 ID，改显示名时保留键。四份文件中的原始 ID 也要互不重复。

| 类别与文件 | 数量 | ID | 容易分错的例子 |
|---|---:|---|---|
| [风格](style.json) `style` | 8 | sweet、classic、gothic、punk、wa、qi、sailor、princess | 水手领是局部设计，仅凭衣领不能断定整件是水手系。 |
| [面料](fabric.json) `fabric` | 9 | cotton、polyester、silk、wool、plain、twill、satin、chiffon、lace-fabric | 缎纹说明织法，不能据此填真丝。 |
| [柄图主题](motif.json) `motif` | 8 | strawberry、rose、rabbit、cat、star、cherry、candy、angel | 草莓属于图案题材，草莓色或标题里的 Strawberry 不能证明存在草莓图案。 |
| [设计元素](element.json) `element` | 9 | bow、lace-trim、ruffle、scallop、shirring、lacing、waistties、embroidery、printing | 实物蝴蝶结是装饰。印在布上的蝴蝶结不能据此登记为实物装饰，该图案主题暂未收录。 |

面料子类 `fiber` 记录棉等纤维成分，`weave` 记录平纹、斜纹、缎纹等经纬组织，`cloth` 记录雪纺、蕾丝面料等织物名称。设计元素的 `technique` 记录刺绣、印花等工艺，另有结构 `structure`、轮廓 `shape` 和装饰 `decoration`。同一条记录可以同时有棉、斜纹、刺绣和草莓，四项各自需要证据。棉不代表纯棉，比例与部位保留在原字段。

## 名称与冲突清单

`zh` 是中文标准名，`en` 是经来源核对的英文名，`aliases` 只收严格同义写法，空数组表示暂未收录其他写法。按 NFKC、去首尾空白和 casefold 匹配整个值。多键碰撞或标为 `candidates` 的名称只供消歧，即使指定类别也不自动选中。用 `v.candidates.get(kg.alias_key(text), ())` 查候选，用 `v.direct` 取可直接归一的映射。

| 待定名称 | 候选键 | 仍需确认 |
|---|---|---|
| 蕾丝、Lace | `fabric:lace-fabric`、`element:lace-trim` | 看原字段是否明确写面料或饰边。 |
| Ribbon | `element:bow` | 拆词表把它用作标题搜索词。丝带可以不打结，确认蝴蝶结用 Bow。 |

## 来源与词条数

每行 `sources` 指向[来源清单](sources.json)，仓库路径相对 `content/`。公开资料用于编辑时核对名称，运行时离线读取。证据的 `own_content` 位置指向本仓的分类声明，默认未审核。外部参考、键和别名都不能替代回答引文或商品证据。

- 风格英文名见[香港浸会大学论文图 2.13–2.18 及前文](https://scholars.hkbu.edu.hk/ws/portalfiles/portal/59829939/G22THFL-027925T.pdf#page=45)与[名古屋大学讲义的风格分类](https://ocw.nagoya-u.jp/files/428/lect8.pdf#page=37)。中文名为本表选用的编辑译名。
- 面料中文用语参考[洗护知识](../kb/care-lace.md)。英文纤维名见[加拿大竞争局附录 A、B](https://competition-bureau.canada.ca/en/guide-textile-labelling-and-advertising-regulations)，织物组织见 [CottonWorks 的 Weaving Basics](https://cottonworks.com/learning-hub/weaving/weaving-basics/)，雪纺见[剑桥词典](https://dictionary.cambridge.org/dictionary/english-chinese-simplified/chiffon)。
- 柄图主题按[柄图释义](../kb/term-bingtu.md)确定范围，从[拆词表](../dress/glossary.json)按中文名核对中英配对。其他拆词映射不自动导入。
- 蝴蝶结参考 [KC 释义](../kb/term-kc.md)和[剑桥词典的结饰义](https://dictionary.cambridge.org/dictionary/english-chinese-simplified/bow)。[Lolibrary 档案 Material 字段](https://lolibrary.org/items/meta-phantom-cloak)分别列出蕾丝面料和饰边，只用来核对这两种表述。
- 其余 7 个设计元素按 `term_id` 回查[词典](../terms/lolita_terms.json)和对应的 KB 正文。例，`term:ruffle` 经“指代设计元素”指向 `element:ruffle`，保留 `term-ruffle#0`。关系在 `v.edges`，不复制释义，不写回词典。正式词条只统计 `terms.load_terms()` 的 38 条。主题实例不与“柄图”建立同义关系。

## 离线复现

在仓库根目录运行 `python -m app.agent.ontology` 校验并打印计数与冲突，运行 `python -m pytest tests/test_ontology.py` 复核边界。

```python
from app.agent.ontology import load_vocabulary

v = load_vocabulary()
assert v.resolve("Strawberry") == v.resolve("草莓") == "motif:strawberry"
assert v.resolve("Ribbon") is None
record = {"title": "Strawberry JSK", "motif": [], "fabric": None}
assert v.normalize_fields(record) == {"style": (), "fabric": (), "motif": (), "element": ()}
assert v.normalize_fields({"motif": ["草莓", "Cat", "猫"]})["motif"] == ("motif:strawberry", "motif:cat")
```

`normalize_fields` 仅处理四个同名字段中的字符串或字符串序列，按输入顺序去重。空元组表示未知或没有可归一的值。调用方需保留原值、来源和审核状态，先确认同一档案的字段含义，再传入已分类的值。标题、自由文本和未分类标签不参与。这里不读取商品库、不新增商品关系、不改变检索或账号权限。
