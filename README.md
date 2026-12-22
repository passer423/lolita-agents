# lolita-agents

Lolita 垂直领域的问答 agent：**多路召回 → 生成回答 → 关注项更新通知**。跑在你自己机器上的本地优先 Web 应用（单页聊天）。

核心流程：每次提问并行召回**自有知识库 / 真实语料 / Lolibrary 档案**三个核心通道，召回结果合并后由 planner **一次判断**要不要追加**小红书 / 微博 / 网页搜索**三个实时通道，最后交给 writer 生成带 `[n]` 引用的回答。

编排层用 **LangGraph** 的 `StateGraph` 实现（[ADR-0002](docs/adr/0002-用LangGraph编排多路召回.md)）；召回层坚持**一源一通道、互不混写**（[ADR-0001](docs/adr/0001-多路召回一源一通道.md)）。

## 线上访问

线上演示已部署在 **<https://lolitaagent.online>**：80 端口收到请求会 301 跳到 443，证书为 Let's Encrypt，直接用浏览器打开即可。本地开发与自部署仍按下文「快速开始」跑在 `http://127.0.0.1:8787`。

## 项目快照（2026-11，全量数据见「评测口径」）

| 维度 | 数字 |
|---|---|
| 评测金标 | 60 条（52 条离线可跑：own 18 / real 26 / lolibrary 8） |
| 检索 recall@1 / MRR / cite@1 | 0.904 / 0.925 / 0.923（merged，n=52） |
| 答案层 faithfulness | 1.000（23/23，LLM 裁判，见 `eval/answer_eval.py`） |
| 测试 | 477 用例，`app` 包语句覆盖率 87% |
| 索引规模 | real 14314 chunks / 6518 帖；检索 P50：own 7.4ms、real 41.5ms |
| 质量门禁 | quick / terms / quick-offline（CI）+ 每日真实 BGE workflow，金标做过变异测试验证 |

检索、合并、生成三层都有对应指标和门禁；消费级延迟（进程内检索 P95 < 120ms）与本地优先（不依赖托管服务）同时成立。复现命令：`python scripts/bench_numbers.py`、`python eval/answer_eval.py`、`python -m pytest --cov=app`。

![问答演示：多路召回 + 引用编号 + 召回过程/参考来源面板](docs/assets/demo-answer.jpg)

## 六个召回通道

| 通道 | 来源 | 时机 | 是否落盘 |
|---|---|---|---|
| `own` | 自有知识库 `content/kb` | 每次并行 | 入索引 |
| `real` | 上游真实语料索引 | 每次并行 | 入索引 |
| `lolibrary` | Lolibrary 档案 `data/lolibrary/catalog.jsonl` | 每次并行 | 入缓存（可重建） |
| `xhs` | 小红书（Playwright 或 Spider_XHS，可选） | **默认关闭**：代码与配置保留，`XHS_ENABLED=true` 才启用 | 否（临时证据） |
| `weibo` | 微博实时（网页搜索限定微博域） | planner 按需追加 | 否（临时证据） |
| `web` | 网页搜索（博查 / 智谱，可选） | 官网/微博都没拿到证据时才兜底（`WEB_FALLBACK_TIMEOUT=6` 秒硬超时） | 否（临时证据） |

**品牌范围**默认 `BRAND_SCOPE=jp`：`content/brands.json` 里的国牌条目、`content/dress/aliases.json` 的国牌译名、`xhs_account` 登记都保留，但不参与识别与检索；`BRAND_SCOPE=all` 才恢复国牌路径。评测集不删题，`scope=cn` 的条目跳过并单独列出命中条数，不计入通过率分母。

实时通道的结果**只作本次回答的临时证据**，不落盘、不入索引。每条证据带 `channel` 来源 + 原始链接。

`lolibrary` 通道做的是**关键词匹配**，不是语义检索：只认品牌（`AP` / `Baby` / `BTSSB` / `AATP` / `IW` 等缩写，以及「安琪」「海盗」「无辜世界」这类中文叫法，见 `app/agent/channels.py` 的 `BRAND_ALIASES`）、货号和拉丁词。中文系列名通过 `content/dress/aliases.json` 的译名表或模型兜底还原；未覆盖的社区叫法查不到就是空。

档案不被 git 跟踪（`data/`），换机器后按品牌重建：

```bash
python scripts/import_lolibrary.py --brand angelic-pretty --brand baby-the-stars-shine-bright \
    --pages 2 --no-detail --write
```

## 裙子档案工具

问到某条具体裙子时，`dress` 工具会先识别品牌与地区，再按地区选来源：

| 识别结果 | 查询 |
|---|---|
| 日牌 | Lolibrary 档案（本地优先；字段不全时在线补条目详情；不补查社媒） |
| 国牌 | 小红书 + 微博（默认 `BRAND_SCOPE=jp` 时不识别，`all` 才生效） |
| 未识别 / 其他地区 | 两边都查，并明确标「地区未识别」 |

