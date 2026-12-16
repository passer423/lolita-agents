# KG-001 术语扩充验收交接

KG-001-FIX 已通过复验，见[修复后验收](#kg-001-fix-修复后验收)。下文保留首次验收的记录。

基线为 `main` 上的 `8d1f962`（KG-002），包含 `3cd7ab5`（KG-003）。开工时工作区干净，`git fetch` 后本地与远端 `main` 无差异。`.env` 和上游目录可用。KG-002 校验得到 8 个风格、9 个面料、8 个柄图主题、9 个设计元素及 7 条术语链接。

正式词典从 38 条增到 100 条。新增词使用独立的 `term-<id>.md` 和 `#0` chunk，保留既有 JSK/OP 共用的引用。词典加载出 100 个唯一 ID、99 个不同的 `kb_ref` 和 127 条关系声明。扩充后的结构测试通过，覆盖引用文件、非空正文和可解析关系。新增正文按中文编辑释义、适用语境、已确认写法和出处组织，官方页面与档案各自用于其商品、词形或规则实例。

## 批次与索引

| 批次 | 范围 | 正式条数 | KB 入库文档 | 片段总数 | 新增或变更片段 | 当批 own 首引 | 当批合并首引 |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | 品类与配饰 | 38 → 59（+21） | 63 | 65 | 21 | 21/21 | 21/21 |
| 2 | 版型与工艺 | 59 → 80（+21） | 84 | 86 | 21 | 21/21 | 21/21 |
| 3 | 尺码与交易 | 80 → 100（+20） | 104 | 106 | 22 | 20/20 | 19/20 |
| 最终复跑 | 全部新增词 | 100 | 104 | 106 | — | 62/62（100%） | 61/62（98.4%） |

三批均运行 `python scripts/build_kb_index.py`，退出码为 0，后端为 Chroma / BAAI bge-small-zh-v1.5（512 维）。第三批额外更正了「背带装」和「围裙」的出处，因此共重编码 22 段。构建没有删除片段。新增清单、原始问题、期待引用与每次首引见 [定义检索记录](definitions.md)。

抽查复用 `eval.run` 的 `Retriever(online=False)`、`CONFIGS["baseline"]` 和 `merge_evidence`，逐条向三个核心通道问「标准名是什么」。own 首引和合并首引分别按 chunk ID 判定。首引位置是写作前的检索证据顺序，未验证在线模型生成的回答。最终合并误命中 1 条、未命中 0 条。报告保留命中私有通道的名称，省略其引用标识和正文。

- 「二手品相是什么」的 own 首引为 `term-secondhand-condition#0`，合并首引为 `real`。意图识别先匹配「二手」操作标记，使真实语料排在自有词条前。此项定义优先级仍待修复。
- 单元测试验证 `Cutsew` 与 `カットソー` 都解析到 `cutsew`，`waistcoat` 不会误匹配 `Waist`，`Waist Ties` 优先于较短的 `Waist`。另验证 `Underskirt` 与 `Overskirt` 的定义证据互相过滤，「内搭衬裙和裙撑有什么区别」返回两份正确词条。

## 待审与已知缺口

| 条目 | 说明 |
|---|---|
| 蕾丝 / Lace | 延续 KG-002 的待消歧状态。需要商品字段明确织物或饰边语义。 |
| Ribbon | 延续 KG-002 的待消歧状态。需要区分丝带、结饰与图案，再绑定写法。 |
| 袖口围的外文写法 | 暂只登记中文。需核对日牌尺码表用字及字段是否表示一周、单面宽度或拉伸上限。 |
| 8653 引用标签 | 六份正文把 Metamorphose 8653 的出处标签写成「圆领衬衫」，该链接的商品标题为 *Elbow Sleeve Square Neck Frill Blouse*。停在单测失败点，待更正标签并重建索引。 |
| 二手品相的合并首引 | 复盘「二手」操作意图和定义意图的优先级，保留真实二手求助题的原有排序场景。 |

待消歧项、品牌简称、同义写法和 KG-002 受控值未另计为正式词条。「黑lo」「白lo」仍按原规则排除。

## 检查与发布状态

| 命令 | 结果 |
|---|---|
| `git status --short --branch`、`git fetch`、`git rev-list --left-right --count main...origin/main` | 开工干净，差异 0 / 0 |
| `python -m app.agent.ontology` | 通过 |
| `python scripts/build_kb_index.py` | 通过三次 |
| `python -m ruff check tests/test_terms.py` | 通过 |
| `git diff --check` | 通过 |
| `python -m pytest` | 711 通过，2 失败。见下文 |
| `python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75` | 未运行，未验证 |
| `python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90` | 未运行，未验证 |

`tests/test_kg.py::test_shared_ref_keeps_both_nodes` 和 `tests/test_ontology.py::test_term_links_keep_original_references_and_count` 均在术语数断言 `== 38` 处失败，实际为 100。续做时应更新这两个测试的固定计数前提，同时保留它们对共享引用和受控词表链接的检查。由于本单要求检查失败时停下报告，未暂存、提交或推送，未建 PR。索引留在本机 `data/`。

## 复现合并首引

在仓库根目录使用最终本地索引。可将下例替换为检索记录中的任一道题。示例只打印自有词条引用或非自有通道名称。

```python
from app.agent.channels import CORE_CHANNELS, question_intent
from eval.run import CONFIGS, Retriever, merge_evidence

question = "二手品相是什么"
config = CONFIGS["baseline"]
retriever = Retriever(online=False)
channels = {}
for channel in CORE_CHANNELS:
    evidence, error = retriever.recall(channel, question, config)
    if error:
        raise RuntimeError(error)
    channels[channel] = evidence

merged = merge_evidence(channels, [], config["merge"])
print(question_intent(question), channels["own"][0]["ref"], merged[0]["channel"])
# operational term-secondhand-condition#0 real
```

## KG-001-FIX 修复后验收

工作基线为 `8d1f962`。保留首次验收的报告和试验目录，直接在已有 100 条术语上修复。测试按声明核对词典数据，继续检查 JSK 和 OP 的独立实体与共享引用、词表实体隔离与关系证据，以及正式词条至少 100 条的里程碑。

纯定义问句的主体需完整匹配一个已有释义引用的词条。同一句还包含购买建议或其它交易求助时，沿用原操作意图优先级。修正胸围、袖口围、平铺测量、袖长、方领口、松紧伸缩范围六篇正文的出处标签。复核其余新增词条中含具体商品名的出处，未发现同类标题错配。 [Metamorphose 官方商品页](https://metamorphose.gr.jp/en/product/8653)

| 检查命令 | 结果 |
|---|---|
| `python scripts/build_kb_index.py` | 104 份入库文档，106 个片段，重编码 6 个，删除 0 个 |
| `python -m pytest` | 722 通过，2 条依赖警告，0 失败 |
| `python -m ruff check app/agent/channels.py tests/test_kg.py tests/test_ontology.py tests/test_terms.py` | 通过 |
| `python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75` | 通过，12 条，recall@1 0.917，cite@1 0.917。本地报告 `eval/reports/20261217-011352/` |
| `python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90` | 通过，13 条，recall@1 1.000，definition@1 1.000。本地报告 `eval/reports/20261217-011505/` |
| `python 测试/KG-001_20261217/01/probe.py final` | 新增词 62 条，own 首引 62/62，合并首引 62/62，误命中及未命中均为 0 |

Quick 和 Terms 与最近一次本地同子集基线 `20261217-003530`、`20261217-003626` 逐题比较，baseline 的通道内与合并视图各题评测状态、正确证据排名及定义评分都一致。Quick 的交易求助样例 `real-11` 仍为合并第 1 名。单测同时验证「二手品相是什么意思？这条二手裙该不该买？」仍为操作意图。

新增词对照中，唯一变化是「二手品相是什么」从 `operational` 改为 `definition`，合并首引由 `real` 改为 `term-secondhand-condition#0`。上文的复现代码当前输出为 `definition term-secondhand-condition#0 own`。 [修复前后逐条记录](definitions.md)
