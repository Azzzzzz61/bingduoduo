# 饼多多（Bingduoduo）项目协作与开发规范

本项目由 Antigravity 维护，是一个**双轨并行**项目：底层为严谨可复现的 A 股年报投研数据管道（Python），上层为面向公众可读的「饼多多」静态 Web 产品（Vite + React + TypeScript）。

## 1. 数据真实性与零幻觉红线（最高优先级）

1. **禁止编造任何年报数字、原句或页码**：写入 `data/curated/` 的每一条计划与对账记录，都必须取自 `data/cache/pdf/` 中对应公告 ID 的真实 PDF 原文。
2. **页码口径统一**：所有 `source_page`、`plan_page`、`result_page`、`before_page`、`next_page` 均指 **PDF 物理页码（封面计第 1 页）**，不要填年报印刷页码。
3. **强制机器核验**：任何时候修改了 `config/companies.json`、`data/curated/plans/*.json` 或 `data/curated/ledgers/*.json`，都必须运行 `make verify` 和 `make test`，确保 100% 命中对应 PDF 物理页原句。
4. **严格状态枚举**：对账条目的 `status` 只能取以下 6 个值之一：`达标`、`部分兑现`、`未达标`、`待核实`、`方向性`、`未到期`。其中 `达标`、`部分兑现`、`未达标` 必须提供 `result_page` 和 `result_quote`。
5. **禁止硬编码业务文案进代码**：公司名单放 `config/companies.json`，历年计划放 `data/curated/plans/{code}.json`，年度对账及跨年目标变化/追问放 `data/curated/ledgers/{year}.json`。Python 和 TypeScript 代码中不得硬编码任何单家公司的分析文案。

## 2. 目录分工

- `config/companies.json`：已发布公司注册表（含 `code`、`name`、`org_id`、`exchange`、`market`、`listed_date`）；`config/pilot_companies.json` 为待扩充试点名单；`config/classifications/` 为锁定的中上协行业与中证指数官方快照。
- `data/manifest/reports.json`：锁定的公开年报原件清单（含 URL 与 SHA-256，勿手工随意改哈希）。
- `data/cache/`：本地 PDF 原件、切片、断点、遥测与本地代理抽取工作区（已加入 `.gitignore`，严禁删除或提交进 Git）。
- `data/curated/plans/{code}.json`：按公司拆分的历年经营计划清单。
- `data/curated/ledgers/{year}.json`：按执行年份组织的跨年兑现账本（v2 严谨口径，预留 `score: null` 扩展槽）。
- `src/bingduoduo/`：Python 数据管道包（`collect` / `sections` / `extract` / `agent_batch` / `evaluation` / `verify` / `build` / `sync` / `publish`）。
- `tests/`：Python 自动化测试（Schema 约束、状态与路由边界、故障注入、分片一致性与全量 PDF 原句核验）。
- `web/`：全新「饼多多」前端（Vite + React + TypeScript）；`web/public/data/` 分片数据包与根目录离线单文件 `饼多多.html` 均由构建脚本自动生成，勿手改。
- `DESIGN.md`：前端唯一视觉与交互设计规范（Apple macOS 26 Liquid Glass 浅色冰透 + 石墨色体系，所有前端样式与组件改动必须遵守）。
- `docs/architecture.md`：架构详解、数据流与扩充新公司/新年份操作指南。

## 3. 常用命令

```sh
make verify           # 全量 QA 校验（公司配置、官方分类、锁定 PDF SHA-256、历年计划与四年对账原句及基准复算）
make test             # 运行全部 Python 自动化单元测试
make build-data       # 校验并生成前端分片数据包 web/public/data/
make dev              # 更新数据并启动本地前端预览（http://localhost:5173）
make build            # 全链路构建（数据校验分片 + TypeScript 检查 + Vite 生产打包 + 离线单文件 饼多多.html）
make sync-pilot-dry   # 免费门禁：下载试点年报、切片体检与估算（零模型调用）
make sync-pilot-agent # 本地 Antigravity 代理抽取模式（默认零 API 现金：导出待抽任务包 / 严格机器核验导入 / 达标后原子发布）
make sync-agent       # 对已登记公司运行本地代理抽取模式
make sync-pilot       # DeepSeek API 并发抽取备用通道（默认核心优先、5 路并发）
```

## 4. 代码与前端风格约定