识别顺序：商品编号 → 档案标题/中文别名 → `content/dress/aliases.json` 系列译名（如「皇家千层公主」→ Baby 的 Mille-feuille Royal pour la Princesse、「甜心梦幻拿铁」→ Sweetheart Dreamy Latte）→ `content/brands.json` 品牌别名；以上都没命中时，**让模型兜底识别中文名**，再用 Lolibrary 搜索校验品牌与标题。系列译名支持一字容错（皇/黄这类同音误写）；只写名字、不带价格/发售等词也会先查别名、再交给模型。品牌表与译名表都在 `content/` 下，可手动补——模型对冷门社区叫法不稳定，常用名字仍应优先补进别名表。

别名和模型之间还有一层**拆词检索**：`content/dress/glossary.json` 把中文意象拆成英文词（甜心→sweetheart、梦幻→dreamy、拿铁→latte），拼 1-2 个候选去 Lolibrary 搜，标题 token 对得上才算命中；仍不中且配置了 `SEARCH_ENABLED` / `XHS_ENABLED`，再用中文名搜网页/小红书，从结果里抽英文系列名回 Lolibrary 校验。搜索结果只作线索，最终字段仍以 Lolibrary 档案为准；召回过程里会显示「关键词检索 / 网页反查 → 命中 / 未命中」。

校验通过后，映射会写入 `data/dress/learned_aliases.json`（运行时缓存，不进 git），下次同一叫法直接离线命中。没通过校验的结果会明确标「模型识别，未在 Lolibrary 档案中核实」，不冒充档案事实；删掉这个缓存文件即可重置学到的别名。

返回字段：品牌、地区、发售年份、发售价、款式、配色、来源链接。档案来源的价格按发售价记录，直接陈述；小红书/微博抽出的价格、日期、配色一律标「网友提到，未核实」；多来源冲突时并列说明，不替用户拍板。

## 快速开始

```bash
# 0) 装依赖
python -m pip install -r requirements.txt

# 1) 配置
copy .env.example .env

# 2) 建自有知识库索引（依赖上游 lolita-rag）
python scripts/build_kb_index.py

# 3) 起服务
python -m app.main            # http://127.0.0.1:8787
```

没有 `LLM_API_KEY` 时，`/api/chat/status` 会明确禁用聊天，`/api/chat` 返回 503。补查通道（xhs / weibo / web）按 `.env` 里各自开关与凭据决定是否可用，缺了就跳过、不猜数据。

页面顶栏的展示名由 `APP_DISPLAY_NAME` 控制（默认 `lolitaagent`，显示为「lolitaagent · 用户名」），只影响前端文案；实际调用仍由 `LLM_MODEL` / `LLM_MODEL_CHEAP` / `LLM_MODEL_STRONG` 决定，`/api/chat/status` 的 `model` 字段与日志里的模型标识都保持真实值。

## 知识库索引与上游路径

`own` 与 `real` 是**两份独立索引**，状态必须分开看：

| 索引 | 位置 | 谁建 |
|---|---|---|
| `own` | `DATA_DIR/kbindex`（默认 `data/kbindex`） | 本仓 `python scripts/build_kb_index.py` |
| `real` | 上游 `lolita-rag/data/index` | 上游 `python scripts/build_index.py --source raw`（或它自己的 `daily_update` / `sync_brands`） |

`LOLITA_RAG_ROOT` 必须指向一个**固定的** lolita-rag checkout。不要填临时工作目录（例如 `...\temp_xxx\...`）：目录被清理后 `real` 与自有索引的构建都会失败，而报错看起来像代码故障。换机器或挪目录后按这个顺序做：

1. 改 `.env` 的 `LOLITA_RAG_ROOT`；
2. `python scripts/build_kb_index.py --rebuild` 重建自有索引；加 `--notify` 会顺带通知正在跑的服务重载；
3. 起服务后看 `GET /api/health`：每份索引的 `ready` / `chunks` / `built_at` / `error` 都在这里（公开探针，不用登录）；更细的 `GET /api/kb/status` 需要登录后查看；
4. 不想重启服务时 `POST /api/kb/reload` 手动重载（`build_kb_index.py --notify` 自动做这一步）。

`real` 是可选的：上游没有索引时该通道返回空，不影响其它通道；但 `own` 的构建本身也依赖上游代码，所以 `LOLITA_RAG_ROOT` 不能省。

## 结构

