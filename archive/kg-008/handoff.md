# KG-008 交互式节点关系图

基线为 main 上的 [KG-007](../kg-007/handoff.md) 提交 `0509092`，浏览器与本机商品对照使用同一个 JP 发布版本 `kg6-b85fb163861eeef241f97691ac990b8146f1ac8a344b8d58f6ece3da2824afa0`。本单沿用 `GET /api/kb/graph`、原有账号门禁和品牌范围，未修改查询、知识库或索引。

## 从首页开始

运行 `python -m app.main`，在[问答首页](http://127.0.0.1:8787/)登录后点「图谱」，也可以直接打开[图谱页](http://127.0.0.1:8787/knowledge.html)。401 会清空结果和页面内的返回记录，登录链接通向原问答页。浏览历史只在当前页面内存里保留查询和筛选参数，返回时重新请求，所以发布新版本后应复核详情的「归属版本」。

1. 默认显示「裙撑」一跳，5 个节点、4 条边。切换两跳后为 7 个节点、12 条有向边。选「高亮路径」中的「裙撑 → 易混淆 → 内搭衬裙 → 对比 → 外搭罩裙」，可在关系列表核对两条边，在「两跳路径与逐跳来源」展开证据。
2. 按「类型」过滤，保留裙撑指向 A字撑、钟形撑的两条边。点「A字撑」把它设为新起点，再点「钟形撑」。连续两次「上一步」回到原来的类型筛选。点「仅释义」只看起点。术语之外的字段和设计元素只在当前图内查看详情。
3. 点「AP 粉色 JSK」，3 条档案可以逐条切换。「全部年份」选择 2021 年，只剩 Lovely Organdy JSK (2021 2nd Release)，与单独查询「AP 2021年粉色 JSK」的 slug 一致。点 Pink 可查看该档案的配色来源。年份选择只过滤已返回的集合，跨年重新查可修改输入框。
4. 输入「AP 1998年粉色 JSK」可复现零结果。只说明该快照无匹配记录。输入「AP 2025-2021年粉色 JSK」可复现条件错误。对截断、未知值、无来源字段和服务失败分别提示。

### 鼠标、触屏和键盘

- 单击或轻触节点。拖动节点可调整位置，拖动背景平移。加减按钮以 25 个百分点调整缩放，范围 50%–200%。中间百分比按钮恢复默认缩放和布局。手机上可平移查看第二层，或缩小看全图。
- 用 Tab 和 Shift+Tab 切换控件。查询框按 Enter 查询，按钮按 Enter 或空格激活。画布或节点获得焦点后用方向键平移，节点上按 Shift 加方向键移动 10 个图内像素。Esc 关闭术语目录。
- 悬停或聚焦节点可预览通往它的关系。在「高亮路径」中选定一条可保持高亮，选回首项取消。使用「文字列表」跳过画布，可从关系行或释义卡继续浏览。「证据」和「归属版本」可用键盘展开。

## 数据与部署

页面沿用 `style.css`，另有 [knowledge.html](../../app/static/knowledge.html)、[knowledge.css](../../app/static/knowledge.css) 和 [knowledge.js](../../app/static/knowledge.js)。随原 FastAPI 静态目录一起部署。使用原生按钮、SVG 和 Pointer Events，新增图形库依赖为 0 字节，无 CDN 或前端构建步骤。

- 图与关系列表使用同一组有向边。按节点 ID 区分实体，按起点、关系名、终点匹配路径。双向和多种关系分线绘制。KG-007 只为最短路径返回逐跳来源，其他边保留并标明无单独来源，不借用反向边证据。
- 商品图一次展示一条 slug，只绘制当前档案路径中有对应来源位置、值已知且未被拒绝的关系。档案列表保留当前筛选的全部记录及字段出处。不会从标题、货号或同品牌记录推断系列和发售版本。
- 新查询取消旧请求，迟到的旧响应不会覆盖新页面。版本为空时标出本机源文件模式。大图可在画布内部平移，长标题在节点内省略，详情和列表保留全文。

## 浏览器验收与截图

Windows，Python 3.13.12，Playwright 1.63.0，Microsoft Edge 159.0.4402.55。桌面视口 1440 × 960，移动视口 390 × 844，开启触屏模拟。截图保留页面顶部到详情末尾，长图会超过一个视口。两种宽度均未检测到页面横向溢出、受测节点相交或未捕获的页面异常。

| 场景 | 桌面 | 移动 |
|---|---|---|
| 裙撑一跳 | [1440](screenshots/1440-terms.png) | [390](screenshots/390-terms.png) |
| 两跳与完整版本 | [1440](screenshots/1440-two.png) | [390](screenshots/390-two.png) |
| 指定两跳路径高亮 | [1440](screenshots/1440-highlight.png) | [390](screenshots/390-highlight.png) |
| 按类型过滤 | [1440](screenshots/1440-filtered.png) | [390](screenshots/390-filtered.png) |
| 重新定位到 A字撑 | [1440](screenshots/1440-aline.png) | [390](screenshots/390-aline.png) |
| AP 粉色 JSK 限定 2021 年 | [1440](screenshots/1440-pink.png) | [390](screenshots/390-pink.png) |
| 零条档案 | [1440](screenshots/1440-empty.png) | [390](screenshots/390-empty.png) |
| 退出后再次访问 | [1440](screenshots/1440-expired.png) | [390](screenshots/390-expired.png) |
| 模拟长标题、截断、未知与缺证 | [1440](screenshots/1440-mock.png) | [390](screenshots/390-mock.png) |
| 模拟 503 | [1440](screenshots/1440-error.png) | [390](screenshots/390-error.png) |

**真实本机链路**　[浏览器脚本](../../scripts/smoke_knowledge.py) 用 SQLite 在线备份创建独立图谱副本，另建临时账号库，启动回环地址的 Uvicorn。通过首页注册和登录，通过真实退出接口撤销会话。核对图、文字列表与接口的节点 ID、有向关系、商品 slug 和字段。覆盖鼠标拖动、模拟触摸拖动、连线更新、平移、复位、缩放、路径高亮、目录、键盘跳转、返回、筛选、零结果、422 和 401。脚本关闭模型预热和后台队列，隔离目录不建问答索引，不调用模型。

**模拟链路**　在单独的浏览器上下文拦截图谱请求。两节点间构造三条有向关系，核对分线及高亮。用加载前立即执行的脚本让旧请求忽略取消，新响应展示后再放回旧 401。另测长标题、缺年份、无来源配色、截断和 503。正式快照没有触发截断。未验证实体手机、Safari、Firefox、生产部署、真实会话自然到期、屏幕阅读器和超大规模图的性能。

## 复跑

在仓库根目录准备好同一发布版本、Edge 和 Python Playwright。浏览器脚本要求新输出目录，复跑时换用未占用的运行号。以下记录本次执行的命令。

```powershell
node --check app/static/knowledge.js
python -m ruff check scripts/smoke_knowledge.py
python scripts/smoke_knowledge.py 测试/KG-008_20261218/06-browser/screenshots
python -m pytest
python -m eval.graph_eval --published --local
python -m eval.run --subset quick --min-recall1 0.66 --min-cite1 0.75
python -m eval.run --subset terms --configs baseline --min-recall1 0.85 --min-definition1 0.90
```

本机保留 `测试/KG-008_20261218/` 的 01 至 05。初次脚本在给 Playwright 绑定内建方法时退出，改用 Python 回调。另修正未执行的初始化函数，并在模拟请求后断言 `finishOld` 是函数。既有断言均保留。启动时设置 `PYTHONUTF8=1` 和 `PYTHONUNBUFFERED=1`，逐命令合并标准输出和标准错误，记录命令与退出码。浏览器用例异常会先尝试保存遮盖账号输入的失败截图，再抛出原异常供日志记录。

| 检查 | 结果 | 本机日志（相对上述测试目录） |
|---|---|---|
| Node 语法、增量 Ruff | 通过 | `06-browser/node.log`、`06-browser/ruff.log` |
| Edge 交互 | 两种宽度各 10 张截图，真实和模拟两组均通过 | `06-browser/browser.log` |
| 全量 pytest | 799 通过，Starlette 和 jieba 各一条依赖警告 | `07-gates/pytest.log` |
| 图谱专项 | 集合、路径、证据各 50/50，另有 7 组本机对照全部匹配，含预期空集 | `07-gates/graph.log` |
| quick | baseline 12 题，recall@1 和 cite@1 均为 0.917 | `07-gates/quick.log` |
| terms | baseline 13 题，recall@1 和 definition@1 均为 1.000 | `07-gates/terms.log` |

图谱、quick、terms 报告依次保存在本机 `eval/reports/` 下的 `graph-20261218-214049-956334`、`20261218-214050`、`20261218-214144`。均无跳题。BGE 加载提示 `embeddings.position_ids` 为 UNEXPECTED，未降级。图谱专项复核 KG-007 查询层，前端交互由独立的浏览器脚本验证。可选的通用 `scripts/smoke.py` 未运行，本单 HTTP 验收使用图谱专用脚本。未执行 KG-010。
