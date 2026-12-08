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
- **前端设计约束**：坚持「专业财经审计风」——全量使用 OKLCH 设计变量（`web/src/styles/tokens.css`）、纯白主审计画布、tabular 等宽数字、清晰六色状态体系；避免装饰性大阴影、彩色左侧装饰条或无依据的黑箱评分。