```
lolita-agents/
├── app/
│   ├── config.py          应用配置（DATA_DIR / 召回与补查开关）
│   ├── bridge.py          ★ 与上游管线的桥：search_kb（own）/ search_real（real）双索引
│   ├── db.py              SQLite：accounts / sessions / 对话线程 / follows / meta
│   ├── accounts.py        用户名账号、scrypt 密码哈希、cookie 会话与全站账号门禁
│   ├── main.py            FastAPI 入口（auth / chat / follows / kb 路由 + 静态挂载）
│   ├── agent/             ★ LangGraph 编排 + 召回 + 规划 + 写作
│   │   ├── graph.py         StateGraph：核心通道扇出 → route → 补查扇出 → answer → verify
│   │   ├── channels.py      六通道统一入口 recall(channel, question, ctx)
│   │   ├── dress.py         裙子档案识别（品牌/译名/字段抽取）
│   │   ├── planner.py       单次规划：判断补查通道 + 提取检索词（JSON-in-text）
│   │   ├── writer.py        生成回答 + 引用编号
│   │   └── trace.py         轨迹落盘
│   ├── services/          web_search / xhs_search / xhs_spider / imagefetch /
│   │                      follow_watch / lolibrary_online
│   ├── routers/           chat（问答与对话）/ follows（关注项）/ kb（索引状态与重载）
│   └── static/            index.html + chat.js（单页聊天，零依赖）
├── content/kb/            ★ 自有知识库（纯文本 md，进 git）
├── data/                  ← 不进 git，运行时数据（kbindex / lolibrary / app.db / traces）
├── scripts/
│   ├── ingest_kb.py       md → posts.jsonl（喂给上游）
│   ├── build_kb_index.py  调上游 build_index
│   ├── import_lolibrary.py Lolibrary 档案 → catalog.jsonl
│   ├── probe_search.py    排查「这条为什么没召回」（直连实时通道，不读索引）
│   ├── smoke.py           端到端冒烟（需服务已启动）
│   ├── smoke_encoding.py  请求体编码冒烟（自己起 uvicorn，验乱码体 422 + UTF-8 能召回）
│   └── xhs_search.py      小红书浏览器自动化（--login / --query）
├── docs/adr/              架构决策记录
└── tests/                 pytest（agent / 接口）
```

## 编排（LangGraph）

```
START ──fanout──▶ own ─┐
             ├─▶ real ─┼──▶ route ──(有补查)──fanout──▶ official ─┐
             └─▶ lolibrary┘                              ├─▶ weibo ──┼─▶ web_gate ─(都空才补)─▶ web ─┐
                                                          └───────────┘                                  ├─▶ answer ─▶ verify ─▶ END
                                                                     (没补查直接 answer)
```

- 核心通道每次提问都并行召回；`Send` 在条件边函数里扇出（图节点里返回 `Send` 会报 `InvalidUpdateError`）。
- 补查决策走**关键词规则**（`planner.plan_channels`）：不看召回结果，只看问题命中了哪类实时意图。模型只负责把问题压成检索词，且默认不补查时一次都不调用；它挂了也不影响补查。
- 护栏：`recursion_limit` 兜底步数；图里**没有回边**，每个通道最多召回一次；`answer` 无证据直接拒答；引用越界时非流式降级成逐字摘录，流式**就地标出越界编号**（不打断阅读，答案留在原地）。
- **整体预算**：`AGENT_DEADLINE`（默认 60s）包住整轮召回 + 写作。单通道各有超时（搜索 urlopen / 小红书子进程 / LLM 客户端），但总预算才是「最坏两分钟」的护栏：到点返回已查到的证据 + 「部分通道超时」说明，不报 500。
- 整体预算的已知取舍：`graph.invoke()` 是同步阻塞的，Python 无法从线程外取消它；超时后工作线程会继续跑到各通道自己的超时收尾（线程泄漏）。本地单机、一次问答一个线程可以接受（泄漏线程不写响应、不影响后续请求）；将来若做多租户 / 高并发，必须换成可取消的执行方式（子进程或原生 async）。

### 证据分源（一源一通道在结果层的落地）

每条证据带 `source_kind`，写作按效力分两块渲染：

| source_kind | 来源 | 写作用法 |
|---|---|---|
| `own_content` | 自有知识库 | 可作规范 |
| `third_party` | Lolibrary 档案 | 可作事实（价格按发售价记录） |
| `realtime` | 小红书 / 微博 / 网页搜索 | 时效信息可用，须标来源 |
| `upstream_ugc` | 上游采集的微博发言 | **只能写「有网友提到」，不得当规范** |

排序也是三级规则（本次补查的通道 → 来源效力 → 通道顺序），不是跨通道相关性打分——BM25 / 向量相似度 / 搜索排序是三套量纲，没法合成一个分。

合并层（`graph._normalize`）同时做三件事：

