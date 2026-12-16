# 饼多多（Bingduoduo）项目协作与开发规范

本项目由 Antigravity 维护，是一个**双轨并行**项目：底层为严谨可复现的 A 股年报投研数据管道（Python），上层为面向公众可读的「饼多多」静态 Web 产品（Vite + React + TypeScript）。

## 1. 数据真实性与零幻觉红线（最高优先级）

1. **禁止编造任何年报数字、原句或页码**：写入 `data/curated/` 的每一条计划与对账记录，都必须取自 `data/cache/pdf/` 中对应公告 ID 的真实 PDF 原文。
2. **页码口径统一**：所有 `source_page`、`plan_page`、`result_page`、`before_page`、`next_page` 均指 **PDF 物理页码（封面计第 1 页）**，不要填年报印刷页码。
3. **强制机器核验**：任何时候修改了 `config/companies.json`、`data/curated/plans/*.json` 或 `data/curated/ledgers/*.json`，都必须运行 `make verify` 和 `make test`，确保 100% 命中对应 PDF 物理页原句。
4. **严格状态枚举**：对账条目的 `status` 只能取以下 6 个值之一：`达标`、`部分兑现`、`未达标`、`待核实`、`方向性`、`未到期`。其中 `达标`、`部分兑现`、`未达标` 必须提供 `result_page` 和 `result_quote`。
5. **禁止硬编码业务文案进代码**：公司名单放 `config/companies.json`，历年计划放 `data/curated/plans/{code}.json`，年度对账及跨年目标变化/追问放 `data/curated/ledgers/{year}.json`。Python 和 TypeScript 代码中不得硬编码任何单家公司的分析文案。

## 2. 目录分工

- `config/companies.json`：公司与行业注册表（含 `code`、`name`、`org_id`、`exchange`、`industry`）。
- `data/manifest/reports.json`：锁定的公开年报原件清单（含 URL 与 SHA-256，勿手工随意改哈希）。
- `data/cache/`：本地 PDF 原件与切片缓存（已加入 `.gitignore`，严禁删除或提交进 Git）。
- `data/curated/plans/{code}.json`：按公司拆分的历年经营计划清单。
- `data/curated/ledgers/{year}.json`：按执行年份组织的跨年兑现账本（预留 `score: null` 评分扩展槽）。
- `src/bingduoduo/`：Python 数据管道包（`collect` / `sections` / `verify` / `build`）。
- `tests/`：Python 自动化测试（Schema 约束、状态边界、全量 PDF 原句核验）。
- `web/`：全新「饼多多」前端（Vite + React + TypeScript）；`web/src/data/site-data.json` 由 `make build-data` 自动生成，勿手改。
- `DESIGN.md`：前端唯一视觉与交互设计规范（Apple macOS 26 Liquid Glass 浅色冰透 + 石墨色体系，所有前端样式与组件改动必须遵守）。
- `docs/architecture.md`：架构详解、数据流与扩充新公司/新年份操作指南。

## 3. 常用命令

```sh
make verify      # 全量 QA 校验（配置、PDF SHA-256、81 条计划原句、180 条四年对账原句与万科基准复算）
make test        # 运行 Python 单元测试
make build-data  # 校验并导出 web/src/data/site-data.json
make dev         # 导出最新数据并启动本地前端预览（http://localhost:5173）
make build       # 全链路构建（数据校验导出 + 前端 TypeScript 检查与 Vite 生产打包）
```

## 4. 代码与前端风格约定

- **语言与表达**：文档、注释、终端输出和界面文案全部使用清晰、平实的中文，少用无必要的英文黑话。
- **Python 兼容**：保持兼容 Python 3.9+（使用 `from __future__ import annotations`），所有模块带类型标注与清晰函数职责。
- **前端设计约束**：严格遵循根目录 `DESIGN.md`（Apple macOS 26 Liquid Glass 浅色冰透 + 石墨色克制体系）——悬浮导航/控件层用液态玻璃、内容卡片与表格用高对比纯白实底（Inset Grouped 去框套框）、全量 `tabular-nums` 等宽数字、清晰六色状态体系；禁止假 macOS 交通灯按钮、彩色左侧装饰条或无依据的黑箱评分。

## 5. 三模型协同分工与交接约定

本项目接入 Orca 全局三模型默认分工（`~/.config/orca-collab/policy.md`），并叠加以下项目级约束：

- **Antigravity（Neon High · 向上对外）**：负责需求沟通、产品与视觉方向定调、编写最小任务书派单、涉及 UI/交互变动时的浏览器截图审查与最终把关验收；长里程碑结束后及时 `/compact`。
- **DeepSeek（`dsh` · 最新 Flash 高推理 · 日常编码主力）**：承接约 70% 的常规开发——前端样式与组件优化、常规脚本、文档与常规单元测试补齐、常规 Bug 修复，以及自检与 Git 存档提交；同时作为 `extract.py` 批量抽取引擎。
- **Codex（Astra 6.3 High · 向下对内）**：负责复杂工程调研与架构设计、重要里程碑的轻量 `git diff` 审查（只审不重写），以及涉及财务/完成率复算精度、核心数据 Schema 与校验契约、复杂并发限速与原子发布状态机等红线任务，以及同项修复累计两次失败时的熔断接管。

### 交接要求

1. 除纯文档修改外，任何编码执行者（DeepSeek 或 Codex）提交前必须跑通 `make verify && make test && make build`，向 Antigravity 提供真实校验摘要、提交号和可操作的页面验收步骤。
2. 扩充公司或行业时，按配置与采集、章节切片、PDF 物理页原句提取、跨年口径复核、全量验收的顺序处理。同一文件、同一份账本或前端生成物一次只交一人写入。
3. 触及零幻觉红线、财务复算规则变更或同一验收项修复累计失败两次时，DeepSeek 立即停写回报并升级 Codex；Codex 接近额度上限时可自动跳过非红线的里程碑轻审。
4. Antigravity 根据任务书和 `DESIGN.md` 检查截图与交互，常规视觉微调交 DeepSeek 修复并重新自检，疑难或红线问题交 Codex 处理。