- **语言与表达**：文档、注释、终端输出和界面文案全部使用清晰、平实的中文，少用无必要的英文黑话。
- **Python 兼容**：保持兼容 Python 3.9+（使用 `from __future__ import annotations`），所有模块带类型标注与清晰函数职责。
- **前端设计约束**：严格遵循根目录 `DESIGN.md`（Apple macOS 26 Liquid Glass 浅色冰透 + 石墨色克制体系）——悬浮导航/控件层用液态玻璃、内容卡片与表格用高对比纯白实底（Inset Grouped 去框套框）、全量 `tabular-nums` 等宽数字、清晰六色状态体系；禁止假 macOS 交通灯按钮、彩色左侧装饰条或无依据的黑箱评分。

## 5. 多模型协同分工与交接约定（Google AI Ultra 主力版）

本项目遵循 Orca 全局协作规范（`~/.config/orca-collab/policy.md` v1.4），并结合 Google AI Ultra 会员额度与「饼多多」零幻觉年报管道特点，确立以下项目级分工：

- **Antigravity · Gemini Neon（主聊默认 `xhigh` / CLI 派单 `high` · 主力研发与终审）**：
  - 承接需求沟通、产品与视觉定调、前端组件与样式开发、常规后端与管道开发、选股配置与免费门禁、**常规采集/切片版式适配**、单元测试、文档更新、Git 自检提交；
  - 承接批量抽取中失败 2 次的**疑难隔离批次 PDF 原文复核**，以及涉及 UI/交互变动时的 HTTP 分片版 + 离线单文件 `饼多多.html` 双模式浏览器截图终验；长里程碑结束后及时 `/compact`。
- **Antigravity · Gemini Helium（批量年报抽取并发主力 · Ultra 订阅额度零 API 现金）**：
  - 通过本地代理桥接模式（`--agent-dir`）多路并发读取已切片的年报任务包，输出结构化 JSON 并**强制经过与 API 模式完全一致的机器核验**（PDF 物理页连续原句逐字比对 + Schema + 财务复算）写入标准 `data/cache/verified/` 断点：
    - **经营计划抽取（`plan`）**：默认使用 **Gemini Helium（High）** 并发抽取；
    - **纯方向性年度**：继续由 Python 核心优先路由 **零模型调用** 自动生成合规延后条目；
    - **硬目标跨年对账（`ledger`）**：默认使用 **Gemini Helium（Extra High / `xhigh`）** 并发核对；若同一批次连续 2 轮未通过机器核验，自动升级 **Gemini Neon（Extra High）** 现场核查原件解决。
- **Codex（Astra 6.3 High · 纯红线守门员）**：
  - 严格收缩至红线与高风险场景：财务/完成率复算公式变更、核心数据 Schema 与校验契约变更、复杂并发限速与两阶段原子发布状态机改造、复杂底层架构调研；
  - 同一验收项 Antigravity 连续修复 2 次失败（两败熔断）或拟放宽校验时必须停写升级 Codex；
  - 常规里程碑不做顺手 `git diff` 轻审，Codex 额度仅留给上述红线、大架构把关与两败熔断场景。
- **DeepSeek（暂停常规编码派单 · 保留 API 抽取备用开关）**：
  - 当前 Ultra 周期内暂停 `dsh` 常规编码与批量选股派单；
  - 完整保留 `extract.py` 中的 DeepSeek Flash API 并发抽取通道作为备用开关（如 Ultra 额度紧张或需纯脚本无人值守大批量跑批时，通过 `make sync-pilot` 一键切回）。

### 交接与验收要求

1. 除纯文档修改外，任何提交前必须跑通 `make verify && make test` 及连续两次 `make build`（产物 SHA-256 逐一一致），交付须附变更范围、真实校验摘要与提交号，缺证据不得报通过。
2. 扩充公司或行业按「选股与官方分类预验 → 免费全量门禁体检（`make sync-pilot-dry`）→ 本地代理并发抽取与机器核验（`make sync-pilot-agent`：Plan 用 Helium High → 纯方向零调用跳过 → 硬目标 Ledger 用 Helium Extra High → 疑难升级 Neon Extra High）→ 原子发布与双模式浏览器验收」顺序推进；同一文件、账本或前端产物一次只交一人写入。
3. 严禁在本地代理抽取模式中绕过机器原句校验或放宽断言；严禁读取、打印或提交 `.env`；任何触及财务复算公式、核心 Schema 契约或同项修复累计两次失败的情况立即升级 Codex。