- **去重**：同一 URL（忽略锚点与末尾斜杠）或同一 `ref` 只留一条；两者都没有的条目不合并——没有稳定标识时强行合并会误删不同档案。
- **保留更强版本**：同一条被多个通道抓到时，留下 `source_kind` 效力更高的那版（自有内容 > 第三方档案 > 实时 > 网友发言）。
- **限量**：合并后最多 `EVIDENCE_MAX_ITEMS` 条（默认 12，`<=0` 不限制）。补查通道**整体豁免**——它们是用户这个问题才触发的，允许略超上限，不能被核心通道的长列表挤掉。
- **正文窗口**：单条证据默认截到 `EVIDENCE_TEXT_LIMIT`（300 字）。定义/对比/搭配、洗护/安全类问题的结论常在后半段，放宽到 `EVIDENCE_TEXT_LIMIT_LONG`（默认 700）；其余问题保持默认，避免整体 prompt 变贵。

### real 通道为什么只认向量路

`real` 只保留 `retriever` 含 `vector` 的命中（纯 BM25 命中 = 字面重合，不构成「语料里有答案」），`TOP_K` 默认 1。进上下文的片段再收紧到 **1 条、正文 220 字**（只影响喂给 writer 的证据长度，不改召回与排序）。这条保守策略做过一次 20 条代表性问题（16 条 real 金标 + 4 条同类问题）的对比：严格（k=1 + 向量路）在 16 条金标上 **0 条空召回**；放宽到「k=3 + 含 BM25」只在空召回时补上关键词重合的噪声——问「AP 茶会限定二手现在什么价」捞到「来茶会舞一曲」的视频描述，问「国牌大码现货有哪些推荐」捞到「急收大码」的出物帖，都不是答案。结论：**保留严格策略**，不为空召回放宽；真实语料是他人发言，宁可漏也不把道听途说当事实。

## 模型分级路由（默认关闭）

写作层可以按问题类型在便宜档 / 强档之间切换（`MODEL_ROUTING_MODE=auto`），但**默认不开**：

- `cheap`（默认）：所有写作都走 `LLM_MODEL_CHEAP`（留空回落 `LLM_MODEL`）。
- `auto`（实验开关）：洗护/安全题、以及只给了品牌 + 长英文名的稀薄档案题走强档；其余走便宜档。
- `strong`：强制强档，只用于对比实验。

14 题固定题集、同一份证据快照、三档各跑一遍（2026-11，DeepSeek 公开价：chat 0.002/0.008、reasoner 0.004/0.016 元/1K token）：

| 模式 | 每题金额 | 相对 cheap | 句子引用率 | 答案有支撑 | 平均输出 token |
|---|---|---|---|---|---|
| cheap | 0.003527 元 | 1.00x | 82.6% | 14/14 | 99.6 |
| auto | 0.006725 元 | 1.91x | 73.1% | 13/14 | 222.7 |
| strong | 0.010757 元 | 3.05x | 85.1% | 14/14 | 324.9 |

结论：强档在洗护提示和「档案没写」的诚实度上更好，但整体引用指标只 +2.5pp、成本 3 倍；auto 因把 5/14 题送去强档，成本 1.91x 反而拉低了引用率（免责句通常不带引用）。按「质量可测提升 + 成本 ≤1.3x」的标准，**auto 不划算，默认保持 cheap**。完整逐题回答与误判清单在 `eval/forensics/routing-cost/`。

注意：`deepseek-reasoner` 的推理 token 也计入 `WRITER_MAX_TOKENS`。上限太小（如 600）会先把预算烧在推理上，正文被截断甚至为空；已改为可配置、默认 1800。

## 关注项：页面内检查（形态甲）

- 存储：`follows`（账号 + 关键词 + 来源 + 上次快照）与 `follow_events`（更新事件 + 未读标记），全部按 `account_id` 隔离；旧的无归属行保留但任何账号都查不到。
- 入口：**不固定展示、不提供手动新增**。只有当用户问的是未发售 / 预约中的裙子，回答下方才会出现「持续关注」提议（`follow_suggestion`：问题命中交易/上新意图 + 问题或证据含预约/发售字眼）；用户点按钮才建关注项，面板也才出现。
- 触发：**每天第一次打开页面时自动检查一次**（本地日期记在 localStorage），页面一直开着也不会重复请求；随时可手动「检查更新」。**后端没有常驻定时任务**，页面关掉就停——这是形态甲的明确取舍，不假装实时。
- 判定：第一次检查只记基线；之后新增 / 内容变化 / 减少各写一条事件。
- 通道不可用 **≠** 没有更新：不写事件、不覆盖基线，界面显示原因（与「skip 不是 empty」同一条纪律）。
- 接口：`GET/POST /api/follows`、`DELETE /api/follows/{id}`、`POST /api/follows/check`、`POST /api/follows/events/read`。全部要求登录，只返回/操作当前账号的关注项。

## 账号与对话

