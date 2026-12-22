# KG-010 图谱质量统计

在仓库根目录运行。命令只读取图谱、构建输入和指定的逐题结果，不发布、不回滚、不请求模型，不打开账号库。输出为新目录中的 `quality.json` 和 `report.md`。省略 `--out` 时使用 `eval/reports/quality-时间戳`。已有目录不会覆盖。

```powershell
python -m eval.graph_quality
python -m eval.graph_quality --results archive/kg-009/results.jsonl
python -m eval.graph_quality --results archive/kg-007/results.jsonl
```

上面依次为当前图、附带旧版查询基线、附带 KG-007 查询结果。归档明细是合成题的历史记录。验收当前代码时请先运行 `python -m eval.graph_eval --published --local`，把新目录下的 `results.jsonl` 传给 `--results`。本机对照另见同目录的 `report.md`。有关固定题集和输入版本的约束见 [KG-009](../archive/kg-009/handoff.md)。

## 对照两次发布

```powershell
python -m app.agent.kg_build history
$previous = Read-Host '从 history 选择要对照的旧版完整 ID'
python -m eval.graph_quality --previous $previous
```

以当前生效版本为新版。历史 ID 按首次写入排序，回滚后末项可能并非新版。两版在同一个只读事务内取出，沿用 [KG-006](kg-build.md) 的校验。历史材料只能核对回放载荷，没有第二套活动表可作完整性检查。两版要求同库、同品牌范围、同契约和模式。可用 `--data-dir`、`--content-dir` 指定本地根目录。词库模式加 `--terms-only`，指向同一数据根下的独立词库，商品指标不适用。

- 数量差在 `comparison.entity_types` 和 `comparison.relations`。字段差在 `comparison.fields`，按覆盖率变化绝对值降序，同幅度按变动档案数降序、字段名升序。变化量为（当前覆盖率 − 历史覆盖率）× 100，单位为百分点。
- 各版各算分母，新增和移除档案按该字段是否有值分列。共有 slug 再区分补齐、丢失和采用值改变。仅观察行或来源变化且采用值相同时不列入字段变化。已核验且无变化为 `[]`，无可用比较为 `null`。
- 每个变化字段按 slug 排序取前 3 个摘要。核对样本时在本机对该版本商品键计算 `hashlib.sha256(slug.encode("utf-8")).hexdigest()[:16]`，匹配后按 [KG-005](kg-lolibrary.md) 查同一键的字段来源。摘要只是定位提示，遇到碰撞核对全部候选。报告不含标题、原属性、问题正文、原链接或本机绝对路径。

## 如何读结果

| JSON 字段 | 依据与限制 |
|---|---|
| `technical.snapshot` | `verified` 使用与 verify 相同的检查。缺库、无活动版本为 `missing`，校验失败为 `invalid`。两种情况下 `content` 均为 null。 |
| `technical.inputs` | `matched` 或 `different` 比较当前预检和生效版本。商品文件未安装为 `not_installed`，商品导入或对账失败为 `import_failed`，其他预检失败为 `precheck_failed`。存在独立可核验的旧图时仍只按旧图计数。 |
| `inputs` | 源文件每次重新预检。只统计成功预检的受控词表待消歧名称与范围内原始重行。KG-006 回放材料未保存这些明细。相同重行可不改变图版本，核对原文件还需看 `files_sha256`。 |
| `content` | 各项用 count / total，比例 rate 为 0–1，零分母为 null。实体、原始边、孤立、别名、来源、重复和字段的分母及排除规则见[报告](../archive/kg-010/report.md)。字段缺失只说明档案无采用值。来源覆盖衡量可定位性，不能推断真实性或授权。 |
| `evaluation` | 比对冻结金标、唯一题号、分类和快照标签，用实际集合、路径、引用重算三项分数。缺数据单列并排除，异常保留。多返回商品、异常属性路径、预期引用缺失或不符均列题号，可重叠。不能据此判定生成回答忠实度。 |
| `technical.history`、`evaluation.status` | 未提供对应参数显示 `not_requested`，不视为通过。 |

退出码 0 表示已完成指定统计。旧版能力不足可以成功生成报告，报告内仍会标明未通过。读库或预检失败、源版本不符、指定材料无法核验、缺数据跳题、逐题程序异常或输出失败返回 1。命令行参数错误返回 2。检索门禁和是否发布见[整体验收](../archive/kg-010/handoff.md)。

## 四条档案手算

下面是本机实际运行的 PowerShell 样例。复跑时改用未占用的运行目录。只在新目录里构建两版合成图，复用 KG-009 的词典与品牌。也可以运行 `python -m pytest tests/test_graph_quality.py -k four_records` 做自动核对。

```powershell
$demo = '测试/KG-010_20261222/12-repro'
$env:PYTHONUTF8 = '1'
$versions = @'
import json
import sys
from pathlib import Path
from app.agent.kg_build import run
from app.config import AppSettings
from eval.graph_cases import FIXTURE

root = Path(sys.argv[1])
root.mkdir(parents=True)
app = AppSettings(content_dir=FIXTURE / "content", data_dir=root / "data",
                  brand_scope="jp", _env_file=None)
app.lolibrary_dir.mkdir(parents=True)
def write(name, rows):
    (app.lolibrary_dir / name).write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")
write("catalog.jsonl", [
    {"slug": s, "brand": "AP", "category": "JSK",
     "url": "https://lolibrary.org/items/" + s} for s in "abcd"
])
for colored in ("abc", "ab"):
    write("details.jsonl", [
        {"slug": s, "ok": True, "colors": ["Pink"] if s in colored else []}
        for s in "abcd"
    ])
    print(run("build", app)["build"]["version"])
'@ | python - $demo
if ($LASTEXITCODE -ne 0) { throw "合成构建失败" }
python -m eval.graph_quality --data-dir "$demo/data" --content-dir eval/fixtures/kg009/content --previous $versions[0] --out "$demo/quality"
```

两版各有四个 JP 档案。第一版 a、b、c 有配色，第二版只有 a、b。预期覆盖率从 3/4 变为 2/4，缺失率从 1/4 变为 2/4。报告中 `colors.delta_pp` 为 −25，丢失样本 c 的摘要为 `2e7d2c03a9507ae2`。本次实测的两版 ID 与样本保存在[验收数据](../archive/kg-010/acceptance.json)的 `sample` 中。
