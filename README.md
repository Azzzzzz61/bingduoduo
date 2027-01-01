# 饼多多（Bingduoduo）—— A 股年报经营计划跨年追踪

把上市公司每年年报里「画的饼」（经营计划）和下一年年报里「交的卷」（实际进展）拉到同一张台面上逐条对账，每一条结论都精确锚定公开年报 PDF 原文与页码。

在线访问：**[https://azzzzzz61.github.io/bingduoduo/](https://azzzzzz61.github.io/bingduoduo/)**（由 GitHub Pages 自动构建发布，亦可在下方双击打开离线单页版 `饼多多.html`）。

当前覆盖 **280 家公司**，按中上协 2026 年上半年分类覆盖全部 **19 个门类、83 个大类（100% 全满贯，单公司大类已压降至 14 个）**。指数分组采用 2026-12-15 中证宽基成分（沪深300 172 家、中证500 63 家、中证1000 28 家、其他 17 家），详见[分类表与来源](docs/architecture.md#分类快照)。

- **1,427 份** 2021–2025 年公开年报原件（含修订版本，巨潮来源 + SHA-256 锁定）
- **9,480 条** 2021–2025 历年经营计划（**100% 含 `target_type` 分型**）
- **7,626 条** 2022–2025 年度对账（四个执行年统一采用 v2：达标 691、部分兑现 42、未达标 373、待核实 1,909、方向性 4,512、未到期 99）。总览按有核验结果的公司等权计算，榜单只纳入至少核验两项数值目标的公司。
- **核心产品视图**：年度总览（大白话数据洞察、真实跨年目标变化、双视角高/低兑现排名）、**行业全景**（`#industries`，19 门类 / 83 大类与 `D ≥ 5` 样本门槛护栏）、**四年累计**与单年榜单（`#rankings`，含高兑现榜、低兑现观察、纯方向观察）、公司对比与**深链分享**（如 `#compare?codes=603993,601088,000002&year=2025`）。

四年分别收录 272、278、278、276 家公司的账本。中国移动 2021 年尚未在 A 股上市，2024 年报未提取到可核对的下一年计划，因此缺少 2022 和 2025 年账本。紫金矿业 2022 年报管理层讨论与分析文字层编码异常，保留原件，跳过该年计划及 2022、2023 年对账。隆平高科 2025 年年报文字层编码异常，保留原件，跳过该年计划及对账。中国海油、海光信息、联影医疗、华秦科技在 2021 年尚未上市，缺少 2022 年账本。稳健医疗 2021 年报仅披露中短期总体发展战略，未单列 2022 年度经营计划，因此缺少 2022 年账本；中钨高新 2025 年报未单列 2026 年度经营计划，记录留空原因；德赛西威 2023–2025 年报仅作原则性展望，未披露可核对的下一年具体经营计划，记录留空原因并缺少 2024、2025 年账本。华泰证券 2021–2024 年经营计划章节指向经营层讨论与分析，所取切片没有可核对计划，四年均记录留空原因。

---

## 双击打开离线版

在访达中双击项目根目录的 **饼多多.html**（默认全量收录 280 家公司，采用确定性 `gzip -9` 压缩内联与浏览器原生 `DecompressionStream('gzip')` 流式解压，约 2.94 MiB），用新版 Chrome（80+）、Safari（16.4+）、Edge（80+）或 Firefox（113+）打开即可；旧于 2023 年不支持原生流式解压的旧内核会显示清晰的中文升级提示。重启电脑后也无需打开终端或启动服务器。这个文件可以单独复制，断网时仍能搜索、对比和查看年报引文。打开巨潮的完整 PDF 需要联网。

自选和对比名单保存在当前浏览器中。如果浏览器禁止本地存储，名单只在本次打开期间有效。

## 生成离线精选包

安装开发依赖和年报缓存后，在项目根目录执行以下命令。门类、大类、指数和代码列表可单用或取交集，默认输出到 `饼多多精选.html`。不传筛选条件时输出全量的 `饼多多.html`。离线打包跳过纯派生的 `search/*.json` 并固定 gzip 头部字节确保构建确定性，打开后由前端按需从 `companies/*.json` 即时重建目标检索索引。

```sh
make build-offline ARGS='--sector 制造业 --industry 电气机械和器材制造业 --tier 沪深300 --out /tmp/制造业.html'
node web/build-offline.mjs --codes 000002,600048 --out /tmp/两家公司.html
```

直接运行 Node 命令会复用现有分片。包内统计、排名、目标变化和检索均限定在所选公司内。浏览器可能按文件隔离本机存储。若已有包外自选或对比，公司代码会保留。

## 免费估算，再试一家公司

先按下文装好依赖。待扩充名单放在 [试点清单](config/pilot_companies.json)（当前保留已完成发布的 Batch 8 共 40 家公司，扩充下一批时替换为待纳入名单即可）。免费试跑会联网下载巨潮年报、检查 PDF 和切片，不需要密钥，也不会改变正式名单或离线网页。

```sh
make sync-pilot-dry    # 免费门禁：下载、体检与估算（零模型调用）
make sync-pilot-agent  # 默认零 API 现金通道：导出任务包 / 严格机器核验回包 / 达标后原子发布
make sync-agent        # 对已登记公司运行本地代理抽取模式
```

标准扩充工作流默认使用 **Antigravity 本地代理抽取通道（零 API 现金支出）**：**整批免费门禁（`make sync-pilot-dry`）→ 导出切片任务包与机器核验闭环（`make sync-pilot-agent`：Plan 用 Gemini Helium High 并发抽取、纯方向年度由 Python 零调用跳过、硬目标对账用 Gemini Helium Extra High 核对、连续两次未过或命中 `MANUAL` 自动升级 Gemini Neon Extra High 复核）→ 原子发布**。该模式无需 `.env` 密钥，所有代理回包都经过与 API 模式完全一致的 PDF 物理页逐字原句、Schema 和财务复算核验后写入标准断点 `data/cache/verified/`，并可通过 `ARGS=--no-publish` 仅核验落盘而不发布。

同时完整保留 **DeepSeek API 并发通道** 作为备用开关：如需纯脚本无人值守批跑，先配置 `.env`：

```sh
cp -n .env.example .env
open -e .env
```

在打开的文件里把密钥填到 `DEEPSEEK_API_KEY=` 后面，保存。不要把密钥发到聊天或提交到 Git。进程环境变量优先于根目录的 `.env`。官方地址会把示例中的旧名 `deepseek-chat` 转成当前的 `deepseek-flash`，也可以直接填新名。切换服务地址会把密钥和年报切片发往该地址，请只用可信服务。

```sh
make sync-pilot LIMIT=1  # 只处理一家，已有核验断点可复用
make sync-pilot          # 处理全部试点，已成功且版本相同的跳过（默认 WORKERS=5）
make sync                # 巡检所有已登记公司
```

API 备用通道支持通过 `WORKERS=5`（1–10，默认 5，`WORKERS` 与 `ARGS=--workers` 不要同时填写）调整模型并发数。

对账默认采用**核心优先**模式（`--core-only-ledger`）：计划先按 `target_type` 分为数值、可验事项和方向表述。纯方向性年度不调用模型，直接以原计划原句与物理页确定性生成方向性条目；混合年度只把硬目标子集送模型核对，方向性表述延后为「方向性计划，未作逐条实绩核对」，并按原顺序编号与硬目标合并。需要逐条核对全部计划时使用 `ARGS=--full-ledger`（与默认核心优先互斥）。这项分流偏向多送硬目标核对，历史已发布的无分型详账仍按原版本保留。

构建完成后，重新打开根目录的 **饼多多.html**。点「A 股」→「批发和零售业」→「零售业」可查看上海医药。按代码搜索 601899 可检查紫金矿业 2022 年年报的文字层异常说明。打开公司年度对账，点一项目标，对照检视器里的年报链接和物理页原句。机器核验能确认引文位置，指标是否同口径、模型判断是否合理仍值得抽查。

- 只预估一家可用 `make sync-pilot-dry LIMIT=1`。分批时优先处理还没有计划的公司。也可用 `PYTHONPATH=src python3 -m bingduoduo sync --pilot --dry-run --limit 1`。
- 失败看 `data/cache/review_queue/`。有条目隔离时本批不发布，重新执行可复用已验证批次。不要直接复制模型回复到正式数据里。
- `make schedule-install` 开启 macOS 用户级每周日 09:00 巡检，日志在 `data/cache/sync.log`。请先配置根目录 `.env`，后台不会继承终端里临时设置的密钥。登录后运行，有新增抽取时会产生费用。用 `make schedule-uninstall` 关闭，保留日志和缓存。默认没有安装。

需要控制单次费用时可以传入 `MAX_COST`（单位：元），例如 `make sync-pilot LIMIT=1 MAX_COST=5` 或 `make sync MAX_COST=20`。上限只约束本次同步的模型调用预留；超限会保留已完成断点、写入 `data/cache/budget_pause.json` 并以退出码 2 停止，不会发布半批数据。补足额度后重新执行即可复用已通过的批次。

详见[自动更新、估价与复核](docs/architecture.md#4-自动更新与复核)。

## 自动同步的护栏与边界

- **采集限速与退避**：巨潮公告查询与 PDF 下载分别限速，下载最多同时占用 2 个槽位；408、429、503、连接中断或临时 TLS 断连按指数退避加抖动重试，429 遵循秒数或 HTTP 日期格式的 `Retry-After`；400/404、证书校验失败等永久错误立即失败，不关闭 TLS 校验。分页空页、重复或停滞页、超过分页上限、重复公告 ID 以及 PDF 损坏或哈希冲突都会显式报错，不覆盖已有原件。
- **有界并发与模型限速**：模型请求由至多 `WORKERS` 个并发槽位的调度器推进，工作线程只发送单次请求，重试、验收与落盘都在主线程完成；RPM/TPM 令牌桶按请求上界扣减，429 遵循秒数或 HTTP 日期 `Retry-After` 并叠加抖动全局退避，格式异常时回退指数退避。同年多公司并发合并到同一账本时不会互相覆盖。
- **核心优先与健康门禁**：计划分型只允许明确且无硬指标的方向表述延后核对，真实量化要求、明确收入或利润增长目标及验收节点会升级为硬目标，单独的年份、版本号与增长口号不触发升级；旧的无分型计划按全量处理。免费预演输出批次体检：采集失败、未披露疑似漏采、计划切片偏短（不足 60 字）以及无文字层或未识别合并利润表的原件都会点名告警。
- **脱敏遥测与精简复核**：每次模型 HTTP 尝试写入 `data/cache/telemetry/<run_id>.jsonl`，记录任务键、阶段、尝试次数、耗时、输入指纹、完成原因、错误码、预留与估算微元、Token 及缓存命中数；缺少 `usage` 时估算为 `null`，不记录 API 密钥、提示词正文或回包正文。存在隔离批次时生成精简 `data/cache/review_pack.md`，按 `MANUAL`、`QUOTE`、`PAGE`、`SCHEMA`、`TRANSPORT` 等错误码聚类，摘录模型内容与 PDF 物理页局部原文；缺页码或无回包会明确提示。`review_queue/` 仍可能含完整回包，只作本地复核，不要当脱敏日志外传。
- **覆盖状态机**：公司年度覆盖固定为 `尚未上市 / 未披露 / 采集失败 / 无可核对计划 / 已对账` 五态。新股按 `listed_date` 自动将上市前年份识别为 `尚未上市`；空计划或空对账必须给出具体原因，缺少原因会被全量校验拒绝。
- **阶段断点与人工保护**：下载、切片等阶段结果按 `(code, year, stage, input_sha)` 写入 `data/cache/stages/`，同一输入直接跳过，输入变化自动重跑；单家某阶段失败不阻断同批其他公司，修复后只补跑失败项。带 `locked` 标记或既有维护记录在自动同步时原样保留，`--force` 仅把自动抽取差异写入 `data/cache/candidates/` 候选目录供人工比对，不覆盖正式条目；同步期间若检测到正式数据被外部编辑会中止发布。
- **预算与引文硬约束**：`--max-cost-rmb`（`MAX_COST`）按最坏情况预留本次模型费用，未知计价模型或接口带上限调用时直接拒绝；超限时退出码为 2 且保留已完成断点。抽取引文只允许落在本轮实际输入切片内，切片外的页码或原句一律拒绝；相邻页纠偏要求两页都在输入切片内；财务表按标题与结束标记裁剪，保留各页单位、括号负数与负号，最多保留 8 页。
- **两阶段原子发布**：暂存区先通过全量核验、分片导出与回读、TypeScript/Vite 构建、离线打包和部署分片比对，再按路径原子切换并保留 `data/cache/publish.json` 事务日志；任一步骤失败或交换中途异常都会逆序回退，硬中断后下次持锁同步会先按事务日志恢复。跨目录并发读者在切换瞬间可能看到极短暂的混合版本，当前不提供跨路径的单一快照。
- **已知边界**：模型单价按 DeepSeek 公开牌价估算，供应商调价后需要同步更新，最终以实际账单为准，尚未做真实计费验证；财务表切片按文本标题与结束标志裁剪，未穷举全市场版式；仍未覆盖真实巨潮联机、付费 API 联调与 300 家规模压测。

## 开发与构建

环境要求：Python 3.9+、Node.js 20+、`pnpm`。

```sh
# 1. 全量校验数据、PDF 哈希与所有原文引用
make verify

# 2. 快速逻辑单测（无需 6.7 GiB 本地 PDF 缓存）与前端 Vitest 单测
make test-fast
cd web && npm test   # 或 pnpm test

# 3. 导出最新数据并启动本地「饼多多」前端预览（浏览器打开 http://localhost:5173）
make dev

# 4. 同时刷新根目录的饼多多.html 和部署版 web/dist/
make build
```

如果是首次在新机器上克隆仓库，请先安装依赖并按锁定清单下载年报原件：

```sh
python3 -m pip install -r requirements.txt
make web-install
make collect-locked
make sections
```

---

## 目录一览

```text
├── config/companies.json       # 公司身份配置
├── config/classifications/     # 中上协行业和中证指数锁定快照
├── data/
│   ├── manifest/reports.json   # 锁定的 1,427 份年报原件清单（URL + SHA-256）
│   ├── curated/plans/          # 按公司拆分的 2021–2025 历年经营计划（280 份）
│   ├── curated/ledgers/        # 按执行年份组织的年度对账账本（2022–2025）
│   ├── processed/sections.json # 年报展望/计划章节页码索引
│   └── cache/                  # [Git 忽略] 本地 PDF、切片、阶段断点、隔离队列、本地代理工作区、脱敏遥测与事务日志
├── .github/workflows/          # GitHub Actions CI（ci.yml）与 GitHub Pages 自动部署（pages.yml）
├── src/bingduoduo/             # Python 数据管道包（collect / sections / extract / agent_batch / evaluation / verify / build / sync / publish）
├── tests/                      # Python 自动化测试（make test 全量 / make test-fast 快速逻辑单测）
├── web/                        # 「饼多多」Web 前端（Vite + React + TypeScript + Vitest）
├── docs/architecture.md        # 详细架构说明、状态口径与扩充指南
├── AGENTS.md                   # Antigravity 项目协作规范与数据零幻觉红线
└── Makefile                    # 统一一键命令入口
```

---

## 常用命令参考

运行 `make help` 查看全部命令：

| 命令 | 用途 |
| :--- | :--- |
| `make verify` | 全量 QA 质检：校验配置、1,427 份 PDF 哈希、9,480 条计划原句（100% 含分型）、7,626 条四年对账原句（含 1,909 条待核实）与基准复算 |
| `make test-fast` | 运行不依赖重型本地 PDF 缓存的快速逻辑单测（CI 默认运行） |
| `make test` | 运行 `tests/` 下的全部 Python 自动化单元测试（含全量 PDF 核验） |
| `cd web && npm test` | 运行前端 Vitest 单元测试（契约校验、深链路由、四年累计榜单、行业全景样本护栏与高亮边界） |
| `make build-data` | 先跑全量校验，再生成前端分片 `web/public/data/`（权限统一 `0644`） |
| `make dev` | 刷新数据包并启动 Vite 本地开发服务器预览网页 |
| `make build` | 校验数据和前端类型，生成离线版 `饼多多.html` 和部署版 `web/dist/`（自动部署至 [GitHub Pages](https://azzzzzz61.github.io/bingduoduo/)） |
| `make collect-locked` | 按 `data/manifest/reports.json` 复现或校验本地 PDF 缓存 |
| `make sections` | 重新定位各份 PDF 中的未来发展展望与经营计划章节 |
| `make sync-pilot-dry` | 免费门禁：下载试点年报、切片体检与估算（零模型调用） |
| `make sync-pilot-agent` / `make sync-agent` | 默认零 API 现金本地代理抽取模式（默认 `AGENT_DIR=data/cache/agent_batch`），严格机器核验后原子发布，可加 `ARGS=--no-publish` |
| `make sync-pilot` / `make sync` | DeepSeek API 并发备用通道，默认核心优先、核验后原子发布；可加 `WORKERS=5`、`LIMIT=1`、`MAX_COST=5`，`ARGS=--full-ledger` 逐条核对全部计划 |

更详细的架构说明、六类状态判定口径以及如何扩充新年份或新行业，请参阅 [docs/architecture.md](docs/architecture.md)。