- **注册 / 登录**：`POST /api/auth/register`、`/api/auth/login`、`/api/auth/logout`，`GET /api/auth/me`。用户名 + 密码，密码只存 `hashlib.scrypt`（每用户随机 salt，格式 `scrypt$N$r$p$salt$hash`），不存明文、不做可逆加密。用户名 3–32 个字符，只允许中文、字母、数字、`_` `-` `.`，且至少含一个非符号；比较不分大小写，登录失败统一提示「用户名或密码不正确」。
- **登录态**：服务端会话。cookie `lolita_session` 是随机 token，库里只存其 SHA-256；`HttpOnly` + `SameSite=Lax`，HTTPS（或 `X-Forwarded-Proto: https`）时加 `Secure`。绝对有效期 30 天，刷新页面不用重登；登出或过期后服务端删/拒掉该 token，接口返回 401。
- **门禁**：默认拒绝。除 `/api/health`、`/api/chat/status` 与 `/api/auth/*` 外，所有 `/api/*` 都由 `AccountGate` 中间件校验 cookie，未登录直接 401；不是前端藏按钮。
- **多对话**：`GET/POST /api/threads`、`GET /api/threads/{id}/messages`、`DELETE /api/threads/{id}`。标题取首问摘要（折叠空白、截 30 字）。流式请求第一帧返回 `{"type":"conversation","id":...}`，前端据此把新对话挂到侧栏。
- **上下文**：带 `conversation_id` 的请求从该线程取最近 `HISTORY_FETCH_MESSAGES`（12 条，约 6 轮）；缩写扩展看 6 轮、检索词改写与裙子识别看 4 轮，写作阶段再按 `MAX_HISTORY_TURNS`（8 条）收窄。服务端不会跨线程/跨账号取历史。显式传 `history` 仍兼容，但新前端不再传。
- **编号**：落库与回填都会剥掉 assistant 内容里的 `[n]`——编号只在单轮内有效。
- **只落最终回答**：流式回答中途断开时不写库，半截回答不会进入下一轮上下文。
- **保留与清理**（`data/app.db`，WAL）：
  - 每账号保留最近 20 个对话，每对话保留最近 100 条消息；
  - 全库最多 500 个对话，超过按 `updated_at` 删最旧；
  - 90 天未更新的对话在启动时、以及写入后节流（≥5 分钟一次）清理；
  - 过期登录会话删除，每账号只留最近 10 个会话；
  - `DELETE /api/chat/history` 可清一个对话（带 `conversation_id`）或本账号全部对话，不影响关注项。
- **开销**：账号行约 200 B；登录会话行约 200 B（每账号 ≤10）；一条消息按 1–2 KB 估，单账号上限 20×100 条 ≈ 2–4 MB，全库上限 500 个对话 ≈ 50–100 MB（含 WAL 的临时膨胀）。SQLite 每请求开关连接，常驻内存主要是页缓存（默认几 MB），不随账号数线性增长。
- **旧数据**：早期全局 `conversations` 表与 `follows.account_id IS NULL` 的行保留在库里，代码不再读写，也不会展示给任何账号。schema v5 的 `accounts.email` 列已改名为 `username`（只改列名、旧值不动）：若线上曾用邮箱注册过，把原邮箱整串填进「用户名」即可登录，密码和归属数据都不变；没有邮箱字段仅供展示的兼容层。
- **未做**：找回密码、第三方登录、账号注销、管理后台。注册是开放的，公网部署请用 nginx 限制 `/api/auth/register` 与 `/api/auth/login` 的频率。
- **nginx 限流**：`deploy/nginx/limits.conf` 新增 `auth_req`（登录/注册 5r/m/IP，`burst=3`，超出 429）；`/api/chat` 仍是 1 并发 + 6r/m/IP。对话列表、切换、删除走 `/api/threads`，不吃聊天配额。多个账号共用一个出口 IP 时共享配额（2C2G 上这是保护内存的取舍）；演示多人同网时可把 `limit_conn` 调到 2、`rate` 调到 12r/m，代价是内存翻倍。

## 边界与纪律

- **微博 UGC 与自有内容永不混用。** `real` 语料只进索引、不落盘、不对外。
- **实时通道结果不入索引。** 小红书 6 小时缓存只是避免同一 query 反复启动浏览器。
- **没证据不许作答。** 召回为空时直接拒答，不猜。
- 本服务**不读上游 `.env`**（构造上游 `Settings` 时 `_env_file=None`）。

## 测试

```bash
python -m pytest tests/ -q
```

`tests/conftest.py` 把 `DATA_DIR` 指到 `tests/.data` 并关闭 LLM / 搜索 / 小红书，**绝不碰真实 `data/`**。

### 评测口径

`python -m eval.run` 是**进程内**调用 `graph.run`，直接传 Python 字符串，不经过
HTTP 序列化。真实 uvicorn 下用正确的 UTF-8 请求，召回与答案与进程内一致
（同一份索引实测 own 1 条 + real 1 条，答案带引用）——所以 recall@1 / cite@1
这组数字对「服务进程内的检索与回答」成立，**唯一不覆盖的是 HTTP 传输层的
请求体编码**：非 UTF-8 客户端（如 PowerShell 5 的 `Invoke-WebRequest` 直接传
字符串体）会把中文替换成 `?`，服务端无从还原。这种形态现在由 `ChatIn` 的
校验直接返回 422 并说明原因，不再伪装成「知识库没有内容」。
`scripts/smoke_encoding.py` 用真实 uvicorn 复核这条链路（不进 CI，理由见脚本注释）。

### 多路召回消融（subset=all，n=52，merged 视角）

| 配置 | 含义 | recall@1 | recall@10 | MRR | cite@1 |
|---|---|---|---|---|---|
| baseline | hybrid 召回 + 向量路过滤 + 合并层（默认） | 0.904 | 0.962 | 0.925 | 0.923 |
| real_all | real 通道不过滤纯 BM25 命中 | 0.904 | 1.000 | 0.944 | 0.923 |
| merge_none | 无合并层（直接拼接） | 0.769 | 0.962 | 0.821 | 0.769 |
| merge_round_robin | 合并层换成轮询合并 | 0.769 | 0.962 | 0.865 | 0.769 |

读法：合并层贡献 recall@1 +13.5pp（0.769→0.904），是承重部件；real 的向量路过滤是保守取舍（recall@10 可到 1.000，但默认配置宁漏不错）。`python scripts/make_ablation_table.py` 从最近一次全量报告重新生成。

### 答案层 faithfulness

检索指标只问「找没找到」；`python eval/answer_eval.py` 补生成层：对带内容契约的金标跑完整问答（真实 writer），LLM 裁判逐句判断答案的事实性陈述是否都被证据支撑（诚实拒答算有据）。2026-11 全量 23 条：**faithfulness = 1.000（23/23）**——初测 0.913（21/23）暴露的两条真缺陷（价格差价归因超出证据、多套件价格数字张冠李戴）已通过收紧 writer 提示词修复并回归验证。需要在线 LLM，离线明确失败不降级。

**CI 绿不代表检索质量。** PR 里的 `offline-eval-gate` 只是结构性冒烟：托管 runner
没有 real / lolibrary 两份不进 git 的索引，这一步用 hash 向量重建 own 索引，只跑
quick 里 4 条 own，验证金标格式、索引可建、own 管线不断。真实检索质量由本机
quick / terms 门禁（本节上面的命令）保证；`.github/workflows/eval-daily.yml` 可以在
有数据、能下载模型的 self-hosted runner 上用真实 BGE 重跑 quick + terms，报告只
作为 Artifacts 留痕（`eval/reports/` 已被 `.gitignore` 忽略）。它**没有定时触发**，
只能手动 `gh workflow run eval-daily.yml`，且 runner 要在线（本机用
`F:\actions-runner\run.cmd` 手动起，不常驻；离线时 job 只会停在 queued）。
模型下载不可用时该 workflow 会明确失败并打印原因，不会静默降级成 hash。

## 后台任务队列

关注扫描与索引重建是分钟级操作，过去会把 HTTP 请求一直挂着。现在它们进
**SQLite 任务表**（`data/app.db` 的 `jobs`），由一个后台线程串行执行：

- 不引入 Redis：单用户本地服务已经有 `app.db`（WAL），任务状态没理由放第二个
  常驻服务里；RQ 的 worker 依赖 fork，Windows 上跑不起来。
- **单线程串行**：xhs 会起浏览器子进程、建索引吃 CPU/内存，并发只会互相拖慢。
- 对话（`/api/chat`、`/api/chat/stream`）**保持同步**：SSE 已有逐通道进度与
  “停止”，实时证据也只对本次回答有效，入队只会让首字更慢。

接口：

| 接口 | 行为 |
|---|---|
| `POST /api/follows/check` | 默认 `202 {job_id, poll_url}`；重复提交返回同一个任务（`200` + `deduplicated:true`） |
| `POST /api/follows/check?wait=1` | 同步执行，返回旧格式（脚本兼容） |
| `GET /api/jobs/{id}` | 状态、`attempts`、`progress`、`result`、`error` |
| `GET /api/jobs?kind=&status=&limit=` | 任务列表（含 `worker_alive`） |
| `POST /api/jobs/{id}/retry` | 手动重跑（克隆成新任务） |
| `DELETE /api/jobs/{id}` | 取消排队中的任务 |
| `POST /api/kb/rebuild` | 后台重建索引；**默认关闭**（`KB_REBUILD_API=false`） |

幂等与重试：

- 同一 `idempotency_key` 只允许一个 `queued/running` 任务（SQLite 部分唯一索引
  兜底，并发提交也只会产生一个）。
- `follows.scan` 最多 2 次：仅当失败属于临时故障、且**尚未写入任何一项结果**
  时按 30s → 90s 退避重试；已落库的结果不重跑，避免重复写事件。
- `kb.rebuild` 不自动重试：失败多为确定性原因（上游路径、磁盘、模型文件）。
- 服务重启时 `running` 一律标 `interrupted`（“服务重启中断”），**不自动重跑**；
  需要时用 `POST /api/jobs/{id}/retry`。停机时正在跑的任务也按这个规则收尾。

进度只报真实值：关注扫描报 `done/total/current`（每查完一项更新），索引重建
拿不到内部进度，只报 `phase`（starting / building / reloading），没有百分比。

`QUEUE_MODE=inline`（或 `QUEUE_ENABLED=false`）时全部退回同步执行；worker 线程
没起来时接口返回 `503`，不会静默改走同步。单个任务被取消、失败、中断都能在
`GET /api/jobs` 里看到原因。

索引重建的 HTTP 触发默认关闭：查过上游 `build_index` 的写盘逻辑，**不是整体
原子**——单个文件（chunks / pickle / embedding 缓存）是「临时文件 + os.replace」，
但 Chroma 是增量持久化、manifest 最后写且直接 `write_text`，中途被杀会留下
半成品索引。日常仍用 `python scripts/build_kb_index.py` 或
`docker compose run --rm app python scripts/build_kb_index.py`；确认原子性后再把
`KB_REBUILD_API` 打开。

## 容器化部署（Docker）

镜像只装运行依赖与应用代码；`data/`、`.env`、上游 lolita-rag 全部以挂载方式接进来，不烤进镜像。

前置：Docker + Compose v2（BuildKit）、与默认布局一致的 `../lolita-rag` checkout，以及填好 `LLM_API_KEY` 的 `.env`。

```bash
mkdir -p data                      # 首次：给容器内非 root 用户一个可写的数据目录
docker compose up -d --build
docker compose ps                  # STATUS 一栏应显示 healthy
curl http://127.0.0.1:8787/api/health
```

- **数据目录**：宿主机 `./data` → 容器 `/data`（`DATA_DIR`）。`kbindex`、`app.db`、lolibrary 档案、轨迹都在这里，容器重建不丢。还没有 `own` 索引时先建一次：
  ```bash
  docker compose run --rm app python scripts/build_kb_index.py
  ```
- **配置**：`.env` 只读挂载到 `/app/.env`；容器内 `LOLITA_RAG_ROOT` 固定为 `/opt/lolita-rag`，对应宿主机 `${LOLITA_RAG_ROOT:-../lolita-rag}`。上游目录只读挂载，镜像里没有它的代码与索引。
- **上游依赖**：构建时通过 BuildKit 命名上下文 `rag` 读取上游的 `requirements.txt`（只读清单，不拷源码）。上游不在默认位置时：
  ```bash
  LOLITA_RAG_CTX=/srv/lolita-rag LOLITA_RAG_ROOT=/srv/lolita-rag docker compose up -d --build
  ```
- **健康检查**：镜像与 Compose 都打 `GET /api/health`，返回版本、`own`/`real` 索引状态与六个通道的就绪情况。它只报状态，索引未建也返回 200，因此这是存活检查而不是就绪门槛。查看容器状态：
  ```bash
  docker inspect --format '{{.State.Health.Status}}' $(docker compose ps -q app)
  ```
- **端口**：默认只发布到 `127.0.0.1:8787`。要给手机/局域网访问，把 compose 里 ports 的 `127.0.0.1:` 去掉，并自行加访问控制。

### 验证状态（未实测）

**本节所有命令都没有在本机执行过**：开发机是 Windows，没有任何容器运行时（`docker` / `podman` /
`nerdctl` 均未安装，WSL2 没有发行版，`DOCKER_HOST` 为空）。按约定不擅自安装 Docker Desktop，
所以下面这些只能算“静态核对”，**不等于构建或启动通过**。

已静态核对：探活打 `GET /api/health`、容器内端口 8787、`stop_grace_period: 30s` 大于
`--timeout-graceful-shutdown 20`、`data` / `.env` / 上游 checkout 均为挂载而非烤进镜像、
`.env` 缺失时 `create_host_path: false` 会直接报错。

首次在装有 Docker 的机器上，需要按顺序验完这些（任一失败都说明本节还不能当部署承诺）：

1. `docker compose build`：上游 `requirements.txt` 里 `chroma-hnswlib` 等只有 sdist 的包，
   能否在 `python:3.11-slim` + `build-essential` 下编过。
2. `docker compose up -d`：容器内 `import torch` / `sentence-transformers` 是否缺系统库
   （已补 `libgomp1`，但只有真启动才暴露其余隐式依赖）。
3. `docker compose ps` 与 `docker inspect --format '{{.State.Health.Status}}'`：
   注意首次加载/下载 BGE 模型可能超过 `start_period: 30s`，容器会先被判 unhealthy 甚至重启。
4. `docker compose exec app id -u` 应为 1000（非 root）；Linux 宿主机还要确认 `./data`
   属主与 `APP_UID` 对齐。**Windows/WSL2 的绑定挂载权限语义与生产 Linux 不同**，
   即使在这里通过也只算部分验证。
5. `curl http://127.0.0.1:8787/api/health` 从宿主机可访问。
6. `docker compose stop`：日志应出现 uvicorn 的 graceful shutdown，实测耗时须小于 30 秒；
   顺带确认后台队列把进行中的任务置为 `interrupted` 而不是留下 running。

另外 `additional_contexts` 需要 Compose **v2.17+**，更老的版本会在解析 compose 文件时直接报错。

### 停止与优雅停机

`docker compose stop` / `down` 发送 SIGTERM。镜像以 `uvicorn --timeout-graceful-shutdown 20` 启动：先停止接新连接，再最多等 20 秒让进行中的请求（含 SSE 问答）收尾；Compose 的 `stop_grace_period` 是 30 秒，留出余量。应用 lifespan 没有需要额外关闭的全局资源（SQLite 每次请求开关连接），所以不需要自己写信号处理。

### 可选通道

小红书 Playwright / Spider_XHS 的依赖没有装进镜像（与 `requirements.txt` 的可选策略一致）。需要时在镜像里另装，或保持 `XHS_ENABLED=false`；其余通道不受影响。

## 术语图谱和本地档案筛选

登录后点首页「图谱」或打开 /knowledge.html。页面使用 GET /api/kb/graph，沿用账号门禁。浏览和筛选不调用模型。

[KG-008 交互图与验收截图](archive/kg-008/handoff.md) 记录桌面、触屏与键盘操作。点击术语切换起点，拖动节点调整布局，拖动空白处平移。用「高亮路径」核对有向关系和文字列表。查询「AP 粉色 JSK」后可在当前结果里选择年份和档案，点击字段查看该条记录的来源。

- 不传 q 返回词表。q=裙撑 时，depth=0 仅读释义，1 返回直接关系，2 再走一层。节点按词条 ID 去重。
- 试问「补货和再贩有什么区别」「裙撑有哪些相关术语」。聊天的 own 通道对跨文档比较读取目标词条，对明确的关系题补充一跳邻居。单词定义继续走原检索。
- 试查「AP 粉色 JSK」「AP 2021年粉色 JSK」「AP、IW 2021–2026年黑色或粉色 JSK 和 OP」。指定品牌和 JSK、OP 或 SK，同字段多选取并集，跨字段取交集，年份含两端。每条命中只使用该 slug 的字段。页面按 slug 完整返回，聊天展示总数和前几条。空集不能证明未发售。
- 试问「裙撑的最短两跳路径有哪些」。图谱页选择两跳可以展开每条路径的逐跳来源。明确的清单和路径问题直接按本地证据编号作答，单词定义仍走原来的引用筛选。
- 新增词条时，在 content/terms/lolita_terms.json 写入唯一 id、match、aliases、kb_ref。relations 使用目标 ID 到关系名称的映射，类型的反向为属于，对比等为双向，旧 related 作为普通相关关系。释义放入 content/kb 下，沿用现有头部格式。运行 python scripts/build_kb_index.py 更新问答索引，已启动的服务可加 --notify。

[KG-007 查询与验收](archive/kg-007/handoff.md) 说明请求格式、来源、错误、回退和评测差异。图谱页和问答读取 KG-006 生效快照。已有库未通过验证时停止查询。未建库的旧部署可读取本机源文件，响应中 version 为空。请在更新词典、引用文档或商品档案后重新构建整图。

[KG-003 实体与关系规范 1.1](docs/kg-schema.md) 记录内部键、旧字段映射、多关系写法、来源要求与可运行样例。
[KG-004 图谱存储与恢复](docs/kg-storage.md) 说明独立 SQLite 库的整批发布、快照读取和回滚步骤。
[KG-005 商品档案导入](docs/kg-lolibrary.md) 说明按 slug 对账、字段选取和合成样例。运行 `python -m app.agent.kg_lolibrary` 只读核对，附加 `--write` 写入本地独立商品图。
[KG-006 离线整图构建](docs/kg-build.md) 在一次事务内发布词典、受控词表、商品档案和证据。先运行 `python -m app.agent.kg_build check`，核对清单后运行 `python -m app.agent.kg_build build` 和 `python -m app.agent.kg_build verify`。缺少本机商品数据时使用独立的 `--terms-only` 模式。
[KG-010 质量统计](docs/kg-quality.md) 用 `python -m eval.graph_quality` 只读核验生效快照，输出 JSON 与 Markdown。用 `--previous` 对照历史版本，`--results` 复核 KG-009 逐题结果。见[十项验收、复现与回退](archive/kg-010/handoff.md)。
[KG-002 四类受控词表](content/ontology/README.md) 列出标准 ID、来源和待消歧名称。运行 `python -m app.agent.ontology` 可校验数据并查看分类计数及冲突清单。
